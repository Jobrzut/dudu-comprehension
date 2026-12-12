import json
import unittest
from analyzer import (
    VocabIndex,
    analyze,
    choose_notetype,
    lookup_key,
    result_to_payload,
    sentence_spans,
    tokenize,
)


class TestTokenize(unittest.TestCase):
    def test_lossless_and_offsets(self):
        raw = "今天天气很好。\r\n我们去公园吧！  "
        expected = "今天天气很好。\n我们去公园吧！  "
        tokens = tokenize(raw, mode="Mandarin")

        self.assertEqual("".join(t.text for t in tokens), expected)
        for t in tokens:
            self.assertEqual(expected[t.start : t.start + len(t.text)], t.text)

    def test_cantonese_custom_dict_loaded(self):
        tokens = tokenize("唔該你，一世人。", mode="Cantonese")
        words = [t.text for t in tokens if t.is_word]
        self.assertIn("唔該", words)
        self.assertIn("一世人", words)

    def test_space_separated_and_numbers(self):
        tokens = tokenize("Hello, world 2026!", mode="Space-Separated")
        words = [t.text for t in tokens if t.is_word]
        self.assertEqual(words, ["Hello", "world"])
        self.assertEqual("".join(t.text for t in tokens), "Hello, world 2026!")

    def test_empty_and_invalid_mode(self):
        self.assertEqual(tokenize("", mode="Mandarin"), [])
        with self.assertRaises(ValueError):
            tokenize("测试", mode="French")  # type: ignore[arg-type]


class TestUiHelpers(unittest.TestCase):
    def test_lookup_key(self):
        self.assertEqual(lookup_key("Hello", "Space-Separated"), "hello")
        self.assertEqual(lookup_key("Hello", "Mandarin"), "Hello")

    def test_sentence_spans(self):
        text = "今天很好。\n我们去吧！“好的。”"
        sentences = [text[s:e] for s, e in sentence_spans(text)]
        self.assertEqual(sentences, ["今天很好。", "我们去吧！", "“好的。”"])

    def test_payload_shape(self):
        vocab = VocabIndex(
            known=frozenset({"我们", "今天"}),
            known_chars=frozenset("我们今天公园"),
            word_to_nid={"我们": 1, "今天": 2},
            note_count=2,
        )
        result = analyze("今天很好。\n我们去公园吧！", "Mandarin", vocab)
        payload = result_to_payload(result, "Mandarin")
        json.dumps(payload)  # must be JSON-serialisable

        self.assertEqual("".join(t[0] for t in payload["tokens"]), result.normalized_text)
        words = [t for t in payload["tokens"] if t[1] != "n"]
        self.assertEqual(payload["total_words"], len(words))
        for t in words:
            self.assertEqual(len(t), 5)
            self.assertIn(t[0], payload["sentences"][t[4]])

        by_word = {t[0]: t for t in words}
        self.assertEqual(by_word["我们"][1], "known")
        self.assertEqual(by_word["公园"][1:3], ["unknown", 1])
        self.assertEqual(payload["sentences"][by_word["公园"][4]], "我们去公园吧！")
        self.assertEqual(payload["counts"]["known"], 2)


def _words(result):
    return [(t.token.text, t.status) for t in result.tokens if t.status != "non_word"]


class TestTraditional(unittest.TestCase):
    def test_matching_only_when_enabled(self):
        vocab = VocabIndex(known=frozenset({"我们"}))
        off = analyze("我們", "Mandarin", vocab, normalize_trad=False)
        on = analyze("我們", "Mandarin", vocab, normalize_trad=True)
        self.assertEqual(_words(off), [("我們", "unknown")])
        self.assertEqual(_words(on), [("我們", "known")])

    def test_segmentation_keeps_original_chars(self):
        words = [t.text for t in tokenize("我們今天去公園") if t.is_word]
        self.assertEqual(words, ["我們", "今天", "去", "公園"])


class TestCompoundSplit(unittest.TestCase):
    def test_split_when_unknown(self):
        vocab = VocabIndex(known=frozenset({"我", "有", "一", "个", "朋友"}))
        result = analyze("我有一个朋友", "Mandarin", vocab)
        self.assertEqual(
            [w for w, _ in _words(result)], ["我", "有", "一", "个", "朋友"]
        )
        self.assertEqual(result.total_coverage, 100.0)
        self.assertEqual(result.normalized_text, "我有一个朋友")

    def test_no_split_when_known(self):
        vocab = VocabIndex(known=frozenset({"我", "有", "一个", "朋友"}))
        result = analyze("我有一个朋友", "Mandarin", vocab)
        self.assertIn(("一个", "known"), _words(result))

    def test_real_words_untouched(self):
        for word in ("一起", "一样", "一定"):
            result = analyze(word, "Mandarin", VocabIndex())
            self.assertEqual([w for w, _ in _words(result)], [word])

    def test_traditional_compound(self):
        vocab = VocabIndex(known=frozenset({"一", "个"}))
        result = analyze("一個", "Mandarin", vocab, normalize_trad=True)
        self.assertEqual(_words(result), [("一", "known"), ("個", "known")])


if __name__ == "__main__":
    unittest.main()

class TestChooseNotetype(unittest.TestCase):
    MODELS = [
        {"id": 1, "flds": [{"name": "Front"}, {"name": "Back"}]},
        {"id": 2, "flds": [{"name": "Hanzi"}, {"name": "Sentence"}]},
        {"id": 3, "flds": [{"name": "Hanzi"}, {"name": "Pinyin"}]},
    ]

    def test_most_common_with_field(self):
        self.assertEqual(choose_notetype([2, 3, 3, 1, 1, 1], self.MODELS, "Hanzi"), 3)

    def test_fallback_to_any_model_with_field(self):
        self.assertEqual(choose_notetype([1, 1], self.MODELS, "Hanzi"), 2)
        self.assertEqual(choose_notetype([], self.MODELS, "Hanzi"), 2)

    def test_no_model_has_field(self):
        self.assertIsNone(choose_notetype([1, 2], self.MODELS, "Meaning"))
