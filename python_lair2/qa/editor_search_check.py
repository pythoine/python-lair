#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused 2.1.7 Find/Replace regressions.

The headless cases execute actual source methods with UTF-16 cursor stand-ins.
Optional native Qt cases test the real page, timer, signal and undo behaviour.
"""
from __future__ import annotations

import ast
import bisect
import importlib.util
import os
import sys
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

# Reuse the existing development helpers without changing application imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import editor_unicode_check as u
from python_lair2.utf16_positions import Utf16Offsets, utf16_length


class Timer:
    def __init__(self, callback):
        self.active = False
        self.starts = 0
        self.callback = callback
    def start(self):
        self.active = True
        self.starts += 1
    def stop(self): self.active = False
    def isActive(self): return self.active
    def fire(self):
        assert self.active
        self.stop()
        self.callback()


class Entry:
    def __init__(self, value=""):
        self.value = value
        self.focused = False
        self.blocked = False
    def text(self): return self.value
    def clear(self): self.value = ""
    def blockSignals(self, value): self.blocked = value
    def setFocus(self): self.focused = True


class Format:
    def setBackground(self, value): self.background = value
    def setForeground(self, value): self.foreground = value


class Selection:
    def __init__(self): self.format = Format()


METHODS = {
    "_search_query", "_on_search_document_changed", "_reset_search_matches",
    "_schedule_search_refresh", "_run_pending_search_refresh",
    "_refresh_search_highlights", "_apply_search_highlights",
    "_update_search_counter", "_select_search_match", "clear_search",
    "find_next", "find_previous", "replace_current", "replace_all",
}
Page, CTX = u.extract("widgets/editor_page.py", "EditorPage", METHODS)
CTX.update(bisect=bisect, QTextEdit=SimpleNamespace(ExtraSelection=Selection))
PAGE_SOURCE = u.base.ROOT / "python_lair2/widgets/editor_page.py"


def make_page(text, query="", replacement="", *, sensitive=True, start=0, end=None,
              cap=10_000, max_size=25_000_000, read_only=False):
    p = Page()
    e = u.editor_for(text, start=start, end=end, max_size=max_size, read_only=read_only)
    p.editor = e
    p.find_input = Entry(query)
    p.replace_input = Entry(replacement)
    p.case_sensitive = SimpleNamespace(isChecked=lambda: sensitive)
    p.view_only = False
    p._recovery_text = None
    p._ignore_document_signal = False
    p.MAX_SEARCH_QUERY_CHARACTERS = 4096
    p.MAX_SEARCH_MATCHES = cap
    p.search_counter = u.base.Label()
    p.status_message = u.Signal()
    p.show_view_only_edit_prompt = lambda: p.status_message.emit("read only")
    p.palette = lambda: SimpleNamespace(highlight=lambda: "selected", highlightedText=lambda: "selected text",
                                        alternateBase=lambda: "ordinary")
    p._pending_search_preserve_position = False
    p._search_refresh_timer = Timer(p._run_pending_search_refresh)
    e.ensureCursorVisible = lambda: None
    e.clear_search_selections = lambda: setattr(e, "highlights", [])
    e.set_search_selections = lambda selections: setattr(e, "highlights", selections)
    p._reset_search_matches()
    # Explicit textChanged stand-in; undo/redo/load tests trigger it when the
    # model changes. The native cases exercise actual signal wiring.
    set_cursor = e.setTextCursor
    last_text = [text]
    def set_and_signal(cursor):
        set_cursor(cursor)
        current = e.toPlainText()
        if current != last_text[0]:
            last_text[0] = current
            p._on_search_document_changed()
    e.setTextCursor = set_and_signal
    return p


def selected(p):
    return p.editor.textCursor().selectedText().replace("\u2029", "\n")


def change_text(p, value):
    e = p.editor
    e.document().text = value
    c = u.Cursor(e.document())
    e.setTextCursor(c)


class SearchTests(unittest.TestCase):
    def test_no_query_no_document_scan(self):
        p = make_page("foo")
        p.editor.toPlainText = lambda: self.fail("empty query must not read text")
        p._on_search_document_changed()
        self.assertFalse(p._search_refresh_timer.isActive())
        self.assertEqual(p.search_counter.text, "0/0")

    def test_debounce_and_query_case_resets_dominate(self):
        p = make_page("a a", "a")
        p._schedule_search_refresh(preserve_position=False)
        p._schedule_search_refresh(preserve_position=True)
        self.assertEqual(p.search_counter.text, "0/0")
        self.assertFalse(p._pending_search_preserve_position)
        p._search_refresh_timer.fire()
        self.assertEqual(p.search_counter.text, "0/2")
        self.assertTrue(p.find_next())
        self.assertEqual(p.search_counter.text, "1/2")
        p._schedule_search_refresh(preserve_position=True)
        p._schedule_search_refresh(preserve_position=False)
        p._search_refresh_timer.fire()
        self.assertEqual(p.search_counter.text, "0/2")

    def test_typing_deleting_undo_redo_refresh(self):
        p = make_page("foo", "foo")
        p._refresh_search_highlights()
        self.assertEqual(p.search_counter.text, "0/1")
        for value, expected in [("foo foo", "0/2"), ("foo", "0/1"), ("foo foo", "0/2"), ("", "0/0")]:
            change_text(p, value)
            self.assertTrue(p._search_refresh_timer.isActive())
            p._search_refresh_timer.fire()
            self.assertEqual(p.search_counter.text, expected)

    def test_nearest_position_preserves_current_reference(self):
        p = make_page("a---a---a", "a")
        p.find_next(); p.find_next()
        self.assertEqual(p.search_counter.text, "2/3")
        change_text(p, "a----a---a")
        p._search_refresh_timer.fire()
        self.assertEqual(p.search_counter.text, "2/3")
        self.assertEqual(p.editor.highlights[1].format.background, "selected")
        self.assertEqual(p.editor.highlights[0].format.background, "ordinary")

    def test_unicode_spans_after_and_inside_supplementary(self):
        p = make_page("🐑a🐑a", "🐑a")
        p._refresh_search_highlights()
        self.assertEqual(p._search_matches, [(0, 3), (3, 6)])
        self.assertTrue(p.find_next())
        self.assertEqual(selected(p), "🐑a")
        self.assertTrue(p.find_next())
        self.assertEqual(p.editor.textCursor().selectionStart(), 3)

    def test_case_sensitive_and_literal_special_chars(self):
        p = make_page("İ i I ı. [x] .", "i", sensitive=False)
        p._refresh_search_highlights()
        self.assertEqual(len(p._search_matches), 4)
        p.case_sensitive.isChecked = lambda: True
        p._schedule_search_refresh(preserve_position=False)
        p._search_refresh_timer.fire()
        self.assertEqual(len(p._search_matches), 1)
        p.find_input.value = "."
        p._refresh_search_highlights()
        self.assertEqual(len(p._search_matches), 2)

    def test_exact_and_truncated_cap(self):
        p = make_page("x" * 10_000, "x")
        p.editor.document().index = lambda pos: pos  # ASCII-only fast oracle
        p._refresh_search_highlights()
        self.assertEqual(p.search_counter.text, "0/10000")
        change_text(p, "x" * 10_001)
        p._search_refresh_timer.fire()
        self.assertEqual(p.search_counter.text, "0/10000+")
        self.assertEqual(len(p.editor.highlights), 10_000)
        p.find_previous()
        self.assertEqual(p.search_counter.text, "10000/10000+")
        p.find_next()
        self.assertEqual(p.search_counter.text, "1/10000+")

    def test_next_previous_wrap_and_bisect_from_caret(self):
        p = make_page("a--a--a", "a", start=2)
        self.assertTrue(p.find_next())
        self.assertEqual(p.search_counter.text, "2/3")
        p.find_next(); self.assertEqual(p.search_counter.text, "3/3")
        p.find_next(); self.assertEqual(p.search_counter.text, "1/3")
        p.find_previous(); self.assertEqual(p.search_counter.text, "3/3")
        q = make_page("a--a--a", "a", start=5)
        q.find_previous()
        self.assertEqual(q.search_counter.text, "2/3")

    def test_navigation_flushes_stale_timer(self):
        p = make_page("a a", "a")
        p.find_next()
        change_text(p, "a--a--a")
        self.assertTrue(p._search_refresh_timer.isActive())
        self.assertTrue(p.find_next())
        self.assertFalse(p._search_refresh_timer.isActive())
        self.assertEqual(p.search_counter.text, "1/3")

    def test_clear_cancels_pending_and_clears_all_state(self):
        p = make_page("a a", "a")
        p.find_next()
        p._schedule_search_refresh(preserve_position=True)
        p.clear_search()
        self.assertFalse(p._search_refresh_timer.isActive())
        self.assertFalse(p._pending_search_preserve_position)
        self.assertEqual((p._search_matches, p._search_match_starts, p._search_match_ends), ([], [], []))
        self.assertEqual(p.editor.highlights, [])
        self.assertEqual(p.search_counter.text, "0/0")
        self.assertEqual(p.find_input.text(), "")
        self.assertFalse(p.find_input.blocked)

    def test_no_matches_and_no_query(self):
        p = make_page("a", "z")
        self.assertFalse(p.find_next())
        self.assertFalse(p.find_previous())
        self.assertEqual(p.search_counter.text, "0/0")
        self.assertFalse(p.replace_current())
        self.assertEqual(p.replace_all(), 0)
        p.clear_search()
        self.assertFalse(p.find_next())
        self.assertTrue(p.find_input.focused)

    def test_pages_isolated(self):
        a, b = make_page("a a", "a"), make_page("b b b", "b")
        a._schedule_search_refresh(preserve_position=False)
        b.find_next()
        self.assertTrue(a._search_refresh_timer.isActive())
        self.assertEqual(a.search_counter.text, "0/0")
        self.assertEqual(b.search_counter.text, "1/3")
        a._search_refresh_timer.fire()
        self.assertEqual(a.search_counter.text, "0/2")
        a.clear_search()
        self.assertEqual(b.search_counter.text, "1/3")

    def test_replace_without_selection_is_one_press_then_next(self):
        p = make_page("one one one", "one", "two")
        self.assertTrue(p.replace_current())
        self.assertEqual(p.editor.document().text, "two one one")
        self.assertEqual(selected(p), "one")
        self.assertEqual(p.search_counter.text, "1/2")
        self.assertFalse(p._search_refresh_timer.isActive())
        self.assertTrue(p.replace_current())
        self.assertEqual(p.editor.document().text, "two two one")

    def test_regex_case_matching_for_selected_unicode(self):
        p = make_page("İ i", "i", "x", sensitive=False, start=0, end=1)
        self.assertTrue(p.replace_current())
        self.assertEqual(p.editor.document().text, "x i")
        self.assertEqual(selected(p), "i")
        # Casefold equality alone would incorrectly replace ß for query ss.
        p = make_page("ß ss", "ss", "x", sensitive=False, start=0, end=1)
        self.assertTrue(p.replace_current())
        self.assertEqual(p.editor.document().text, "ß x")

    def test_current_replacement_size_guard(self):
        p = make_page("a a", "a", "🐑", max_size=3)
        self.assertFalse(p.replace_current())
        self.assertEqual(p.editor.document().text, "a a")

    def test_replace_all_beyond_highlight_cap_and_literal_replacement(self):
        p = make_page("a a a a", "a", r"\1", cap=2)
        p._refresh_search_highlights()
        self.assertEqual(p.search_counter.text, "0/2+")
        self.assertEqual(p.replace_all(), 4)
        self.assertEqual(p.editor.document().text, r"\1 \1 \1 \1")
        self.assertEqual(p.search_counter.text, "0/0")
        self.assertFalse(p._search_refresh_timer.isActive())
        d = p.editor.document()
        self.assertEqual((d.begin_count, d.end_count), (1, 1))
        self.assertEqual(len(d.history), 1)
        d.undo()
        self.assertEqual(d.text, "a a a a")

    def test_protected_view_only_actual_read_only_and_recovery(self):
        for flag in ("view_only", "_recovery_text", "actual_read_only"):
            p = make_page("a a", "a", "z", read_only=flag == "actual_read_only")
            if flag != "actual_read_only": setattr(p, flag, True)
            self.assertTrue(p.find_next())
            self.assertFalse(p.replace_current())
            self.assertEqual(p.replace_all(), 0)
            self.assertEqual(p.editor.document().text, "a a")

    def test_search_allocation_failure_clears_stale_state(self):
        p = make_page("a a", "a")
        p.find_next()
        p.editor.toPlainText = lambda: (_ for _ in ()).throw(MemoryError())
        p._refresh_search_highlights()
        self.assertEqual(p.search_counter.text, "0/0")
        self.assertFalse(p._search_matches)
        self.assertFalse(p.editor.highlights)

    def test_highlight_allocation_failure_clears_stale_state(self):
        p = make_page("a a", "a")
        with patch.object(CTX["QTextEdit"], "ExtraSelection", side_effect=MemoryError):
            p._refresh_search_highlights()
        self.assertEqual(p.search_counter.text, "0/0")
        self.assertEqual(p._search_matches, [])

    def test_reload_or_recovery_changes_index_even_when_dirty_signal_ignored(self):
        p = make_page("a", "a")
        p.find_next()
        p._ignore_document_signal = True
        change_text(p, "a a")
        self.assertTrue(p._search_refresh_timer.isActive())
        p._refresh_search_highlights()
        self.assertEqual(p.search_counter.text, "0/2")
        self.assertFalse(p._search_refresh_timer.isActive())

    def test_existing_shortcuts_are_registered_once_in_visible_menu(self):
        root = u.base.ROOT / "python_lair2/widgets"
        page = (root/"editor_page.py").read_text()
        main = (root/"main_window.py").read_text()
        for key in ("F3", "Shift+F3", "Esc"):
            self.assertEqual(main.count(f'QKeySequence("{key}")'), 1)
            self.assertNotIn(f'shortcut="{key}"', page)
        for name in ("find_next", "find_previous", "clear_search", "replace_current", "replace_all"):
            self.assertIn(f"page.{name}()", main)
        self.assertIn("self.editor.textChanged.connect(self._on_search_document_changed)", page)
        self.assertIn("self._search_refresh_timer.setInterval(120)", page)


@unittest.skipUnless(importlib.util.find_spec("PyQt6"), "PyQt6 unavailable: native acceptance outstanding")
class NativeQtSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from python_lair2.models.module import Module
        from python_lair2.models.module_repository import ModuleRepository
        from python_lair2.services.config_service import ConfigService
        from python_lair2.widgets.editor_page import EditorPage
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        path = root / "example.py"
        path.write_text("🐑 a a", encoding="utf-8")
        self.repo = ModuleRepository()
        module = self.repo.add(Module(path, path.name, path.stem, "", 0, 0, path.stat().st_size, False))
        self.page = EditorPage(module, self.repo, ConfigService(root/"config.json"))
        self.addCleanup(self.page.deleteLater)
        self.assertTrue(self.page.load_from_disk())
        self.page.find_input.setText("a")

    def wait_refresh(self):
        from PyQt6.QtTest import QTest
        QTest.qWait(200)

    def test_actual_timer_unicode_navigation_and_edits(self):
        p = self.page
        self.wait_refresh()
        self.assertEqual(p.search_counter.text(), "0/2")
        self.assertTrue(p.find_next())
        self.assertEqual(p.editor.textCursor().selectedText(), "a")
        self.assertEqual(p.editor.textCursor().selectionStart(), 3)
        p.editor.insertPlainText("a a")
        self.wait_refresh()
        self.assertEqual(len(p._search_matches), 3)
        p.editor.undo()
        self.wait_refresh()
        self.assertEqual(len(p._search_matches), 2)
        p.editor.redo()
        self.wait_refresh()
        self.assertEqual(len(p._search_matches), 3)

    def test_actual_replace_all_cursor_and_single_undo(self):
        p = self.page
        p.replace_input.setText("🐑")
        original = p.editor.toPlainText()
        self.assertEqual(p.replace_all(), 2)
        self.assertEqual(p.editor.toPlainText(), "🐑 🐑 🐑")
        self.assertFalse(p.editor.textCursor().hasSelection())
        p.editor.undo()
        self.assertEqual(p.editor.toPlainText(), original)
        self.wait_refresh()
        self.assertEqual(len(p._search_matches), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
