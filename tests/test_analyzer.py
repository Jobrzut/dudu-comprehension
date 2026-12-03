import json
import unittest
from analyzer import (
    VocabIndex,
    analyze,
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


if __name__ == "__main__":
    unittest.main()