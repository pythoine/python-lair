#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual checker methods under deterministic Qt stand-ins; native checks when available."""
from __future__ import annotations

import ast
import codecs
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

# Reuse the existing development helpers without changing application imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from script_preflight_check import Main, MAIN_NS


class Signal:
    def __init__(self): self.callbacks = []
    def connect(self, fn): self.callbacks.append(fn)
    def emit(self, *args):
        for fn in list(self.callbacks): fn(*args)


class Control:
    def __init__(self, text="", *args):
        self.text, self.enabled, self.updates = text, True, 0
        self.clicked = Signal()
    def setText(self, text): self.text = text
    def setPlainText(self, text): self.text = text; self.updates += 1
    def setEnabled(self, value): self.enabled = value
    def setWordWrap(self, *args): pass
    def setReadOnly(self, *args): pass


class Layout:
    def __init__(self, *args): pass
    def addWidget(self, *args): pass
    def addLayout(self, *args): pass
    def addStretch(self, *args): pass


class Event:
    accepted = False
    def accept(self): self.accepted = True
    def ignore(self): self.accepted = False


class Dialog:
    def __init__(self, parent):
        self.finished, self.destroyed = Signal(), Signal()
        self.visible = False
        self.raised = self.activated = 0
    def setWindowTitle(self, value): self.title = value
    def setWindowIcon(self, *args): pass
    def setModal(self, value): self.modal = value
    def setAttribute(self, *args): pass
    def resize(self, *args): pass
    def show(self): self.visible = True
    def raise_(self): self.raised += 1
    def activateWindow(self): self.activated += 1
    def reject(self): self.visible = False; self.finished.emit(0)
    def closeEvent(self, event):
        self.reject()
        event.accept()
    def close(self):
        event = Event()
        self.closeEvent(event)
        return event.accepted


class Process:
    ProcessState = SimpleNamespace(NotRunning=0, Starting=1, Running=2)
    ExitStatus = SimpleNamespace(NormalExit=0, CrashExit=1)
    ProcessError = SimpleNamespace(FailedToStart=0, Crashed=1)
    ProcessChannelMode = SimpleNamespace(MergedChannels=1)
    def __init__(self, parent):
        self.readyReadStandardOutput, self.started, self.finished, self.errorOccurred = (
            Signal(), Signal(), Signal(), Signal()
        )
        self.launches, self.waits = [], []
        self.kills = 0
        self.current = self.ProcessState.NotRunning
        self.buffer = b""
        self.wait_succeeds = True
    def setWorkingDirectory(self, cwd): self.cwd = cwd
    def setProcessChannelMode(self, channel): self.channel = channel
    def setProcessEnvironment(self, env): self.env = env
    def start(self, program, args):
        self.launches.append((program, args))
        self.current = self.ProcessState.Starting
    def running(self):
        self.current = self.ProcessState.Running
        self.started.emit()
    def state(self): return self.current
    def readAllStandardOutput(self):
        content, self.buffer = self.buffer, b""
        return content
    def feed(self, content):
        self.buffer += content
        self.readyReadStandardOutput.emit()
    def errorString(self): return "injected failure"
    def fail(self):
        self.current = self.ProcessState.NotRunning
        self.errorOccurred.emit(self.ProcessError.FailedToStart)
    def finish(self, code=0, status=0):
        self.current = self.ProcessState.NotRunning
        self.finished.emit(code, status)
    def kill(self): self.kills += 1
    def waitForFinished(self, ms):
        self.waits.append(ms)
        if self.wait_succeeds: self.finish(-1, self.ExitStatus.CrashExit)
        return self.wait_succeeds


class Environment(dict):
    def insert(self, key, value): self[key] = value


class Timer:
    def __init__(self, parent):
        self.timeout = Signal()
        self.active = False
        self.deadlines = []
    def setSingleShot(self, value): self.single = value
    def start(self, ms): self.deadlines.append(ms); self.active = True
    def stop(self): self.active = False


source = Path(__file__).resolve().parents[1] / "widgets/syntax_lint_dialog.py"
tree = ast.parse(source.read_bytes())
node = next(n for n in tree.body if isinstance(n, ast.ClassDef))
ns = dict(QDialog=Dialog, QProcess=Process, QProcessEnvironment=Environment,
          QTimer=Timer, Qt=SimpleNamespace(WidgetAttribute=SimpleNamespace(WA_DeleteOnClose=1)),
          QVBoxLayout=Layout, QHBoxLayout=Layout, QLabel=Control, QTextEdit=Control, QPushButton=Control,
          QWidget=object, codecs=codecs, Path=Path)
exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec"), ns)
Checker = ns["SyntaxLintDialog"]


class LifecycleTests(unittest.TestCase):
    def make(self, ruff=True):
        d = Checker(SimpleNamespace(windowIcon=lambda: None),
                    syntax_command=["python-test", "-c", "compile", "/test/script.py"],
                    lint_command=["ruff-test", "check", "--no-cache", "/test/script.py"] if ruff else None,
                    lint_name="Ruff", working_directory=Path("/test"), environment={"A":"B"},
                    interpreter_description="python-test (test)")
        d.show(); d.begin()
        return d
    def test_initial_wiring_and_deadline(self):
        d = self.make()
        self.assertFalse(d.modal)
        self.assertIn("script.py", d.title)
        self.assertEqual(d._process.cwd, "/test")
        self.assertEqual(d._process.env, {"A":"B"})
        self.assertEqual(d._process.channel, Process.ProcessChannelMode.MergedChannels)
        self.assertEqual(d._timeout.deadlines, [15000])
        d.begin()
        self.assertEqual(len(d._process.launches), 1)
    def test_optional_linter_missing(self):
        d = self.make(False); d._process.finish()
        self.assertTrue(d._finished)
        self.assertIn("No compatible optional linter", d.status_label.text)
        self.assertEqual(len(d._process.launches), 1)
    def test_success_two_phases(self):
        d = self.make(); d._process.finish()
        self.assertEqual(d._process.launches[-1], ("ruff-test", ["check", "--no-cache", "/test/script.py"]))
        self.assertEqual(d._timeout.deadlines, [15000, 30000])
        self.assertFalse(d._finished)
        d._process.finish()
        self.assertIn("no issues", d.status_label.text)
        self.assertFalse(d._timeout.active)
    def test_syntax_failure_does_not_lint(self):
        d = self.make(); d._process.finish(1)
        self.assertIn("Syntax errors", d.status_label.text)
        self.assertEqual(len(d._process.launches), 1)
    def test_lint_issues(self):
        d = self.make(); d._process.finish(); d._process.finish(1)
        self.assertIn("reported issues (exit 1)", d.status_label.text)
    def test_failed_start_both_phases(self):
        for lint in (False, True):
            with self.subTest(lint=lint):
                d = self.make()
                if lint: d._process.finish()
                d._process.fail()
                self.assertIn("could not start", d.status_label.text)
                self.assertTrue(d.cancel_button.enabled)
                self.assertFalse(d._timeout.active)
    def test_crash_both_phases(self):
        for lint in (False, True):
            with self.subTest(lint=lint):
                d = self.make()
                if lint: d._process.finish()
                d._process.finish(-1, Process.ExitStatus.CrashExit)
                self.assertIn("crashed", d.status_label.text)
                self.assertTrue(d._finished)
    def test_cancel_both_phases_nonblocking(self):
        for lint in (False, True):
            with self.subTest(lint=lint):
                d = self.make()
                if lint: d._process.finish()
                d._process.running(); d._cancel_or_close()
                self.assertFalse(d.cancel_button.enabled)
                self.assertEqual(d._process.waits, [])
                d._timed_out()  # must not override cancellation
                d._process.finish(-1, Process.ExitStatus.CrashExit)
                self.assertIn("cancelled", d.status_label.text)
                self.assertTrue(d.cancel_button.enabled)
                self.assertEqual(d.cancel_button.text, "Close")
                d._cancel_or_close()
                self.assertFalse(d.visible)
    def test_timeout_both_phases_nonblocking(self):
        for lint in (False, True):
            with self.subTest(lint=lint):
                d = self.make()
                if lint: d._process.finish()
                d._timeout.timeout.emit(); d._cancel_or_close()
                self.assertEqual(d._process.waits, [])
                d._process.finish(-1, Process.ExitStatus.CrashExit)
                self.assertIn("30 seconds" if lint else "15 seconds", d.status_label.text)
                self.assertTrue(d.cancel_button.enabled)
    def test_cancel_while_starting(self):
        d = self.make(); d._cancel_or_close()
        d._process.running()
        self.assertEqual(d._process.kills, 2)
        d._process.finish(-1, Process.ExitStatus.CrashExit)
        self.assertIn("cancelled", d.status_label.text)
    def test_failed_start_after_cancel_or_timeout(self):
        for method in ("_cancel_or_close", "_timed_out"):
            d = self.make(); getattr(d, method)(); d._process.fail()
            self.assertTrue(d._finished)
            self.assertTrue(d.cancel_button.enabled)
    def test_bounded_output_continues_draining(self):
        d = self.make()
        d._process.feed(b"x"*22000)
        updates = d.output_display.updates
        for _ in range(20): d._process.feed(b"y"*5000)
        self.assertEqual(d._process.buffer, b"")
        self.assertEqual(len(d._output), 20000)
        self.assertEqual(d.output_display.text.count("[Output truncated"), 1)
        self.assertEqual(d.output_display.updates, updates)
        d._process.finish(1)
        self.assertIn("Syntax errors", d.status_label.text)
    def test_split_unicode_and_final_bytes(self):
        d = self.make(); d._process.feed(b"\xe2\x82"); d._process.feed(b"\xac")
        self.assertIn("€", d._output)
        d._process.feed(b"\xe2"); d._process.finish(1)
        self.assertIn("\ufffd", d._output)
    def test_close_active_checker(self):
        d = self.make(); self.assertTrue(d.close())
        self.assertEqual(d._process.state(), Process.ProcessState.NotRunning)
        self.assertEqual(d._process.waits, [1000])
    def test_escape_active_checker(self):
        d = self.make(); d.reject()
        self.assertEqual(d._process.state(), Process.ProcessState.NotRunning)
        self.assertFalse(d.visible)
    def test_failed_close_wait_vetoes_then_retries(self):
        d = self.make(); d._process.wait_succeeds = False
        self.assertFalse(d.close())
        self.assertTrue(d.visible)
        d._process.finish(-1, Process.ExitStatus.CrashExit)
        self.assertTrue(d.cancel_button.enabled)
        self.assertTrue(d.close())


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.main = Main()
        self.main._closing = self.main._syntax_lint_preparing = False
        self.main._syntax_lint_dialog = None
        self.main.windowIcon = lambda: None
        self.main._current_module = lambda: SimpleNamespace(path=Path("/test/script.py"))
        self.preflights = []
        self.main._prepare_module_for_run = lambda mod: self.preflights.append(mod) or True
        self.main._interpreter_override = lambda: "python-test"
        self.main._resolved_working_directory = lambda mod: Path("/test")
        self.main._active_environment = lambda: {"A":"B"}
        self.main.runtime_launcher = SimpleNamespace(
            resolve_interpreter=lambda *args: ("python-test", (), "test"),
            subprocess_environment=lambda env: env,
            find_host_executable=lambda name: "ruff-test",
        )
        self.main.show_status = lambda msg: None
        self.patch = patch.dict(MAIN_NS, {"SyntaxLintDialog": Checker})
        self.patch.start(); self.addCleanup(self.patch.stop)
    def test_single_dialog_and_late_destroyed(self):
        self.main._syntax_lint_check()
        first = self.main._syntax_lint_dialog
        self.main._syntax_lint_check()
        self.assertIs(self.main._syntax_lint_dialog, first)
        self.assertEqual(len(self.preflights), 1)
        self.assertEqual(first.raised, 1)
        first._process.finish(1)
        self.main._syntax_lint_check()
        self.assertEqual(first.raised, 2)
        self.assertTrue(first.close())
        self.main._syntax_lint_check()
        second = self.main._syntax_lint_dialog
        first.destroyed.emit()
        self.assertIs(self.main._syntax_lint_dialog, second)
    def test_reentrant_preparation(self):
        def prepare(mod):
            self.main._syntax_lint_check()
            return True
        self.main._prepare_module_for_run = prepare
        self.main._syntax_lint_check()
        self.assertIsNotNone(self.main._syntax_lint_dialog)
        self.assertFalse(self.main._syntax_lint_preparing)
    def test_shutdown_close_and_veto(self):
        self.main._syntax_lint_check()
        d = self.main._syntax_lint_dialog; d._process.wait_succeeds = False
        self.assertFalse(self.main._close_syntax_lint_dialog())
        d._process.wait_succeeds = True
        self.assertTrue(self.main._close_syntax_lint_dialog())
        self.main._closing = True
        self.main._syntax_lint_check()
        self.assertIsNone(self.main._syntax_lint_dialog)
    def test_real_python_compile_does_not_execute_or_cache(self):
        self.main._syntax_lint_check()
        args = self.main._syntax_lint_dialog._syntax_command
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "check.py"
            path.write_bytes(b"# coding: latin-1\nraise RuntimeError('caf\xe9')\n")
            cmd = [sys.executable, *args[1:-1], str(path)]
            result = subprocess.run(cmd, cwd=temp, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            path.write_bytes(b"def invalid(\n")
            result = subprocess.run(cmd, cwd=temp, capture_output=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"SyntaxError", result.stderr)
            self.assertEqual(list(Path(temp).iterdir()), [path])


@unittest.skipUnless(importlib.util.find_spec("PyQt6"), "PyQt6 unavailable: native QProcess acceptance outstanding")
class NativeCheckerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
    def make(self, code):
        from PyQt6.QtWidgets import QWidget
        from PyQt6.QtTest import QTest
        from python_lair2.widgets.syntax_lint_dialog import SyntaxLintDialog
        parent = QWidget()
        d = SyntaxLintDialog(parent, syntax_command=[sys.executable, "-c", code],
                             lint_command=None, lint_name="Ruff", working_directory=Path.cwd(),
                             environment=dict(os.environ), interpreter_description=sys.executable)
        d.show(); d.begin()
        return parent, d, QTest
    def wait(self, d, qtest):
        for _ in range(200):
            if d._finished: return
            qtest.qWait(20)
        self.fail("checker did not finish")
    def test_real_qprocess_success(self):
        parent, d, qtest = self.make("print('diagnostic')")
        try:
            self.wait(d, qtest)
            self.assertIn("diagnostic", d._output)
            self.assertTrue(d.cancel_button.isEnabled())
        finally: d.close()
    def test_real_qprocess_cancellation(self):
        parent, d, qtest = self.make("import time; time.sleep(10)")
        try:
            d._cancel_or_close(); self.wait(d, qtest)
            self.assertIn("cancelled", d.status_label.text())
            self.assertTrue(d.cancel_button.isEnabled())
        finally: d.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
