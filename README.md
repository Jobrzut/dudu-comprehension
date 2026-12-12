# DuDu 读度

**How much of this Chinese text can I actually read?**

![demo](dudu_demo.gif)

I've been learning Mandarin for a few months and kept wondering that every time I found an article. I wasn't going to spend 10 minutes checking every word, so I built this Anki add-on.

Paste any Mandarin or Cantonese text. DuDu checks it against your Anki cards and tells you what percentage you already know. Words you don't know turn into ready-made new cards in one click.

Free and open source.

## What it does

### Know where you stand

- **Coverage score.** See what % of the text you can read (known word occurrences / total), plus the % of unique words you know.
- **Readability rating.** Smooth Read (98%+), Good Study Challenge (95-97%), Intensive Reading (90-94%), Heavy Lookup (80-89%) or Too Dense.
- **Color-coded reading view.** Known words are green, unknown words are red. Optionally split your known words into Mature and Learning.
- **Focus Unknowns.** Hide the highlights on words you know, so only the red ones stand out.
- **Charts.** Clean, lightweight gauges at the top of every analysis.

### Turn unknown words into cards

- **One-click sentence mining.** Click a red word and Anki's Add Cards window opens with the word and the full sentence it came from already filled in.
- **Top unknowns.** A ranked list of the words you don't know that show up most, like `经济 ×7`, so you can learn the highest-impact ones first.
- **Known-character hint.** Unknown words made only of characters you already know get a dashed yellow border, so you can spot the easy wins.

### Fix what the computer gets wrong

- **Mark as Known.** Splitting Chinese into words is messy, and you know plenty of words outside Anki. Mark a word as known and every word instance turns green, the top-unknowns list updates, and all scores recalculate instantly.
- **Saved per language.** Your overrides are remembered for next time, separately for Mandarin and Cantonese.
- **Click a known word** to jump straight to its card in Anki's browser.

### Works with your setup

- **Mandarin and Cantonese**, plus a basic space-separated mode for English and other languages.
- **Simplified and Traditional.** Optionally match Traditional cards against Simplified text, and the other way around.
- **Your decks, your fields.** Pick any deck(s) or your whole collection, and the field with your words (`Hanzi`, `Simplified`, `Front`...).
- **Light and dark mode** follow Anki's theme.
- **No setup.** Nothing to install except the add-on itself. Works on Windows, macOS and Linux.

## Install

In Anki: **Tools → Add-ons → Get Add-ons…** and paste the code:

```
1847338167
```

Restart Anki, then open **Tools → DuDu 读度: Analyze Text**.

Requires Anki 23.10 or newer.

## How to use

1. Open **Tools → DuDu 读度: Analyze Text**.
2. Pick Mandarin or Cantonese, your deck(s), and the field that holds the word (e.g. `Hanzi`).
3. Paste a text and press **Analyze**.
4. Click red words to make cards. Click green words to jump to the card in the browser.

## Bugs

It's a young project, so sorry in advance. Please open an issue and I'll fix it.

## Credits

[jieba](https://github.com/fxsjy/jieba), [CC-CEDICT](https://cc-cedict.org), [CC-Canto](https://cantonese.org)
