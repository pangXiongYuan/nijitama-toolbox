# -*- coding: utf-8 -*-
"""界面拆分后的离屏回归：不启动游戏、浏览器，不读写真实配置或日志。"""
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit

import app
import ui_dialogs
import ui_farm
import ui_launch
import ui_log
import ui_settings
import ui_update
from ui_log import LogMixin

_APP = QApplication.instance() or QApplication([])


class _Button:
    def __init__(self):
        self.enabled = True
        self.text = ""

    def setEnabled(self, value):
        self.enabled = bool(value)

    def setText(self, text):
        self.text = text


class _Text:
    def __init__(self):
        self.value = ""

    def setText(self, value):
        self.value = value


class _Progress:
    def __init__(self):
        self.maximum = 0
        self.value = 0

    def setMaximum(self, value):
        self.maximum = value

    def setValue(self, value):
        self.value = value


class _Status:
    def __init__(self):
        self.messages = []

    def showMessage(self, message, timeout=0):
        self.messages.append((message, timeout))


class _Mode:
    def currentData(self):
        return "normal"

    def currentText(self):
        return "普通模式"


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class FakeWorker:
    instances = []
    fail_next = False

    def __init__(self, cfg, owner, start_done=0):
        self.cfg = cfg
        self.owner = owner
        self.start_done = start_done
        self.running = False
        self.start_calls = 0
        self.stop_requests = 0
        self.sig_log = _Signal()
        self.sig_status = _Signal()
        self.sig_progress = _Signal()
        self.sig_done = _Signal()
        FakeWorker.instances.append(self)

    def start(self):
        self.start_calls += 1
        if FakeWorker.fail_next:
            FakeWorker.fail_next = False
            raise RuntimeError("模拟线程启动失败")
        self.running = True

    def isRunning(self):
        return self.running

    def request_stop(self):
        self.stop_requests += 1

    def deleteLater(self):
        pass


class _Harness(ui_launch.LaunchMixin, LogMixin):
    def __init__(self):
        self.txt_log = QPlainTextEdit()
        self.lbl_recent = QLabel()
        self._recent_lines = []
        self._pending_log_lines = []
        self._log_flush_scheduled = False
        self.cfg = {"runs": 3, "stages": ["1-1"], "run_progress": {}}
        self.worker = None
        self._run_active = False
        self._stop_requested = False
        self.cb_mode = _Mode()
        self.progress = _Progress()
        self.lbl_state = _Text()
        self.status = _Status()
        self.btn_start = _Button()
        self.btn_pause = _Button()
        self.btn_stop = _Button()
        self.btn_pause.text = "暂停"
        self.saved = []
        self.minimized = 0
        self.resume_calls = []
        self.resume_hook = None

    def statusBar(self):
        return self.status

    def showMinimized(self):
        self.minimized += 1

    def _collect_cfg(self):
        return "测试副本"

    def _ask_resume(self, target):
        self.resume_calls.append(target)
        if self.resume_hook is not None:
            self.resume_hook(target)
        return 0

    def _save_progress(self, cur, total, why=""):
        self.saved.append((cur, total, why))

    def _refresh_conn(self):
        pass

    def _toast(self, *args, **kwargs):
        pass


class SplitCompatibility(unittest.TestCase):
    def test_main_window_keeps_exports_and_mixin_order(self):
        self.assertTrue(issubclass(app.MainWindow, ui_farm.FarmMixin))
        self.assertTrue(issubclass(app.MainWindow, ui_settings.SettingsMixin))
        self.assertTrue(issubclass(app.MainWindow, ui_update.UpdateMixin))
        self.assertTrue(issubclass(app.MainWindow, ui_launch.LaunchMixin))
        self.assertTrue(issubclass(app.MainWindow, LogMixin))
        self.assertIs(app.DarkMsg, ui_dialogs.DarkMsg)
        self.assertIs(app.UpdateProgress, ui_dialogs.UpdateProgress)
        self.assertIs(app.HelpOverlay, ui_dialogs.HelpOverlay)
        self.assertIs(app.MainWindow.on_start, ui_launch.LaunchMixin.on_start)
        self.assertIs(app.MainWindow.on_stop, ui_launch.LaunchMixin.on_stop)
        self.assertIs(app.MainWindow.append_log, LogMixin.append_log)
        # 拆分出来的模块只用标准导入即可加载，不依赖旧 app 中的全局定义。
        for name in ("ui_common", "ui_dialogs", "ui_farm", "ui_settings",
                     "ui_update", "ui_launch", "ui_log"):
            self.assertTrue(Path(__file__).resolve().parents[1].joinpath(name + ".py").is_file())


class LogRefresh(unittest.TestCase):
    def test_burst_logs_are_flushed_together_and_keep_order(self):
        h = _Harness()
        with patch.object(ui_log.sessionlog, "write") as write:
            for line in ("1", "2", "3", "4", "5"):
                h._queue_log(line)
            self.assertEqual(h.txt_log.toPlainText(), "")
            self.assertEqual(write.call_count, 0)
            QApplication.processEvents()
            self.assertEqual(h.txt_log.toPlainText().splitlines(), ["1", "2", "3", "4", "5"])
            self.assertEqual(h.lbl_recent.text(), "2\n3\n4\n5")
            self.assertEqual(write.call_count, 1)
            self.assertEqual(write.call_args.args[0], "1\n2\n3\n4\n5")
            QApplication.processEvents()
            self.assertEqual(h.txt_log.toPlainText().splitlines(), ["1", "2", "3", "4", "5"])

    def test_clear_drops_logs_still_waiting_to_be_painted(self):
        h = _Harness()
        with patch.object(ui_log.sessionlog, "write") as write:
            h.append_log("old line")
            h._queue_log("queued before clear")
            h._clear_logs()
            QApplication.processEvents()
            self.assertEqual(h.txt_log.toPlainText(), "")
            self.assertEqual(h.lbl_recent.text(), "还没有日志")
            h._queue_log("after clear")
            QApplication.processEvents()
            self.assertEqual(h.txt_log.toPlainText(), "after clear")
            self.assertEqual(write.call_count, 2)


class RunControl(unittest.TestCase):
    def setUp(self):
        FakeWorker.instances = []
        FakeWorker.fail_next = False
        self.h = _Harness()
        self.patches = [
            patch.dict(sys.modules, {"worker": types.SimpleNamespace(BotWorker=FakeWorker)}),
            patch.object(ui_launch.config, "save"),
            patch.object(ui_launch.DarkMsg, "info"),
            patch.object(ui_launch.DarkMsg, "warn"),
            patch("ui_launch.QTimer.singleShot"),
            patch.object(ui_log.sessionlog, "write"),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_double_click_and_reentrant_start_create_one_worker(self):
        def reenter(_target):
            self.assertFalse(self.h.on_start())

        self.h.resume_hook = reenter
        self.assertTrue(self.h.on_start())
        self.assertFalse(self.h.on_start())
        self.assertEqual(self.h.resume_calls, [3])
        self.assertEqual(len(FakeWorker.instances), 1)
        worker = FakeWorker.instances[0]
        self.assertEqual(worker.start_calls, 1)
        self.assertFalse(self.h.btn_start.enabled)
        self.assertTrue(self.h.btn_stop.enabled)
        self.assertEqual(self.h.lbl_state.value, "启动中…")
        self.assertIn("请勿重复启动", self.h.status.messages[-1][0])

    def test_stop_is_idempotent_and_done_restores_controls_with_ordered_log(self):
        self.assertTrue(self.h.on_start())
        worker = self.h.worker
        self.assertTrue(self.h.on_stop())
        self.assertFalse(self.h.on_stop())
        self.assertEqual(worker.stop_requests, 1)
        self.assertIn("正在停止", self.h.lbl_state.value)
        self.assertFalse(self.h.btn_stop.enabled)
        self.assertFalse(self.h.btn_pause.enabled)
        self.assertIn("已发出停止请求", self.h.status.messages[-1][0])
        self.assertEqual(sum("已发出停止请求" in line for line in self.h._recent_lines), 1)

        worker.sig_status.emit("收尾中")
        self.assertEqual(self.h.lbl_state.value, "收尾中")
        worker.sig_log.emit("最后一条后台日志")
        worker.running = False
        worker.sig_done.emit("已停止", 2)
        lines = self.h.txt_log.toPlainText().splitlines()
        self.assertLess(lines.index("最后一条后台日志"), lines.index("===== 已停止 ====="))
        self.assertEqual(self.h.lbl_state.value, "已停止")
        self.assertEqual(self.h.status.messages[-1][0], "已停止")
        self.assertTrue(self.h.btn_start.enabled)
        self.assertFalse(self.h.btn_stop.enabled)
        self.assertFalse(self.h._run_active)
        self.assertEqual(self.h.saved[-1], (2, 3, "已停止"))
        self.assertEqual(lines.count("最后一条后台日志"), 1)
        self.assertFalse(self.h.on_stop())

    def test_failed_start_releases_guard_and_buttons(self):
        FakeWorker.fail_next = True
        self.assertFalse(self.h.on_start())
        self.assertIsNone(self.h.worker)
        self.assertFalse(self.h._run_active)
        self.assertTrue(self.h.btn_start.enabled)
        self.assertFalse(self.h.btn_stop.enabled)
        self.assertEqual(self.h.lbl_state.value, "启动失败")
        self.assertIn("启动失败", self.h.txt_log.toPlainText())
        self.assertTrue(self.h.on_start())
        self.assertEqual(len(FakeWorker.instances), 2)
        self.assertTrue(self.h.worker.running)


if __name__ == "__main__":
    unittest.main()
