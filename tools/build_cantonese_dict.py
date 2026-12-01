"""Generate data/cantonese_words.txt (jieba user dictionary) from CC-Canto.

Dev-only helper; the add-on never imports this file.

Usage:
    python3 tools/build_cantonese_dict.py              # download CC-Canto
    python3 tools/build_cantonese_dict.py path/to/cccanto-webdist.txt|.zip

CC-Canto (c) Pleco Inc., CC BY-SA 3.0 — https://cantonese.org
"""

from __future__ import annotations

import io
import logging
import os
import re
import sys
import urllib.request
import zipfile

CCCANTO_URL = "https://cantonese.org/cccanto-170202.zip"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(ROOT, "data", "cantonese_words.txt")

# "Trad Simp [pinyin] {jyutping} /defs/"
_LINE_RE = re.compile(r"^(\S+) (\S+) \[")
_CJK_RE = re.compile("[㐀-鿿豈-﫿\U00020000-\U0002ffff]")


def _read_source(arg: str | None) -> str:
    if arg is None:
        print(f"Downloading {CCCANTO_URL} ...", file=sys.stderr)
        with urllib.request.urlopen(CCCANTO_URL) as resp:
            data = resp.read()
    else:
        with open(arg, "rb") as f:
            data = f.read()
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            name = next(n for n in zf.namelist() if n.endswith(".txt"))
            data = zf.read(name)
    return data.decode("utf-8")


def _parse_words(source: str) -> list[str]:
    words: dict[str, None] = {}
    for line in source.splitlines():
        if line.startswith("#"):
            continue
        m = _LINE_RE.match(line)
        if not m:
            continue
        for word in m.groups():
            # Multi-char, all-CJK entries only; single chars and
            # punctuation-bearing idioms (e.g. "一，二") don't help jieba.
            if len(word) >= 2 and len(_CJK_RE.findall(word)) == len(word):
                words.setdefault(word, None)
    return list(words)


def main() -> None:
    sys.path.insert(0, os.path.join(ROOT, "vendor"))
    import jieba

    jieba.setLogLevel(logging.WARNING)
    tokenizer = jieba.Tokenizer()
    tokenizer.tmp_dir = os.path.join(ROOT, "user_files")
    os.makedirs(tokenizer.tmp_dir, exist_ok=True)
    tokenizer.initialize()

    words = _parse_words(_read_source(sys.argv[1] if len(sys.argv) > 1 else None))
    print(f"{len(words)} words, computing frequencies ...", file=sys.stderr)

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as out:
        for word in words:
            # Lowest frequency that lets jieba keep the word whole when
            # segmented against the default dictionary.
            out.write(f"{word} {tokenizer.suggest_freq(word)}\n")
    print(f"Wrote {OUT_PATH}", file=sys.stderr)


if __name__ == "__main__":
    main()
