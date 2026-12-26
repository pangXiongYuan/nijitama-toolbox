# -*- coding: utf-8 -*-
"""日志页的显示与批量刷新，从 app.py 拆出。"""
from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication
import paths
import sessionlog


class LogMixin:
    def _show_log_lines(self, lines):
        """一次重绘写入一批行，避免后台连续打日志时逐行刷新卡住界面。"""
        self.txt_log.setUpdatesEnabled(False)
        try:
            for line in lines:
                self.txt_log.appendPlainText(line)
            self.txt_log.moveCursor(QTextCursor.End)
        finally:
            self.txt_log.setUpdatesEnabled(True)
        buf = getattr(self, "_recent_lines", None)
        if buf is None:
            buf = self._recent_lines = []
        buf.extend(lines)
        if len(buf) > 4:
            del buf[:-4]
        if hasattr(self, "lbl_recent"):
            self.lbl_recent.setText("\n".join(buf) if buf else "还没有日志")
        sessionlog.write("\n".join(lines), paths.DATA_DIR / "session.log")

    def append_log(self, text: str):
        self._show_log_lines([str(text)])

    def _queue_log(self, text):
        """后台线程的日志先进缓冲区，同一轮事件循环合并刷新。"""
        pending = getattr(self, "_pending_log_lines", None)
        if pending is None:
            pending = self._pending_log_lines = []
        pending.append(str(text))
        if not getattr(self, "_log_flush_scheduled", False):
            self._log_flush_scheduled = True
            QTimer.singleShot(0, self._flush_pending_logs)

    def _flush_pending_logs(self):
        self._log_flush_scheduled = False
        pending = getattr(self, "_pending_log_lines", [])
        self._pending_log_lines = []
        if pending:
            self._show_log_lines(pending)

    def _clear_logs(self):
        # 已经排队但还没画出来的旧日志不能清空后又冒出来。
        self._pending_log_lines = []
        self.txt_log.clear()
        self._recent_lines = []
        if hasattr(self, "lbl_recent"):
            self.lbl_recent.setText("还没有日志")

    def _copy_log(self):
        QApplication.clipboard().setText(self.txt_log.toPlainText())
        self.statusBar().showMessage("日志已复制", 3000)
        self._toast("已复制", "全部日志已复制到剪贴板")
