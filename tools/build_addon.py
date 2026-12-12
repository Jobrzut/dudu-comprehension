"""Build the .ankiaddon release file: ``python3 tools/build_addon.py``.

Only the files listed here are packaged, so local data (user_files/,
meta.json) and development files can never end up in a release.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FILES = [
    "__init__.py",
    "analyzer.py",
    "gui.py",
    "config.json",
    "manifest.json",
    "LICENSE",
    "web/template.html",
    "data/README.md",  # CC-Canto attribution (CC BY-SA)
    "data/cantonese_words.txt",
    "data/t2s.json",
    # Only the parts of jieba that `import jieba` needs.
    "vendor/jieba-0.42.1.dist-info/METADATA",
    "vendor/jieba/__init__.py",
    "vendor/jieba/_compat.py",
    "vendor/jieba/dict.txt",
    "vendor/jieba/finalseg/__init__.py",
    "vendor/jieba/finalseg/prob_emit.py",
    "vendor/jieba/finalseg/prob_start.py",
    "vendor/jieba/finalseg/prob_trans.py",
]


def main() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    out = ROOT / f"{manifest['package']}-{manifest['human_version']}.ankiaddon"
    # Anki expects the files at the root of the zip, with no top-level folder.
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in FILES:
            zf.write(ROOT / name, name)
    print(f"{out.name}: {len(FILES)} files, {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
