#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless method-level Unicode/editor regressions; no native Qt claims."""
from __future__ import annotations

import ast
from bisect import bisect_right
from pathlib import Path
import random
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import document_integrity_check as base
from python_lair2.utf16_positions import Utf16Offsets, utf16_length


def units(text):
    """Independent test oracle, not the utility under test."""
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def boundaries(text):
    return [units(text[:index]) for index in range(len(text) + 1)]


class Signal(base.Signal):
    pass


class Block:
    def __init__(self, document, index):
        self.document, self.index = document, index
    def isValid(self):
        return 0 <= self.index < len(self.document.lines())
    def text(self):
        return self.document.lines()[self.index]
    def position(self):
        return self.document.starts()[self.index]
    def next(self):
        return Block(self.document, self.index + 1)


class Document:
    """Small UTF-16-coordinate model of the cursor API used by these methods."""
    def __init__(self, text):
        self.text = text
        self.history = []
        self.begin_count = self.end_count = 0
        self.modified = False
    def lines(self): return self.text.split("\n")
    def starts(self):
        starts = [0]
        for line in self.lines()[:-1]:
            starts.append(starts[-1] + units(line) + 1)
        return starts
    def findBlock(self, position):
        return Block(self, bisect_right(self.starts(), position) - 1)
    def characterCount(self): return units(self.text) + 1
    def index(self, position):
        return boundaries(self.text).index(position)
    def setModified(self, value): self.modified = value
    def undo(self):
        self.text = self.history.pop()


class Cursor:
    MoveOperation = SimpleNamespace(StartOfBlock=1, EndOfBlock=2)
    MoveMode = SimpleNamespace(KeepAnchor=1)
    SelectionType = SimpleNamespace(Document=1)
    def __init__(self, value):
        if isinstance(value, Cursor):
            self.doc, self.pos, self.anchor = value.doc, value.pos, value.anchor
        else:
            self.doc = value
            self.pos = self.anchor = 0
    def position(self): return self.pos
    def block(self): return self.doc.findBlock(self.pos)
    def blockNumber(self): return self.block().index
    def positionInBlock(self): return self.pos - self.block().position()
    def hasSelection(self): return self.pos != self.anchor
    def selectionStart(self): return min(self.pos, self.anchor)
    def selectionEnd(self): return max(self.pos, self.anchor)
    def setPosition(self, value, mode=None):
        self.doc.index(value)
        self.pos = value
        if mode != self.MoveMode.KeepAnchor:
            self.anchor = value
    def movePosition(self, operation, mode=None):
        block = self.block()
        offset = block.position()
        if operation == self.MoveOperation.EndOfBlock:
            offset += units(block.text())
        self.setPosition(offset, mode)
        return True
    def select(self, selection):
        assert selection == self.SelectionType.Document
        self.anchor, self.pos = 0, self.doc.characterCount() - 1
    def selectedText(self):
        s = self.doc.index(self.selectionStart())
        e = self.doc.index(self.selectionEnd())
        return self.doc.text[s:e].replace("\n","\u2029")
    def beginEditBlock(self):
        self.doc.begin_count += 1
        self.before = self.doc.text
    def endEditBlock(self):
        self.doc.end_count += 1
        if self.before != self.doc.text:
            self.doc.history.append(self.before)
    def insertText(self, text):
        start = self.selectionStart()
        s = self.doc.index(start)
        e = self.doc.index(self.selectionEnd())
        self.doc.text = self.doc.text[:s] + text + self.doc.text[e:]
        self.pos = self.anchor = start + units(text)
        self.doc.modified = True
    def removeSelectedText(self): self.insertText("")


class Mime:
    def __init__(self, text=""): self.value = text
    def text(self): return self.value
    def hasText(self): return bool(self.value)
    def setText(self,value): self.value = value


class Timer:
    pending = []
    @classmethod
    def singleShot(cls, delay, callback): cls.pending.append(callback)


class Widget:
    def insertFromMimeData(self, source):
        cursor = self.textCursor()
        cursor.insertText(source.text())
        self.setTextCursor(cursor)


def extract(rel, name, methods, parent=None):
    path = base.ROOT / "python_lair2" / rel
    node = next(n for n in ast.parse(path.read_bytes()).body
                if isinstance(n, ast.ClassDef) and n.name == name)
    node.bases = [] if parent is None else [ast.Name(id=parent, ctx=ast.Load())]
    node.body = [n for n in node.body if isinstance(n, ast.FunctionDef) and n.name in methods]
    ns = dict(globals(), QTextCursor=Cursor, QMimeData=Mime, QTimer=Timer)
    mod = ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0),node],type_ignores=[])
    exec(compile(ast.fix_missing_locations(mod),str(path),"exec"), ns)
    return ns[name], ns


Editor, CTX = extract("widgets/code_editor.py","CodeEditor",{
    "insertFromMimeData","_apply_pending_full_paste","replace_document_text",
    "duplicate_current_line_or_selection","delete_current_line_or_selection_lines",
    "_insert_newline_with_indent","_is_mutating_key_event"
}, parent="Widget")
Page, _ = extract("widgets/editor_page.py","EditorPage",{
    "_update_cursor_position","replace_current","replace_all"
})
SourceHighlight, _ = extract("widgets/code_editor.py","SourceHighlighter",{"_apply_rules"})
PythonHighlight, _ = extract("widgets/code_editor.py","PythonHighlighter",{"highlightBlock"})


def editor_for(text, *, start=0, end=None, max_size=25_000_000, read_only=False):
    editor = Editor()
    doc = Document(text)
    cursor = Cursor(doc)
    cursor.setPosition(start)
    if end is not None:
        cursor.setPosition(end, Cursor.MoveMode.KeepAnchor)
    editor.current = cursor
    editor.textCursor = lambda: Cursor(editor.current)
    editor.setTextCursor = lambda cursor: setattr(editor,"current",Cursor(cursor))
    editor.document = lambda: doc
    editor.toPlainText = lambda: doc.text
    editor.blockCount = lambda: len(doc.lines())
    editor.isReadOnly = lambda: read_only
    editor.view_only_edit_attempt = Signal()
    editor.paste_rejected = Signal()
    editor._tab_width_spaces = 4
    editor.MAX_DOCUMENT_CHARACTERS = max_size
    editor.MAX_PASTE_CHARACTERS = 5_000_000
    editor._decoration_timer = SimpleNamespace(stop=lambda:None)
    editor._schedule_decoration_refresh = lambda:None
    editor._highlighter = SimpleNamespace(setDocument=lambda _:None)
    editor.setExtraSelections = lambda _:None
    editor.setFocus = lambda:None
    editor._pending_full_paste = None
    editor._full_paste_generation = 0
    Timer.pending.clear()
    return editor


def page_for(editor, wanted="", replacement="", sensitive=True):
    p = Page()
    p.editor = editor
    p.view_only = False
    p._recovery_text = None
    p.find_input = SimpleNamespace(text=lambda:wanted)
    p.replace_input = SimpleNamespace(text=lambda:replacement)
    p.case_sensitive = SimpleNamespace(isChecked=lambda:sensitive)
    p.status_message = Signal()
    p.position_label = base.Label()
    p.show_view_only_edit_prompt = lambda:p.status_message.emit("view only")
    p._refresh_search_highlights = lambda **kwargs:None
    p._search_query = lambda:wanted
    p.find_next = lambda:False
    return p


class UnicodeTests(unittest.TestCase):
    def test_reference_length(self):
        for s in ("", "ASCII", "olá\u0301", "a😀𐐀z", "👩‍💻", "\ud800", "\udfff"):
            self.assertEqual(utf16_length(s),units(s))
    def test_reference_all_boundaries(self):
        rng = random.Random(216)
        for _ in range(150):
            s = "".join(rng.choice(("a","é","\u0301","😀","𐐀","\n","\u200d"))
                        for _ in range(rng.randrange(40)))
            oracle = boundaries(s)
            mapping = Utf16Offsets(s)
            for i, offset in enumerate(oracle):
                self.assertEqual(mapping.to_qt(i),offset)
                self.assertEqual(mapping.to_python(offset),i)
            for qt in range(oracle[-1]+1):
                self.assertEqual(mapping.to_python(qt),bisect_right(oracle,qt)-1)
    def test_reference_clamping(self):
        m=Utf16Offsets("a😀b")
        self.assertEqual((m.to_qt(-5),m.to_qt(500),m.to_python(-9),m.to_python(100)),(0,4,0,3))
        self.assertEqual(m.to_python(2),1)
    def test_highlight_keyword_after_emoji(self):
        text='x = "😀"; return 1'
        calls=[]
        highlighter=SourceHighlight()
        highlighter.setFormat=lambda *args:calls.append(args)
        highlighter._apply_rules(text,(SimpleNamespace(pattern=re.compile(r"\breturn\b"),text_format="keyword"),))
        self.assertEqual(calls,[(units(text[:text.index("return")]),6,"keyword")])
    def test_highlight_captured_group_and_supplementary_span(self):
        calls=[]
        highlighter=SourceHighlight()
        highlighter.setFormat=lambda *args:calls.append(args)
        text="😀 @target 𐐀😀"
        rules=(SimpleNamespace(pattern=re.compile(r"@(target)"),text_format="group"),
               SimpleNamespace(pattern=re.compile("𐐀😀"),text_format="supplementary"))
        highlighter._apply_rules(text,rules)
        self.assertEqual(calls,[(units(text[:text.index("target")]),6,"group"),
                                (units(text[:text.index("𐐀")]),4,"supplementary")])
    def triple(self,text,state):
        calls=[]; states=[]
        highlighter=PythonHighlight()
        highlighter._rules=()
        highlighter._apply_rules=lambda *args:None
        highlighter.setFormat=lambda *args:calls.append(args)
        highlighter.previousBlockState=lambda:state
        highlighter.setCurrentBlockState=lambda value:states.append(value)
        highlighter._triple_single=re.compile("'''")
        highlighter._triple_double=re.compile('"""')
        highlighter._multiline_string_format="string"
        highlighter.highlightBlock(text)
        return calls,states[-1]
    def test_triple_quote_complete(self):
        for delimiter in ("'''",'"""'):
            prefix="😀 x = "
            content=delimiter+"𐐀😀"+delimiter
            calls,state=self.triple(prefix+content+"; return 1",0)
            self.assertEqual(calls,[(units(prefix),units(content),"string")])
            self.assertEqual(state,0)
    def test_triple_quote_open_and_continue(self):
        for delimiter,state in (("'''",1),('"""',2)):
            prefix="😀 "
            content=delimiter+"𐐀"
            self.assertEqual(self.triple(prefix+content,0),([(units(prefix),units(content),"string")],state))
            self.assertEqual(self.triple("😀𐐀",state),([(0,4,"string")],state))
            self.assertEqual(self.triple("😀"+delimiter+"; return",state),([(0,5,"string")],0))
    def test_indent_before_colon_after_emoji(self):
        line='if x == "😀":'
        e=editor_for(line,start=units(line[:-1]))
        e._insert_newline_with_indent()
        self.assertEqual(e.document().text,line[:-1]+"\n:")
    def test_indent_after_colon_after_emoji(self):
        line='    if x == "😀":'
        e=editor_for(line,start=units(line))
        e._insert_newline_with_indent()
        self.assertEqual(e.document().text,line+"\n        ")
    def test_logical_column_and_total_utf16_characters(self):
        e=editor_for("first\n😀𐐀x",start=units("first\n😀𐐀"))
        p=page_for(e)
        p._update_cursor_position()
        self.assertEqual(p.position_label.text,"Ln 2/2, Col 3, Char 11")
    def test_paste_over_limit_refused(self):
        e=editor_for("abc",start=3,max_size=4)
        e.insertFromMimeData(Mime("😀"))
        self.assertEqual(e.document().text,"abc")
        self.assertEqual(len(e.paste_rejected.calls),1)
    def test_paste_exact_boundary_and_selection(self):
        e=editor_for("a😀b",start=1,end=3,max_size=4)
        e.insertFromMimeData(Mime("𐐀"))
        self.assertEqual(e.document().text,"a𐐀b")
        self.assertEqual(e.paste_rejected.calls,[])
    def test_paste_codepoint_clipboard_cap_retained(self):
        e=editor_for("",max_size=8)
        e.MAX_PASTE_CHARACTERS=2
        e.insertFromMimeData(Mime("😀𐐀"))
        self.assertEqual(e.document().text,"😀𐐀")
        e.insertFromMimeData(Mime("abc"))
        self.assertEqual(e.document().text,"😀𐐀")
        self.assertEqual(len(e.paste_rejected.calls),1)
    def test_full_paste_deferred_and_checked_again(self):
        e=editor_for("abc",start=0,end=3,max_size=4)
        e.insertFromMimeData(Mime("😀𐐀"))
        self.assertEqual(e.document().text,"abc")
        self.assertEqual(len(Timer.pending),1)
        Timer.pending[0]()
        self.assertEqual(e.document().text,"😀𐐀")
        self.assertEqual(e.document().begin_count,e.document().end_count)
    def test_full_paste_boundary_exceeds_limit_not_queued(self):
        e=editor_for("abc",start=0,end=3,max_size=3)
        e.insertFromMimeData(Mime("😀𐐀"))
        self.assertEqual(e.document().text,"abc")
        self.assertFalse(Timer.pending)
    def test_replace_document_guard(self):
        e=editor_for("old",max_size=3)
        self.assertFalse(e.replace_document_text("😀𐐀"))
        self.assertEqual(e.document().text,"old")
        self.assertTrue(e.replace_document_text("😀a"))
        self.assertEqual(e.document().text,"😀a")
    def test_duplicate_line_uses_units(self):
        e=editor_for("😀",max_size=4)
        e.duplicate_current_line_or_selection()
        self.assertEqual(e.document().text,"😀")
        e.MAX_DOCUMENT_CHARACTERS=5
        e.duplicate_current_line_or_selection()
        self.assertEqual(e.document().text,"😀\n😀")
    def test_duplicate_selection_uses_units(self):
        e=editor_for("a😀",start=1,end=3,max_size=4)
        e.duplicate_current_line_or_selection()
        self.assertEqual(e.document().text,"a😀")
        e.MAX_DOCUMENT_CHARACTERS=5
        e.duplicate_current_line_or_selection()
        self.assertEqual(e.document().text,"a😀😀")
    def test_replace_current_uses_units(self):
        e=editor_for("aX",start=1,end=2,max_size=2)
        p=page_for(e,"X","😀")
        self.assertFalse(p.replace_current())
        self.assertEqual(e.document().text,"aX")
        e.MAX_DOCUMENT_CHARACTERS=3
        self.assertTrue(p.replace_current())
        self.assertEqual(e.document().text,"a😀")
    def test_replace_all_preflight_does_not_allocate(self):
        e=editor_for("aaaa",max_size=7)
        p=page_for(e,"a","😀")
        pattern=re.compile("a")
        class Guarded:
            def finditer(self,source): return pattern.finditer(source)
            def subn(self,*args):
                raise AssertionError("must not allocate oversized result")
        with patch.object(re,"compile",return_value=Guarded()):
            self.assertEqual(p.replace_all(),0)
        self.assertEqual(e.document().text,"aaaa")
    def test_replace_all_case_insensitive_preflight(self):
        e=editor_for("AaAa",max_size=7)
        p=page_for(e,"a","𐐀",False)
        pattern=re.compile("a",re.IGNORECASE)
        class Guarded:
            def finditer(self,source): return pattern.finditer(source)
            def subn(self,*args): raise AssertionError("must not allocate")
        with patch.object(re,"compile",return_value=Guarded()):
            self.assertEqual(p.replace_all(),0)
        self.assertEqual(e.document().text,"AaAa")
    def test_replace_all_case_insensitive_literal_semantics(self):
        e=editor_for("İ i X . 𐐀",max_size=15)
        self.assertEqual(page_for(e,"i","😀",False).replace_all(),2)
        self.assertEqual(e.document().text,"😀 😀 X . 𐐀")
        self.assertEqual(page_for(e,".","𐐀",True).replace_all(),1)
        self.assertEqual(e.document().text,"😀 😀 X 𐐀 𐐀")
    def test_replace_all_shrinking_and_exact_limit(self):
        e=editor_for("😀😀",max_size=2)
        self.assertEqual(page_for(e,"😀","x").replace_all(),2)
        self.assertEqual(e.document().text,"xx")
        e.MAX_DOCUMENT_CHARACTERS=4
        self.assertEqual(page_for(e,"x","😀").replace_all(),2)
        self.assertEqual(e.document().text,"😀😀")
    def test_replace_all_no_match_or_allocation_failure(self):
        e=editor_for("abc",max_size=8)
        p=page_for(e,"x","😀")
        self.assertEqual(p.replace_all(),0)
        e.toPlainText=lambda: (_ for _ in ()).throw(MemoryError("test"))
        self.assertEqual(p.replace_all(),0)
        self.assertEqual(e.document().text,"abc")
    def test_decoded_load_limit(self):
        env=base.IntegrityTests()
        env.setUp()
        self.addCleanup(env.doCleanups)
        path=env.path; page=env.page
        old=page.editor.text; snapshot=page.file_disk_snapshot
        page.editor.MAX_DOCUMENT_CHARACTERS=3
        path.write_bytes("😀𐐀".encode("utf-8"))
        self.assertFalse(page.load_from_disk())
        self.assertEqual(page.editor.text,old)
        self.assertEqual(page.file_disk_snapshot,snapshot)
        page.editor.MAX_DOCUMENT_CHARACTERS=4
        self.assertTrue(page.load_from_disk())
        self.assertEqual(page.editor.text,"😀𐐀")
    def assert_delete(self,text,start,end,expected):
        e=editor_for(text,start=start,end=end)
        e.delete_current_line_or_selection_lines()
        d=e.document()
        self.assertEqual(d.text,expected)
        self.assertEqual((d.begin_count,d.end_count),(1,1))
        if text!=expected:
            self.assertEqual(len(d.history),1)
            d.undo()
            self.assertEqual(d.text,text)
    def test_delete_middle_line(self):
        self.assert_delete("a\n😀b\nc",units("a\n😀"),None,"a\nc")
    def test_delete_selection_ends_at_next_block(self):
        text="a😀\nb𐐀\nc"
        self.assert_delete(text,units("a😀"),units("a😀\nb𐐀\n"),"c")
    def test_delete_reverse_selection(self):
        text="a😀\nb𐐀\nc"
        self.assert_delete(text,units("a😀\n"),1,"b𐐀\nc")
    def test_delete_last_line(self):
        self.assert_delete("a\n😀",units("a\n😀"),None,"a")
    def test_delete_only_line_empty_and_trailing_line(self):
        self.assert_delete("😀",2,None,"")
        self.assert_delete("",0,None,"")
        self.assert_delete("a\n",2,None,"a")
    def test_delete_line_read_only(self):
        e=editor_for("a\n😀",start=2,read_only=True)
        e.delete_current_line_or_selection_lines()
        self.assertEqual(e.document().text,"a\n😀")
        self.assertEqual(e.document().begin_count,0)
        self.assertEqual(len(e.view_only_edit_attempt.calls),1)


if __name__=="__main__":
    unittest.main(verbosity=2)
