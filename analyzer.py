from __future__ import annotations

import html
import logging
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable, Literal

WordStatus = Literal["mature", "learning", "known", "unknown"]
Mode = Literal["Mandarin", "Cantonese", "Space-Separated"]

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(ADDON_DIR, "vendor")
USER_FILES_DIR = os.path.join(ADDON_DIR, "user_files")
CANTONESE_DICT = os.path.join(ADDON_DIR, "data", "cantonese_words.txt")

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


def _collect_terms(
    col: Any, query: str, field_name: str, lowercase: bool
) -> tuple[dict[str, int], int]:
    """Return ({term: first nid}, matched note count) for a search query."""
    nids = col.find_notes(query)
    terms: dict[str, int] = {}
    for nid in nids:
        note = col.get_note(nid)
        if field_name not in note:
            continue
        for term in _extract_terms(note[field_name], lowercase):
            terms.setdefault(term, nid)
    return terms, len(nids)


def build_vocab_index(
    col: Any,
    decks: Iterable[str] | None,
    field_name: str,
    *,
    split_mature_learning: bool = False,
    lowercase: bool = False,
) -> VocabIndex:
    """Build known/mature/learning word sets from the collection.

    ``decks`` empty or None means the entire collection. Must be called from a
    user-triggered callback (never at import time).
    """
    if not field_name:
        return VocabIndex(split_mature_learning=split_mature_learning)

    base = _build_base_search(col, decks, field_name)

    known_map, note_count = _collect_terms(
        col, col.build_search_string(base, "-is:new"), field_name, lowercase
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


def _tokenize_jieba(text: str, mode: Mode) -> list[Token]:
    tokenizer = _get_tokenizer(mode)
    tokens: list[Token] = []
    pos = 0
    for piece in tokenizer.cut(text, HMM=True):
        if not piece:
            continue
        tokens.append(Token(piece, pos, _is_word(piece)))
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
