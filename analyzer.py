from __future__ import annotations

import html
import logging
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Literal
from bisect import bisect_right
from collections import Counter

WordStatus = Literal["mature", "learning", "known", "unknown"]
Mode = Literal["Mandarin", "Cantonese", "Space-Separated"]

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(ADDON_DIR, "vendor")
USER_FILES_DIR = os.path.join(ADDON_DIR, "user_files")
CANTONESE_DICT = os.path.join(ADDON_DIR, "data", "cantonese_words.txt")
T2S_DICT = os.path.join(ADDON_DIR, "data", "t2s.json")
OVERRIDES_PATH = os.path.join(USER_FILES_DIR, "known_overrides.json")

_t2s_table: dict[int, str] | None = None
_t2s_phrases: dict[str, str] = {}
_t2s_phrase_re: re.Pattern[str] | None = None

def _init_t2s() -> None:
    """Lazily load Traditional -> Simplified character and phrase maps."""
    global _t2s_table, _t2s_phrases, _t2s_phrase_re
    if _t2s_table is not None:
        return
    if not os.path.isfile(T2S_DICT):
        _t2s_table = {}
        return
    with open(T2S_DICT, encoding="utf-8") as f:
        data = json.load(f)
    _t2s_table = str.maketrans(data.get("chars", {}))
    _t2s_phrases = data.get("phrases", {})
    if _t2s_phrases:
        ordered = sorted(_t2s_phrases, key=len, reverse=True)
        _t2s_phrase_re = re.compile("(" + "|".join(map(re.escape, ordered)) + ")")


def to_simplified(text: str) -> str:
    """Convert Traditional Chinese to Simplified 1:1 (preserving string length)."""
    _init_t2s()
    if not _t2s_table:
        return text
    if _t2s_phrase_re is None:
        return text.translate(_t2s_table)
    parts = _t2s_phrase_re.split(text)
    return "".join(
        _t2s_phrases[p] if i % 2 else p.translate(_t2s_table)
        for i, p in enumerate(parts)
    )

# CJK Unified Ideographs (+ Ext A), Compatibility Ideographs, and Ext B–F.
_CJK_RE = re.compile("[㐀-鿿豈-﫿\U00020000-\U0002ffff]")

# Bracketed readings/annotations, e.g. 经济[jīngjì], 电脑（diànnǎo）, word (n.)
_BRACKETS_RE = re.compile(r"\[[^\]]*\]|（[^）]*）|\([^)]*\)")

# Separators used to list several words in one field.
_SEPARATORS_RE = re.compile(r"[,，、;；/|\n]+")

_HTML_TAG_RE = re.compile(r"<[^>]+>")

MATURE_IVL = 21


@dataclass(frozen=True)
class VocabIndex:
    """Lookup sets describing the user's known vocabulary."""

    known: frozenset[str] = frozenset()
    mature: frozenset[str] = frozenset()
    learning: frozenset[str] = frozenset()
    known_chars: frozenset[str] = frozenset()
    word_to_nid: dict[str, int] = field(default_factory=dict)
    note_count: int = 0
    split_mature_learning: bool = False
    overrides: frozenset[str] = frozenset()  # words marked known manually

    def status(self, word: str) -> WordStatus:
        if word not in self.known:
            return "unknown"
        if not self.split_mature_learning:
            return "known"
        return "mature" if word in self.mature else "learning"


def _strip_html(raw: str) -> str:
    try:
        from anki.utils import strip_html_media
    except ImportError:  # running outside Anki
        return _HTML_TAG_RE.sub(" ", raw)
    return strip_html_media(raw)


def _extract_terms(raw: str, lowercase: bool = False) -> list[str]:
    """Turn a raw note field value into a list of clean vocabulary terms."""
    text = html.unescape(_strip_html(raw))
    text = _BRACKETS_RE.sub("", text)
    text = unicodedata.normalize("NFKC", text)
    terms: list[str] = []
    for part in _SEPARATORS_RE.split(text):
        term = part.strip()
        if lowercase:
            term = term.lower()
        if term:
            terms.append(term)
    return terms


def _build_base_search(col: Any, decks: Iterable[str] | None, field_name: str) -> str:
    """Search string restricting to the chosen decks and a non-empty field."""
    from anki.collection import SearchNode

    nodes: list[Any] = [
        SearchNode(
            negated=SearchNode(
                field=SearchNode.Field(field_name=field_name, text="")
            )
        )
    ]
    deck_list = [d for d in (decks or []) if d]
    if deck_list:
        deck_nodes = [SearchNode(deck=d) for d in deck_list]
        nodes.append(
            deck_nodes[0]
            if len(deck_nodes) == 1
            else col.group_searches(*deck_nodes, joiner="OR")
        )
    return col.build_search_string(*nodes)


def choose_notetype(
    note_mids: Iterable[int], models: Iterable[dict[str, Any]], field_name: str
) -> int | None:
    """Most common notetype id among ``note_mids`` that has ``field_name``.

    Falls back to the first model with that field when no note matches.
    """
    with_field = [
        m["id"] for m in models if any(f["name"] == field_name for f in m["flds"])
    ]
    allowed = set(with_field)
    counts: dict[int, int] = {}
    for mid in note_mids:
        if mid in allowed:
            counts[mid] = counts.get(mid, 0) + 1
    if counts:
        return max(counts, key=lambda m: counts[m])
    return with_field[0] if with_field else None


def pick_notetype_for_field(
    col: Any, decks: Iterable[str] | None, field_name: str
) -> int | None:
    """Notetype to use for new cards: the one most used in ``decks`` whose
    ``field_name`` is filled in. Must be called on the main thread or in an op."""
    if not field_name:
        return None
    from anki.utils import ids2str

    nids = col.find_notes(_build_base_search(col, decks, field_name))
    mids = col.db.list(f"select mid from notes where id in {ids2str(nids)}") if nids else []
    return choose_notetype(mids, col.models.all(), field_name)


def _collect_terms(
    col: Any,
    query: str,
    field_name: str,
    lowercase: bool,
    normalize_trad: bool = False,
) -> tuple[dict[str, int], int]:
    """Return ({term: first nid}, matched note count) for a search query."""
    nids = col.find_notes(query)
    terms: dict[str, int] = {}
    for nid in nids:
        note = col.get_note(nid)
        if field_name not in note:
            continue
        for term in _extract_terms(note[field_name], lowercase):
            if normalize_trad:
                term = to_simplified(term)
            terms.setdefault(term, nid)
    return terms, len(nids)

def build_vocab_index(
    col: Any,
    decks: Iterable[str] | None,
    field_name: str,
    *,
    split_mature_learning: bool = False,
    lowercase: bool = False,
    normalize_trad: bool = False,
) -> VocabIndex:
    """Build known/mature/learning word sets from the collection.

    ``decks`` empty or None means the entire collection. Must be called from a
    user-triggered callback (never at import time).
    """
    if not field_name:
        return VocabIndex(split_mature_learning=split_mature_learning)

    base = _build_base_search(col, decks, field_name)

    known_map, note_count = _collect_terms(
        col,
        col.build_search_string(base, "-is:new"),
        field_name,
        lowercase,
        normalize_trad,
    )
    known = frozenset(known_map)

    mature: frozenset[str] = frozenset()
    learning: frozenset[str] = frozenset()
    if split_mature_learning:
        mature_map, _ = _collect_terms(
            col,
            col.build_search_string(base, f"prop:ivl>={MATURE_IVL}"),
            field_name,
            lowercase,
            normalize_trad,
        )
        mature = frozenset(mature_map) & known
        learning = known - mature

    known_chars = frozenset(ch for word in known for ch in _CJK_RE.findall(word))

    return VocabIndex(
        known=known,
        mature=mature,
        learning=learning,
        known_chars=known_chars,
        word_to_nid=known_map,
        note_count=note_count,
        split_mature_learning=split_mature_learning,
    )

# ---------------------------------------------------------------------------
# Manual "mark as known" overrides
# ---------------------------------------------------------------------------


def load_overrides(path: str = OVERRIDES_PATH) -> dict[str, list[str]]:
    """Read ``{mode: [word, ...]}``; a missing or unreadable file gives ``{}``."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(mode): sorted({str(w) for w in words if str(w).strip()})
        for mode, words in data.items()
        if isinstance(words, list)
    }


def save_overrides(data: dict[str, list[str]], path: str = OVERRIDES_PATH) -> None:
    """Write overrides atomically (temp file + rename)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    clean = {mode: sorted(set(words)) for mode, words in data.items() if words}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, path)


def with_overrides(
    vocab: VocabIndex,
    words: Iterable[str],
    mode: Mode,
    normalize_trad: bool = False,
) -> VocabIndex:
    """Return ``vocab`` with manually known words merged in.

    They count as Known, or Mature when the mature/learning split is on.
    Words the collection already knows keep their Anki status.
    """
    keys = frozenset(
        lookup_key(w, mode, normalize_trad) for w in words if w.strip()
    ) - vocab.known
    if not keys:
        return vocab
    return replace(
        vocab,
        known=vocab.known | keys,
        mature=vocab.mature | keys if vocab.split_mature_learning else vocab.mature,
        known_chars=vocab.known_chars
        | frozenset(ch for w in keys for ch in _CJK_RE.findall(w)),
        overrides=keys,
    )


def decks_from_config(cfg: dict[str, Any]) -> list[str]:
    """Normalise config["deck"] ("" / "Name" / ["A", "B"]) to a list."""
    value = cfg.get("deck", "")
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(d) for d in value if str(d).strip()]
    return []


# ---------------------------------------------------------------------------
# Tokenization
# ---------------------------------------------------------------------------

_SPACE_WORD_RE = re.compile(r"\w+")


@dataclass(frozen=True)
class Token:
    """A slice of the source text.

    Joining ``text`` of all tokens reproduces the (newline-normalised) input,
    so the reading view can be rebuilt verbatim. Only ``is_word`` tokens count
    towards statistics.
    """

    text: str
    start: int
    is_word: bool


def _is_word(s: str) -> bool:
    """True if ``s`` contains at least one letter (CJK ideographs are ``Lo``).

    Whitespace, digits and CJK/ASCII punctuation are all non-letters.
    """
    return any(unicodedata.category(ch).startswith("L") for ch in s)


def _ensure_vendor_path() -> None:
    """Make vendored packages importable, also when run outside Anki."""
    if VENDOR_DIR not in sys.path:
        sys.path.insert(0, VENDOR_DIR)


_tokenizers: dict[str, Any] = {}


def _get_tokenizer(mode: Mode) -> Any:
    """Return a lazily-built, cached jieba tokenizer for the given mode."""
    if mode in _tokenizers:
        return _tokenizers[mode]

    _ensure_vendor_path()
    import jieba

    jieba.setLogLevel(logging.WARNING)
    os.makedirs(USER_FILES_DIR, exist_ok=True)

    # Own instance (not the global jieba.dt) so other add-ons are unaffected;
    # keep jieba's prefix-dict cache inside user_files instead of $TMPDIR.
    tokenizer = jieba.Tokenizer()
    tokenizer.tmp_dir = USER_FILES_DIR
    if mode == "Cantonese" and os.path.isfile(CANTONESE_DICT):
        tokenizer.load_userdict(CANTONESE_DICT)
    else:
        tokenizer.initialize()

    _tokenizers[mode] = tokenizer
    return tokenizer


def _tokenize_space_separated(text: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    for m in _SPACE_WORD_RE.finditer(text):
        if m.start() > pos:
            tokens.append(Token(text[pos : m.start()], pos, False))
        tokens.append(Token(m.group(), m.start(), _is_word(m.group())))
        pos = m.end()
    if pos < len(text):
        tokens.append(Token(text[pos:], pos, False))
    return tokens


# Numeral/demonstrative + measure-word compounds jieba merges (一个, 这些, 每天…).
# Simplified forms; Traditional input is matched through to_simplified().
# Measure words that would break real words (样 一样, 定 一定, 起 一起, 般, 切,
# 分 十分, 么 这么, 下, 点) are deliberately left out.
_COMPOUND_PREFIX = "一二三四五六七八九十两几半每这那哪某各呢嗰"
_COMPOUND_MEASURE = (
    "个本只张条位件次些种块口头支把辆家间杯瓶碗双对封篇部台架座层节首份片句"
    "遍趟场顿群套门棵朵匹名天年岁啲"
)
_COMPOUND_RE = re.compile(f"^[{_COMPOUND_PREFIX}]+[{_COMPOUND_MEASURE}]$")


def _split_compound(tok: Token) -> list[Token]:
    """Split e.g. 一个 -> 一 + 个; anything else is returned unchanged."""
    if len(tok.text) < 2 or not _COMPOUND_RE.match(to_simplified(tok.text)):
        return [tok]
    return [Token(ch, tok.start + i, True) for i, ch in enumerate(tok.text)]


def _tokenize_jieba(text: str, mode: Mode) -> list[Token]:
    tokenizer = _get_tokenizer(mode)
    # jieba's dictionary is Simplified, so Mandarin text is always segmented on
    # a Simplified copy to get good word boundaries for Traditional input too.
    # This only affects *where* words are cut: token text stays the original
    # characters. Trad<->Simp *matching* against the vocab happens only when
    # normalize_trad is on (see lookup_key / build_vocab_index).
    seg_text = to_simplified(text) if mode == "Mandarin" else text
    use_orig_slices = len(seg_text) == len(text)

    tokens: list[Token] = []
    pos = 0
    for piece in tokenizer.cut(seg_text, HMM=True):
        if not piece:
            continue
        out_piece = text[pos : pos + len(piece)] if use_orig_slices else piece
        is_word = _is_word(out_piece) and bool(_CJK_RE.search(out_piece))
        tokens.append(Token(out_piece, pos, is_word))
        pos += len(piece)
    return tokens


def tokenize(text: str, mode: Mode = "Mandarin") -> list[Token]:
    """Split ``text`` into a lossless token stream for the given language mode.

    ``\\r\\n`` / ``\\r`` are normalised to ``\\n``; everything else (spaces,
    punctuation, line breaks) is preserved as non-word tokens.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        return []
    if mode == "Space-Separated":
        return _tokenize_space_separated(text)
    if mode not in ("Mandarin", "Cantonese"):
        raise ValueError(f"Unknown language mode: {mode!r}")
    return _tokenize_jieba(text, mode)


# --------------------------------------------------------------------------
# Math
# --------------------------------------------------------------------------

def readability_tier(coverage_pct: float) -> str:
    if coverage_pct >= 98.0:
        return "Smooth Read"
    if coverage_pct >= 95.0:
        return "Good Study Challenge"
    if coverage_pct >= 90.0:
        return "Intensive Reading"
    if coverage_pct >= 80.0:
        return "Heavy Lookup"
    return "Too Dense"


@dataclass(frozen=True)
class AnalyzedToken:
    token: Token
    status: WordStatus | Literal["non_word"]
    known_chars_hint: bool = False


@dataclass
class AnalysisResult:
    normalized_text: str
    tokens: list[AnalyzedToken]
    total_coverage: float
    unique_coverage: float
    readability_tier: str
    top_unknowns: list[tuple[str, int]]
    vocab: VocabIndex  # Kept so gui.py can read vocab.word_to_nid on click


def lookup_key(text: str, mode: Mode, normalize_trad: bool = False) -> str:
    """Key used to look a token up in the vocab index (and to identify it in the UI)."""
    if mode == "Space-Separated":
        return text.lower()
    if mode == "Mandarin" and normalize_trad:
        return to_simplified(text)
    return text


def analyze(
    text: str,
    mode: Mode = "Mandarin",
    vocab: VocabIndex | None = None,
    *,
    normalize_trad: bool = False,
) -> AnalysisResult:
    vocab = vocab or VocabIndex()

    raw_tokens: list[Token] = []
    for tok in tokenize(text, mode):
        if (
            tok.is_word
            and mode != "Space-Separated"
            and vocab.status(lookup_key(tok.text, mode, normalize_trad)) == "unknown"
        ):
            raw_tokens.extend(_split_compound(tok))
        else:
            raw_tokens.append(tok)

    analyzed: list[AnalyzedToken] = []
    unknown_counts: Counter[str] = Counter()
    unknown_display: dict[str, str] = {}

    total_words = 0
    known_occurrences = 0.0
    unique_words: set[str] = set()
    unique_known: set[str] = set()
    unique_half_known: set[str] = set()

    for tok in raw_tokens:
        if not tok.is_word:
            analyzed.append(AnalyzedToken(tok, "non_word"))
            continue

        lookup = lookup_key(tok.text, mode, normalize_trad)
        total_words += 1
        unique_words.add(lookup)

        status = vocab.status(lookup)
        if status != "unknown":
            known_occurrences += 1.0
            unique_known.add(lookup)
            analyzed.append(AnalyzedToken(tok, status))
        else:
            unknown_counts[lookup] += 1
            unknown_display.setdefault(lookup, tok.text)
            hint = len(lookup) >= 2 and all(ch in vocab.known_chars for ch in lookup)
            if hint:
                known_occurrences += 0.5
                unique_half_known.add(lookup)
            analyzed.append(AnalyzedToken(tok, "unknown", hint))

    total_cov = (known_occurrences / total_words * 100.0) if total_words else 100.0
    unique_weighted = len(unique_known) + 0.5 * len(unique_half_known)
    unique_cov = (unique_weighted / len(unique_words) * 100.0) if unique_words else 100.0

    return AnalysisResult(
        normalized_text="".join(t.text for t in raw_tokens),
        tokens=analyzed,
        total_coverage=round(total_cov, 1),
        unique_coverage=round(unique_cov, 1),
        readability_tier=readability_tier(total_cov),
        top_unknowns=[  
            (unknown_display[key], count)
            for key, count in unknown_counts.most_common(10)
        ],
        vocab=vocab,
    )


# --------------------------------------------------------------------------
# UI payload
# --------------------------------------------------------------------------

_CLOSERS = "”’」』）)\"'"
_SENTENCE_RE = re.compile(
    rf"[^。！？!?\n]+(?:[。！？!?]+[{re.escape(_CLOSERS)}]*)?|[。！？!?]+[{re.escape(_CLOSERS)}]*"
)


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) spans of sentences, split after 。！？!? and on line breaks."""
    return [(m.start(), m.end()) for m in _SENTENCE_RE.finditer(text)]


def result_to_payload(
    result: AnalysisResult, mode: Mode, normalize_trad: bool = False
) -> dict[str, Any]:
    """Serialise an AnalysisResult into a compact, JSON-ready dict for the web UI.

    Word tokens are ``[text, status, hint, key, sentence_idx, override]``
    (``override`` is 1 for words marked known manually); everything else is
    ``[text, "n"]``.
    """
    text = result.normalized_text
    spans = sentence_spans(text)
    starts = [s for s, _ in spans]

    sentence_ids: dict[int, int] = {}  # span index -> payload sentence index
    sentences: list[str] = []

    def sentence_for(pos: int) -> int:
        i = bisect_right(starts, pos) - 1
        if i < 0 or pos >= spans[i][1]:
            return -1
        if i not in sentence_ids:
            sentence_ids[i] = len(sentences)
            sentences.append(text[spans[i][0] : spans[i][1]].strip())
        return sentence_ids[i]

    counts = {"known": 0, "mature": 0, "learning": 0, "unknown": 0, "hint": 0}
    tokens: list[list[Any]] = []
    for at in result.tokens:
        tok = at.token
        if at.status == "non_word":
            tokens.append([tok.text, "n"])
            continue
        counts[at.status] += 1
        if at.known_chars_hint:
            counts["hint"] += 1
        key = lookup_key(tok.text, mode, normalize_trad)
        tokens.append(
            [
                tok.text,
                at.status,
                1 if at.known_chars_hint else 0,
                key,
                sentence_for(tok.start),
                1 if key in result.vocab.overrides else 0,
            ]
        )

    return {
        "mode": mode,
        "total_coverage": result.total_coverage,
        "unique_coverage": result.unique_coverage,
        "tier": result.readability_tier,
        "top_unknowns": [
            [word, count, lookup_key(word, mode, normalize_trad)]
            for word, count in result.top_unknowns
        ],
        "counts": counts,
        "total_words": sum(counts[k] for k in ("known", "mature", "learning", "unknown")),
        "note_count": result.vocab.note_count,
        "split": result.vocab.split_mature_learning,
        "sentences": sentences,
        "tokens": tokens,
    }
