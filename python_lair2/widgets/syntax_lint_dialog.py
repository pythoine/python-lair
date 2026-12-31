# Python Lair 2
# Copyright (C) 2026 Bruno Machado
# SPDX-License-Identifier: GPL-3.0-or-later
"""Modeless Python syntax and optional Ruff checker, ported from Sheepy Pad."""

from __future__ import annotations

import codecs
from pathlib import Path

from PyQt6.QtCore import QProcess, QProcessEnvironment, QTimer, Qt
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QTextEdit, QVBoxLayout, QWidget


class SyntaxLintDialog(QDialog):
    """A non-modal, cancellable two-stage check independent of script execution."""

    MAX_DISPLAY_CHARACTERS = 20_000
    SYNTAX_TIMEOUT_MS = 15_000
    LINT_TIMEOUT_MS = 30_000

    def __init__(
        self,
        window: QWidget,
        *,
        syntax_command: list[str],
        lint_command: list[str] | None,
        lint_name: str,
        working_directory: Path,
        environment: dict[str, str],
        interpreter_description: str,
    ) -> None:
        super().__init__(window)
        self.setWindowTitle(f"Syntax / Lint Check — {Path(syntax_command[-1]).name}")
        self.setWindowIcon(window.windowIcon())
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.resize(610, 350)
        self._syntax_command = syntax_command
        self._lint_command = lint_command
        self._lint_name = lint_name
        self._interpreter_description = interpreter_description
        self._phase = "syntax"
        self._stop_reason: str | None = None
        self._finished = False
        self._started = False
        self._closing = False
        self._output = ""
        self._output_truncated = False
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

        layout = QVBoxLayout(self)
        self.status_label = QLabel("Preparing syntax check…", self)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.output_display = QTextEdit(self)
        self.output_display.setReadOnly(True)
        layout.addWidget(self.output_display, 1)
        self.cancel_button = QPushButton("Cancel", self)
        self.cancel_button.clicked.connect(self._cancel_or_close)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

        # A separate QProcess must not change the normal Run/Stop process.
        self._process = QProcess(self)
        self._process.setWorkingDirectory(str(working_directory))
        self._process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process_env = QProcessEnvironment()
        for key, value in environment.items():
            process_env.insert(key, value)
        self._process.setProcessEnvironment(process_env)
        self._process.readyReadStandardOutput.connect(self._read_output)
        self._process.finished.connect(self._process_finished)
        self._process.started.connect(self._process_started)
        self._process.errorOccurred.connect(self._process_error)

        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(self._timed_out)

    def begin(self) -> None:
        """Start only after the modeless dialog is visible."""
        if not self._started:
            self._started = True
            self._start_phase("syntax")

    def _append_output(self, text: str) -> None:
        if not text or self._output_truncated:
            return
        remaining = self.MAX_DISPLAY_CHARACTERS - len(self._output)
        if remaining > 0:
            self._output += text[:remaining]
        if len(text) > max(0, remaining):
            self._output_truncated = True
        shown = self._output
        if self._output_truncated:
            shown += "\n[Output truncated at 20,000 characters.]"
        self.output_display.setPlainText(shown)

    def _read_output(self) -> None:
        # Drain every notification, including after the display cap, so the
        # process buffer is not retained in application-managed strings.
        chunk = bytes(self._process.readAllStandardOutput())
        if chunk:
            self._append_output(self._decoder.decode(chunk, final=False))

    def _start_phase(self, phase: str) -> None:
        if self._closing or self._finished:
            return
        self._decoder.reset()
        self._phase = phase
        self._stop_reason = None
        self._append_output(("\n" if self._output else "") +
                            ("Syntax check:\n" if phase == "syntax" else f"{self._lint_name} lint check:\n"))
        command = self._syntax_command if phase == "syntax" else self._lint_command
        if command is None:
            self._complete("No compatible optional linter was found; syntax passed.")
            return
        timeout_ms = (self.SYNTAX_TIMEOUT_MS if phase == "syntax"
                      else self.LINT_TIMEOUT_MS)
        self.status_label.setText(
            ("Checking syntax…" if phase == "syntax" else
             f"Syntax OK. Checking with {self._lint_name}…")
        )
        self._timeout.start(timeout_ms)
        self._process.start(command[0], command[1:])

    def _process_started(self) -> None:
        if self._closing or self._stop_reason:
            self._process.kill()

    def _process_error(self, error: QProcess.ProcessError) -> None:
        if self._closing or self._finished:
            return
        if error == QProcess.ProcessError.FailedToStart:
            self._timeout.stop()
            if self._stop_reason:
                self._process_finished(-1, QProcess.ExitStatus.CrashExit)
                return
            reason = self._process.errorString()
            if self._phase == "syntax":
                self._complete(f"Syntax check could not start: {reason}")
            else:
                self._complete(f"Syntax OK; {self._lint_name} could not start: {reason}")

    def _process_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        self._timeout.stop()
        self._read_output()
        self._append_output(self._decoder.decode(b"", final=True))
        if self._closing or self._finished:
            return
        if self._stop_reason == "cancelled":
            self._complete("Syntax / Lint Check cancelled.")
            return
        if self._stop_reason == "timeout":
            if self._phase == "syntax":
                self._complete("Syntax check timed out after 15 seconds. Lint was not run.")
            else:
                self._complete(f"Syntax OK; {self._lint_name} timed out after 30 seconds.")
            return
        if status != QProcess.ExitStatus.NormalExit:
            label = "Syntax check" if self._phase == "syntax" else self._lint_name
            self._complete(f"{label} crashed or was terminated unexpectedly.")
            return
        if self._phase == "syntax":
            if exit_code != 0:
                self._complete("Syntax errors reported by the interpreter.")
            elif self._lint_command is None:
                self._complete(f"Syntax OK using {self._interpreter_description}. "
                               "No compatible optional linter was found.")
            else:
                self._start_phase("lint")
        elif exit_code == 0:
            self._complete(f"Syntax OK. {self._lint_name}: no issues reported.")
        else:
            self._complete(f"Syntax OK. {self._lint_name} reported issues (exit {exit_code}).")

    def _complete(self, summary: str) -> None:
        if self._finished or self._closing:
            return
        self._finished = True
        self._timeout.stop()
        self.status_label.setText(summary)
        self.cancel_button.setText("Close")
        self.cancel_button.setEnabled(True)
        self._append_output("\n" + summary)

    def _cancel_or_close(self) -> None:
        if self._finished:
            self.close()
            return
        if self._closing or self._stop_reason:
            return
        self._stop_reason = "cancelled"
        self._timeout.stop()
        self.cancel_button.setEnabled(False)
        self.status_label.setText("Cancelling check…")
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
        else:
            self._complete("Syntax / Lint Check cancelled.")

    def _timed_out(self) -> None:
        if self._finished or self._closing or self._stop_reason:
            return
        self._stop_reason = "timeout"
        self._timeout.stop()
        self.cancel_button.setEnabled(False)
        self.status_label.setText("Stopping check after timeout…")
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
        else:
            self._process_finished(-1, QProcess.ExitStatus.CrashExit)

    def _stop_for_close(self) -> bool:
        # Never let parent shutdown orphan a still-running checker. The
        # bounded wait applies only to closing, not ordinary cancellation.
        self._closing = True
        self._timeout.stop()
        if self._process.state() != QProcess.ProcessState.NotRunning:
            if not self._stop_reason:
                self._stop_reason = "cancelled"
            self.cancel_button.setEnabled(False)
            self.status_label.setText("Stopping check…")
            self._process.kill()
            self._process.waitForFinished(1000)
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._closing = False
            return False
        return True

    def reject(self) -> None:
        # Escape uses the same cleanup as the window close button.
        if self._stop_for_close():
            super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._stop_for_close():
            super().closeEvent(event)
        else:
            event.ignore()
