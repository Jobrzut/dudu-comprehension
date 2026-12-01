# data/

## cantonese_words.txt

jieba user dictionary (`word freq` per line) used by the Cantonese language
mode. Generated from **CC-Canto** by `tools/build_cantonese_dict.py`; it holds
the Traditional and Simplified forms of every multi-character entry.

CC-Canto — Copyright (c) 2015-17 Pleco Inc. — https://cantonese.org
Licensed under Creative Commons Attribution-ShareAlike 3.0
(https://creativecommons.org/licenses/by-sa/3.0/). This derived word list is
distributed under the same license.

To regenerate:

```sh
python3 tools/build_cantonese_dict.py            # downloads CC-Canto
python3 tools/build_cantonese_dict.py file.zip   # or use a local copy
```
