import unittest
from analyzer import tokenize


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


if __name__ == "__main__":
    unittest.main()