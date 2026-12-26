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
from ui_common import CHAPTERED, THEME_NAMES, WINDOW_PRESETS, _button
from ui_dialogs import DarkMsg


"""设置页、配置收集与保存、主题入口和账号保存。"""

class SettingsMixin(object):
    def _page_settings(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(14)

        head = QLabel("设置")
        head.setObjectName("PageTitle")
        v.addWidget(head)

        # 主题原来在侧栏底部，侧栏交给 Fluent 导航后挪到设置页第一项
        ctheme = Card("settings", "界面风格", "深色 / 半透明（按深色显示）/ 亮色，切换后立即生效并记住")
        self.cb_theme = QComboBox()
        for key, name in THEME_NAMES:
            self.cb_theme.addItem(name, key)
        idx = self.cb_theme.findData(self._theme)
        self.cb_theme.setCurrentIndex(idx if idx >= 0 else 0)
        self.cb_theme.setMinimumWidth(180)
        self.cb_theme.currentIndexChanged.connect(self._on_theme_changed)
        ctheme.add_right(self.cb_theme)
        v.addWidget(ctheme)

        c1 = Card("monitor", "窗口大小")
        self.cb_win_set = QComboBox()
        for key, name, *_r in WINDOW_PRESETS:
            self.cb_win_set.addItem(name, key)
        self.cb_win_set.setMinimumWidth(220)
        self.cb_win_set.setCurrentIndex(
            0 if self.cfg.get("window_mode", "small") == "small" else 1)
        self.cb_win_set.currentIndexChanged.connect(self._sync_window_preset)
        c1.add_right(self.cb_win_set)
        v.addWidget(c1)

        c2 = Card("power", "启动时打开声音")
        self.sw_sound = ToggleSwitch(bool(self.cfg.get("sound", True)))
        self.sw_sound.toggled.connect(lambda _v: self._refresh_run_cfg())
        c2.add_right(self.sw_sound)
        v.addWidget(c2)

        c3 = Card("gamepad-2", "无头模式")
        self.sw_headless = ToggleSwitch(bool(self.cfg.get("headless", False)))
        self.sw_headless.toggled.connect(lambda _v: self._refresh_run_cfg())
        c3.add_right(self.sw_headless)
        v.addWidget(c3)

        c4 = Card("settings", "显卡渲染")
        self.cb_gpu = QComboBox()
        self.cb_gpu.addItem("自动（推荐）", "auto")
        self.cb_gpu.addItem("强制独显", "force")
        self.cb_gpu.addItem("软件渲染", "swiftshader")
        self.cb_gpu.setCurrentIndex(max(0, self.cb_gpu.findData(self._gpu_mode())))
        self.cb_gpu.setToolTip(
            "自动：不传 GPU 参数，交给 Chrome 判断\n"
            "强制独显：D3D11，省 CPU，驱动不稳时可能冻画面\n"
            "软件渲染：应急用，部分游戏会白屏")
        c4.add_right(self.cb_gpu)
        v.addWidget(c4)

        cupd = Card("circle-dot", "启动时检查更新")
        self.sw_update = ToggleSwitch(bool(self.cfg.get("check_update", True)))
        self.sw_update.setToolTip(
            "打包版才有用：发现新版本弹窗，可以一键更新\n"
            "全量更新程序和运行库，保留设置和登录状态\n"
            "源码版（pythonw app.py）不检查，免得把自己换掉")
        history = PushButton('更新公告')
        history.clicked.connect(lambda: self._show_notes())
        cupd.add_right(history)
        cupd.add_right(self.sw_update)
        v.addWidget(cupd)

        cbr = Card("settings", "浏览器")
        self.cb_browser = QComboBox()
        for key, label in gamebot.BROWSERS:
            self.cb_browser.addItem(label, key)
        self._browser_path = str(self.cfg.get("browser_path") or "")
        self._prev_browser = str(self.cfg.get("browser") or "edge")
        self.cb_browser.blockSignals(True)
        self.cb_browser.setCurrentIndex(
            max(0, self.cb_browser.findData(self._prev_browser)))
        self.cb_browser.blockSignals(False)
        self.cb_browser.setToolTip(
            "自动：Edge 优先，没有再找 Chrome（Windows 一般都有 Edge）\n"
            "Edge / Chrome：只用指定的那个\n"
            "自定义：选中后直接弹文件选择框，挑 Chromium 内核的 exe\n"
            "         （Brave、Vivaldi、Chromium…；Firefox 不行）")
        cbr.add_right(self.cb_browser)
        v.addWidget(cbr)
        self._refresh_browser_item()
        self.cb_browser.currentIndexChanged.connect(self._on_browser_changed)

        cal = Card("settings", "自动登录")
        _mail, _pw = account.load()
        self.ed_email = QLineEdit()
        self.ed_email.setText(_mail)
        self.ed_email.setPlaceholderText("登录邮箱")
        self.ed_email.setFixedWidth(210)
        cal.add_right(self.ed_email)
        self.ed_pw = QLineEdit()
        self.ed_pw.setEchoMode(QLineEdit.Password)
        self.ed_pw.setPlaceholderText("密码（已保存，留空不改）" if _pw else "密码")
        self.ed_pw.setFixedWidth(160)
        cal.add_right(self.ed_pw)

        self.btn_save_acc = _button("保存")
        self.btn_save_acc.setToolTip("只存这一行的登录账号；跟下面「保存设置」互不影响")
        self.btn_save_acc.clicked.connect(self.save_account)
        cal.add_right(self.btn_save_acc)
        v.addWidget(cal)

        save = _button("保存设置", primary=True)
        save.clicked.connect(self.save_settings)
        self.btn_restart = _button("重启程序")
        self.btn_restart.setToolTip(
            "先保存设置，再把自己关掉重开。\n"
            "源码版改完代码不用手动关窗口再双击，点这个就行。")
        self.btn_restart.clicked.connect(self.restart_app)
        row = QHBoxLayout(); row.addWidget(save); row.addWidget(self.btn_restart); row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        return w

    def _collect_cfg(self):
        key, w_, h_, maximized = self._preset()
        entry = self._entry_key()
        chapter = {} if entry not in CHAPTERED else dict(self.cb_chapter.currentData() or {})
        picked = self._ordered_selected()
        self.cfg.update({
            "entry": entry,
            "chapter": chapter,
            "stages": picked,
            "loop_forever": bool(getattr(self, "ck_loop", None) is not None
                                 and self.ck_loop.isChecked() and len(picked) == 1),
            "runs": (0 if (getattr(self, "ck_loop", None) is not None
                           and self.ck_loop.isChecked() and len(picked) == 1)
                     else (sum(int(s.get("times", 1) or 1) for s in picked)
                           if picked else 1)),
            "interval": self.sp_interval.value(),
            "mode": self.cb_mode.currentData(), "after": self.cb_after.currentData(),
            "window_mode": key, "width": w_, "height": h_, "maximized": maximized,
            "headless": self.sw_headless.isChecked(),
            "sound": self.sw_sound.isChecked(),
            "gpu_mode": self.cb_gpu.currentData(),
            "browser": self.cb_browser.currentData() or "edge",
            "browser_path": self._browser_path,
            "bath_auto": True,        # 恒定开：负伤自动入浴不再做成开关
            "tamamori_order": self.cb_tm_order.currentData() or "count",
            "tamamori_kind_order": list(self.cb_tm_kind.currentData() or ["small", "mid"]),
            "check_update": self.sw_update.isChecked(),
            "bath_accel_after": int(self.sp_bath_accel.value()),
        })
        e = config.get_entry(self.cfg, entry)
        e["chapter"] = dict(chapter)
        config.set_entry_selected(self.cfg, entry, picked)
        name = picked[0].get("title", "") if picked else ""
        if len(picked) > 1:
            name = "%s 等 %d 关" % (name, len(picked))
        return name

    def _gpu_mode(self) -> str:
        """读显卡模式；老配置里只有 gpu 布尔值，按旧行为映射一下"""
        m = str(self.cfg.get("gpu_mode") or "")
        if m in ("auto", "force", "swiftshader"):
            return m
        return "force" if self.cfg.get("gpu", True) else "swiftshader"

    def restart_app(self):
        """保存设置后重启自己（源码版改完代码懒得手动开关时用）"""
        w = getattr(self, "worker", None)
        if w is not None and w.isRunning():
            DarkMsg.warn(self, "还在刷本", "先点「停止」，等它停了再重启。")
            return
        try:
            self._collect_cfg()
            config.save(self.cfg)
        except Exception:
            pass
        if getattr(sys, "frozen", False):
            args = [sys.executable]
        else:
            # 源码版：把「python app.py …」原样抄一遍，别自己拼
            args = list(getattr(sys, "orig_argv", None)
                        or ([sys.executable, sys.argv[0]] + sys.argv[1:]))
        try:
            subprocess.Popen(args, cwd=str(HERE), close_fds=True)
        except Exception as e:
            DarkMsg.warn(self, "重启失败", f"没能启动新进程：{e}")
            return
        self.append_log(">>> 正在重启程序…")
        QTimer.singleShot(300, QApplication.instance().quit)

    def save_account(self, quiet=False):
        """
        只存登录账号：邮箱永远存，密码留空表示「不改动已存的」。
        以前没密码就整个不存，只填邮箱的人等于什么都没保存。
        """
        email = self.ed_email.text().strip()
        pw = self.ed_pw.text()
        try:
            account.save(email, pw)
        except Exception as e:
            DarkMsg.warn(self, "保存失败", f"账号没存进去：\n{e}")
            return
        _m, _p = account.load()
        if _p:
            self.ed_pw.clear()
            self.ed_pw.setPlaceholderText("密码（已保存，留空不改）")
            self.append_log(f">>> 登录账号已保存：{_m}（Windows 加密，只有这台电脑能解开）")
            if not quiet:
                self.statusBar().showMessage("账号已保存", 3000)
                self._toast("已保存", "登录账号已保存")
        else:
            self.append_log(">>> 邮箱记住了，但还没填密码——自动登录必须要密码")
            if not quiet:
                DarkMsg.info(self, "还差密码",
                             "邮箱已经保存好了。\n\n"
                             "要自动登录，还需要在密码框里填一次密码，再点一次「保存」。")

    def save_settings(self):
        self._collect_cfg()
        config.save(self.cfg)
        # 顺手把账号也存一下（用户改了邮箱没单独点保存时兜底）
        if self.ed_email.text().strip() or self.ed_pw.text():
            self.save_account(quiet=True)
        self._refresh_run_cfg()
        self.statusBar().showMessage("设置已保存", 3000)
        self._toast("已保存", "设置已保存")

    def _check_profile_mismatch(self):
        """启动时看一眼当前浏览器的用户目录有没有游戏登录记录；
        没有但别的目录有，多半是换过浏览器或手动改过文件夹。"""
        if getattr(self, "_profile_mismatch_warned", False):
            return
        try:
            browser = str(self.cb_browser.currentData() or self.cfg.get("browser") or "edge")
            cur = Path(gamebot.profile_for(browser)).resolve()
        except Exception:
            return
        if gamebot.profile_has_game_login(cur) is not False:
            return
        others = [
            ("Chrome", Path(gamebot.PROFILE)),
            ("Edge", Path(gamebot.PROFILE_EDGE)),
            ("自定义", Path(gamebot.PROFILE_OTHER)),
        ]
        found = []
        for label, p in others:
            try:
                if p.resolve() == cur:
                    continue
            except Exception:
                continue
            if gamebot.profile_has_game_login(p) is True:
                found.append("%s（%s）" % (label, p.name))
        if not found:
            return
        self._profile_mismatch_warned = True
        msg = ("当前设置的浏览器用户目录里没找到游戏登录记录，\n"
               "但「" + "、".join(found) + "」目录里有登录记录。\n\n"
               "如果之前手动改过文件夹，或者从老版本换过来，\n"
               "去【设置】→「浏览器」选对浏览器，或把原来的目录改名换回来。\n"
               "操作前先把浏览器和工具箱都关掉。")
        self.append_log("!!! " + msg.replace("\n", " "))
        DarkMsg.info(self, "浏览器目录可能对不上", msg)
