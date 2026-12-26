# -*- coding: utf-8 -*-
"""
app.py —— にじたま 工具箱（PySide6 深色卡片式界面）

左侧导航：启动游戏 / 刷本 / 设置 / 日志
详细功能说明见同目录的「功能说明.txt」
"""
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import (QByteArray, QRectF, QSize, Qt, QThread, QTimer, QUrl,
                            Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPixmap, QTextCursor)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QFrame,
    QHBoxLayout, QAbstractItemView, QAbstractSpinBox, QGridLayout, QHeaderView, QLabel,
    QListWidget, QListWidgetItem, QScrollArea,
    QStackedWidget, QStatusBar, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser,
    QVBoxLayout, QWidget,
)

# Fluent 组件。输入类沿用原来的变量名，页面里的读写、信号槽不用改；
# 按钮、对话框这些外观差异大的在下面对应位置逐个换成了 Fluent 版本。
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CardWidget, CheckBox, FluentIcon,
    FluentWindow, InfoBar, InfoBarPosition, LineEdit, MessageBoxBase, Pivot,
    PlainTextEdit, PrimaryPushButton, ProgressBar, PushButton,
    SubtitleLabel, Theme, setTheme, setThemeColor,
)
QLineEdit = LineEdit
QProgressBar = ProgressBar
QPlainTextEdit = PlainTextEdit

import account
import config
import gamebot
import paths
import sessionlog
import updater
import weekdaylog
from version import APP_NAME, VERSION

HERE = paths.HERE
from uiwidgets import (ASSETS, CDP_PORT, svg_pixmap, icon, ConnProbe, ToggleSwitch,
                        CheckList, ChipSpinBox, PlanChip, Card, Accordion, Banner,
                        DataComboBox, SpinBox, DoubleSpinBox)
QComboBox = DataComboBox      # 兼容老代码 addItem(文字, 数据) 的写法
QDoubleSpinBox = DoubleSpinBox   # 带 PySide6 6.12 输入框布局修正的 Fluent 数值框
QSpinBox = SpinBox

GAME_URL = "https://nijitama.app/switchSession/tamacolle"
from ui_dialogs import DarkMsg, UpdateMsg, UpdateProgress


"""更新提示、下载进度、安装与收尾。"""

class UpdateMixin(object):
    update_found = Signal(dict)
    update_done = Signal(bool, str)
    update_progress = Signal(int, int, str)
    def _confirm_update(self):
        if updater.confirm_start():
            self._show_notes(True)

    def _show_notes(self, updated=False):
        from pathlib import Path
        import sys
        root = Path(sys.executable if updater.is_frozen() else __file__).resolve().parent
        folder = root / 'docs' if updater.is_frozen() else root
        def read_note(name):
            try:
                return (folder / name).read_text(encoding='utf-8-sig').strip()
            except (OSError, UnicodeError):
                return ''
        notes = read_note('release-notes.txt')
        history = read_note('CHANGELOG.md')
        version = updater.current_version()
        dlg = UpdateMsg(self, ('已更新至 v' if updated else '更新公告 · v') + version,
                        updater.format_notes(notes, history, version, updated), False)
        dlg.cancelButton.setText('知道了')
        dlg.webButton.setText('查看发布页')
        dlg.exec()
        if dlg.choice == 2:
            QDesktopServices.openUrl(QUrl(updater.RELEASES_PAGE))

    def _check_update(self):
        if not self.cfg.get("check_update", True):
            return
        if not updater.is_frozen():
            return                      # 源码版跳过，别把 pythonw 换掉
        threading.Thread(target=self._check_update_bg, daemon=True).start()

    def _check_update_bg(self):
        try:
            info = updater.fetch_latest()
        except Exception:
            info = None
        if info and info.get("have_update"):
            self.update_found.emit(info)

    def _on_update_found(self, info):
        if self.worker and self.worker.isRunning():
            return                      # 刷本中不打扰，下次启动再说
        try:
            ver = info.get("version") or ""
            notes = (info.get("notes") or "").strip()
            size = info.get('size') or 0
            text = f'当前版本 v{updater.current_version()}  →  v{ver}'
            if size:
                text += f'    ·    {size / 1048576:.1f} MB'
            text += '\n全量更新，保留个人设置和登录状态。\n\n'
            text += notes or '该版本未填写更新说明。'
            dlg = UpdateMsg(self, "发现新版本 " + ver, text,
                            can_auto=bool(info.get("update_url")))
            dlg.exec()
            if dlg.choice == 1:
                self._start_update(info)
            elif dlg.choice == 2:
                QDesktopServices.openUrl(QUrl(updater.RELEASES_PAGE))
        except Exception as e:
            self.append_log(f">>> 检查更新出错：{e}")

    def _start_update(self, info):
        url = info.get("update_url")
        if not url:
            return
        ver = info.get("version") or ""
        self._update_dlg = UpdateProgress(self, ver)
        self._cancel_download = threading.Event()
        self._update_dlg.stopButton.clicked.connect(self._cancel_download.set)
        self._update_dlg.show()
        self.append_log(f">>> 正在下载更新 {ver} …")
        self.statusBar().showMessage("下载更新…")
        threading.Thread(target=self._download_update, args=(info,), daemon=True).start()

    def _on_update_progress(self, got, total, msg):
        dlg = getattr(self, "_update_dlg", None)
        if dlg is None:
            return
        if msg:
            dlg.set_stage(msg)
            if "连接" in msg or "备用" in msg:
                dlg.bar.setRange(0, 0)
            elif "下载完成" in msg:
                dlg.bar.setRange(0, 100)
                dlg.bar.setValue(100)
        else:
            dlg.set_progress(got, total)

    def _download_update(self, info):
        ok, msg = False, ""
        try:
            import tempfile
            temp = tempfile.TemporaryDirectory(dir=paths.DATA_DIR)
            from pathlib import Path
            dst = Path(temp.name) / 'update.zip'
            self.update_progress.emit(0, 0, "正在连接更新服务器…")
            ok, msg = updater.download(
                info["update_url"], dst, info=info, cancel=self._cancel_download,
                progress=lambda got, total: self.update_progress.emit(
                    int(got), int(total), ""),
                status=lambda s: self.update_progress.emit(0, 0, s))
            if ok:
                self.update_progress.emit(0, 0, "下载完成，正在解压并替换程序…")
                ok, msg = updater.install_update(dst, info)
            temp.cleanup()
        except Exception as e:
            ok, msg = False, str(e)
        self.update_done.emit(ok, msg)

    def _on_update_done(self, ok, msg):
        self.statusBar().showMessage("就绪")
        dlg = getattr(self, "_update_dlg", None)
        if dlg is not None:
            try:
                dlg.finish()
            except Exception:
                pass
            self._update_dlg = None
        if ok:
            self.close()
        else:
            if msg == "已取消":
                return
            DarkMsg.info(self, "更新失败",
                         "自动更新没成功：\n\n%s\n\n"
                         "接下来打开 Releases 页面，手动下 update 包换掉 exe 也行。" % msg)
            QDesktopServices.openUrl(QUrl(updater.RELEASES_PAGE))
