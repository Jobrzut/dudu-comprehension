"""DuDu 读度 analysis dialog: a QDialog hosting an AnkiWebView + pycmd bridge."""

from __future__ import annotations

import html
import json
import os
from typing import Any

import aqt
from aqt import mw
from aqt.operations import QueryOp
from aqt.qt import QDialog, Qt, QVBoxLayout
from aqt.theme import theme_manager
from aqt.utils import restoreGeom, saveGeom, tooltip
from aqt.webview import AnkiWebView

from .analyzer import (
    AnalysisResult,
    VocabIndex,
    analyze,
    build_vocab_index,
    decks_from_config,
    result_to_payload,
)

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_PATH = os.path.join(ADDON_DIR, "web", "template.html")
INIT_PLACEHOLDER = "__DUDU_INIT__"
GEOM_KEY = "dudu_comprehension_dialog"
MODES = ("Mandarin", "Cantonese", "Space-Separated")

_dialog: DuduDialog | None = None


def open_analyzer_dialog() -> None:
    """Open the analyzer, or focus it if it is already open."""
    global _dialog
    if mw is None or mw.col is None:
        tooltip("Open a profile first.")
        return
    if _dialog is not None:
        _dialog.show()
        _dialog.raise_()
        _dialog.activateWindow()
        return
    _dialog = DuduDialog()
    _dialog.show()


def _json_for_script(data: Any) -> str:
    """JSON safe to embed inside a <script> element."""
    return (
        json.dumps(data, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def _get_config() -> dict[str, Any]:
    return mw.addonManager.getConfig(__name__) or {}


class DuduDialog(QDialog):
    def __init__(self) -> None:
        super().__init__(mw)
        self.setWindowTitle("DuDu 读度")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumSize(720, 560)
        self.resize(1000, 800)
        restoreGeom(self, GEOM_KEY)

        self._vocab_cache: dict[tuple, VocabIndex] = {}
        self._last_result: AnalysisResult | None = None
        self._last_cfg: dict[str, Any] = {}
        self._busy = False

        self.web = AnkiWebView(parent=self)
        self.web.set_bridge_command(self._on_bridge, self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.web)

        self._load_page()

    # ------------------------------------------------------------------ setup

    def _initial_state(self) -> dict[str, Any]:
        col = mw.col
        decks = sorted(d.name for d in col.decks.all_names_and_ids())
        fields: set[str] = set()
        for model in col.models.all():
            fields.update(f["name"] for f in model["flds"])
        return {
            "decks": decks,
            "fields": sorted(fields, key=str.casefold),
            "modes": list(MODES),
            "config": _get_config(),
            "night_mode": theme_manager.night_mode,
        }

    def _load_page(self) -> None:
        with open(TEMPLATE_PATH, encoding="utf-8") as f:
            page = f.read()
        page = page.replace(INIT_PLACEHOLDER, _json_for_script(self._initial_state()))
        self.web.stdHtml(page, context=self)

    # ----------------------------------------------------------------- bridge

    def _on_bridge(self, message: str) -> Any:
        if not message.startswith("dudu:"):
            return None
        _, cmd, raw = message.split(":", 2)
        try:
            data = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return None
        if cmd == "analyze":
            self._analyze(data)
        elif cmd == "add":
            self._add_card(str(data.get("word", "")), str(data.get("sentence", "")))
        elif cmd == "browse":
            self._browse(str(data.get("key", "")), str(data.get("word", "")))
        return None

    def _js(self, fn: str, arg: Any) -> None:
        self.web.eval(f"window.DuDu && DuDu.{fn}({json.dumps(arg)});")

    # ---------------------------------------------------------------- analyze

    def _analyze(self, data: dict[str, Any]) -> None:
        if self._busy:
            return
        text = str(data.get("text", ""))
        mode = data.get("mode") if data.get("mode") in MODES else "Mandarin"
        decks = [str(d) for d in data.get("decks", []) if str(d).strip()]
        cfg = {
            **_get_config(),
            "deck": decks,
            "target_field": str(data.get("field", "")).strip(),
            "sentence_field": str(data.get("sentence_field", "")).strip(),
            "mode": mode,
            "split_mature_learning": bool(data.get("split")),
            "normalize_trad": bool(data.get("trad")),
        }
        mw.addonManager.writeConfig(__name__, cfg)
        self._last_cfg = cfg

        if not text.strip():
            self._js("showError", "Paste some text first.")
            return
        if not cfg["target_field"]:
            self._js("showError", "Choose the note field that holds your vocabulary.")
            return

        trad = cfg["normalize_trad"] and mode == "Mandarin"
        lowercase = mode == "Space-Separated"
        split = cfg["split_mature_learning"]
        deck_list = decks_from_config(cfg)
        key = (tuple(sorted(deck_list)), cfg["target_field"], split, trad, lowercase)

        def op(col: Any) -> AnalysisResult:
            vocab = self._vocab_cache.get(key)
            if vocab is None:
                vocab = build_vocab_index(
                    col,
                    deck_list,
                    cfg["target_field"],
                    split_mature_learning=split,
                    lowercase=lowercase,
                    normalize_trad=trad,
                )
                self._vocab_cache[key] = vocab
            return analyze(text, mode, vocab, normalize_trad=trad)

        def on_success(result: AnalysisResult) -> None:
            self._busy = False
            self._last_result = result
            self._js("render", result_to_payload(result, mode, trad))

        def on_failure(exc: Exception) -> None:
            self._busy = False
            self._js("showError", f"Analysis failed: {exc}")

        self._busy = True
        QueryOp(parent=self, op=op, success=on_success).failure(
            on_failure
        ).with_progress("DuDu 读度: analyzing…").run_in_background()

    # ---------------------------------------------------------------- actions

    def _add_card(self, word: str, sentence: str) -> None:
        if not word:
            return
        cfg = self._last_cfg or _get_config()
        target = cfg.get("target_field", "")
        sentence_field = cfg.get("sentence_field", "")

        addcards = aqt.dialogs.open("AddCards", mw)
        editor = addcards.editor
        note = editor.note
        if note is None:
            return

        filled = []
        if target and target in note:
            note[target] = html.escape(word)
            filled.append(target)
        if sentence and sentence_field and sentence_field in note:
            note[sentence_field] = html.escape(sentence)
            filled.append(sentence_field)

        if not filled:
            tooltip(
                f"Current note type has no “{target}” field — pick a matching "
                "note type in Add Cards.",
                parent=addcards,
            )
            return
        load = getattr(editor, "loadNote", None) or getattr(editor, "load_note")
        load()

    def _browse(self, key: str, word: str) -> None:
        nid = None
        if self._last_result is not None:
            nid = self._last_result.vocab.word_to_nid.get(key)
        if nid is not None:
            query = f"nid:{nid}"
        else:
            from anki.collection import SearchNode

            field = (self._last_cfg or _get_config()).get("target_field", "")
            if not field or not word:
                return
            query = mw.col.build_search_string(
                SearchNode(field=SearchNode.Field(field_name=field, text=word))
            )
        browser = aqt.dialogs.open("Browser", mw)
        browser.search_for(query)

    # ------------------------------------------------------------------ close

    def reject(self) -> None:
        self._close()
        super().reject()

    def accept(self) -> None:
        self._close()
        super().accept()

    def _close(self) -> None:
        global _dialog
        saveGeom(self, GEOM_KEY)
        cleanup = getattr(self.web, "cleanup", None)
        if cleanup:
            cleanup()
        _dialog = None
