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

from ui_common import (WINDOW_PRESETS, THEME_NAMES, _button, load_doc,
                       cdp_alive, game_day)
from ui_dialogs import DarkMsg, UpdateMsg, UpdateProgress, HelpOverlay, LoginProbe, InnerScrollArea
from ui_farm import FarmMixin
from ui_settings import SettingsMixin
from ui_update import UpdateMixin
from ui_launch import LaunchMixin
from ui_log import LogMixin

# 副本入口（显示名 / 内部键）都在 gamebot.ENTRIES 里，界面只读那张表
ENTRIES = gamebot.ENTRIES
CHAPTERED = gamebot.CHAPTERED


# 浏览器自身的标题栏+地址栏大约占这么高（实测 92px）
CHROME_UI_H = 92


# 三套界面风格沿用原来的配置值：深色 / 半透明（按深色处理）/ 浅色
# 主题色与旧版一致，深色下是 #4cc2ff，浅色下是 #0067c0
_FLUENT_ACCENTS = {"dark": "#4cc2ff", "glass": "#60cdff", "light": "#0067c0"}


def apply_fluent_theme(key: str = "dark"):
    """qfluentwidgets 全局主题 + 自定义主题色（必须在 QApplication 建好后调用）。"""
    key = key if key in _FLUENT_ACCENTS else "dark"
    try:
        setTheme(Theme.LIGHT if key == "light" else Theme.DARK)
        setThemeColor(_FLUENT_ACCENTS[key])
    except Exception:
        pass

def cdp_port_open(port=CDP_PORT) -> bool:
    """
    轻量检查：只看端口通不通（本地 TCP，几微秒）。
    用来做 2 秒一次的轮询，避免每次都发 HTTP 请求卡住 UI。
    """
    s = socket.socket()
    s.settimeout(0.05)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


UI_THEME = "dark"

_dark = {
    "surface": "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #242933, stop:0.5 #1a1e26, stop:1 #151920)",
    "win_border": "#303746",
    "text": "#eef2f7", "title": "#ffffff", "muted": "#9aa5b5", "subtle": "#7f8998",
    "side_bg": "#12151c", "side_border": "#232a35",
    "nav_hover": "rgba(255,255,255,13)", "nav_check": "rgba(255,255,255,19)",
    "win_hover": "rgba(255,255,255,18)",
    "card_bg": "rgba(255,255,255,10)", "card_border": "rgba(255,255,255,18)",
    "card_hover": "rgba(255,255,255,18)", "card_title": "#f3f6fb",
    "badge_bg": "rgba(62,160,112,46)", "badge_border": "rgba(90,200,145,55)",
    "badge_text": "#9be7c4",
    "btn_bg": "rgba(255,255,255,12)", "btn_border": "rgba(255,255,255,22)",
    "btn_hover": "rgba(255,255,255,20)", "btn_text": "#e9eef5",
    "btn_pressed": "rgba(255,255,255,30)", "btn_pressed_border": "rgba(255,255,255,48)",
    "primary_pressed": "#3aa9e6", "win_pressed": "rgba(255,255,255,28)",
    "nav_pressed": "rgba(255,255,255,18)",
    "accent": "#60cdff", "primary_bg": "#4cc2ff",
    "primary_hover": "#6bcfff", "primary_text": "#06121b",
    "primary_disabled_bg": "#2c323c", "primary_disabled_text": "#687384",
    "danger_bg": "rgba(220,80,80,35)", "danger_border": "rgba(255,120,120,60)",
    "danger_text": "#ffb3b3",
    "input_bg": "#10141c", "input_border": "rgba(255,255,255,26)",
    "input_hover": "rgba(255,255,255,48)", "input_text": "#edf1f7",
    "list_bg": "#12161e", "list_border": "rgba(255,255,255,18)",
    "list_hover": "rgba(255,255,255,12)", "list_sel": "rgba(96,205,255,30)",
    "list_sel_text": "#ffffff",
    "chip_bg": "rgba(255,255,255,12)", "chip_border": "rgba(255,255,255,20)",
    "chip_text": "#e7ecf4", "chip_hover_border": "rgba(255,255,255,42)",
    "chip_drop_bg": "rgba(96,205,255,22)", "chip_drop_border": "#60cdff",
    "chip_spin_bg": "#0e1219", "chip_spin_border": "rgba(255,255,255,28)",
    "chip_no": "#7fd0ff", "chip_name": "#e7ecf4", "chip_x": "#8a94a4",
    "progress_bg": "#10141c", "progress_chunk": "#60cdff",
    "scroll_handle": "rgba(255,255,255,40)", "scroll_handle_hover": "rgba(255,255,255,70)",
    "popup_bg": "#1b2029", "dialog_bg": "#1b2029",
    "menu_bg": "#1b2029", "menu_border": "#343c48",
    "menu_selected_bg": "#2a3f5e", "menu_text": "#e9eef5",
    "tab_bg": "#1e252f", "tab_selected_bg": "#2a3240",
    "suppress_bg": "rgba(255,255,255,12)", "suppress_border": "rgba(255,255,255,22)",
    "loop_bg": "rgba(96,205,255,20)", "loop_border": "rgba(96,205,255,55)",
    "loop_text": "#9fe1ff", "loop_hover_border": "#60cdff",
    "indicator_bg": "#0f131a", "indicator_border": "#6b7688",
    "indicator_hover": "#60cdff", "indicator_checked": "#0067c0",
}

_glass = dict(_dark)
_glass.update({
    "surface": "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(38,43,54,238), stop:0.5 rgba(28,32,41,234), stop:1 rgba(22,26,34,238))",
    "win_border": "rgba(255,255,255,26)",
    "side_bg": "rgba(12,15,21,110)", "side_border": "rgba(255,255,255,14)",
    "input_bg": "rgba(10,13,18,150)", "input_border": "rgba(255,255,255,24)",
    "list_bg": "rgba(9,12,17,120)", "chip_spin_bg": "rgba(8,11,16,170)",
    "progress_bg": "rgba(10,13,18,150)",
    "popup_bg": "#1b2029", "dialog_bg": "#1b2029", "menu_bg": "#1b2029",
})

_light = {
    "surface": "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(250,252,255,252), stop:0.5 rgba(241,245,250,250), stop:1 rgba(232,238,246,250))",
    "win_border": "#c6cfdb",
    "text": "#1f2937", "title": "#111827", "muted": "#5b6675", "subtle": "#6b7280",
    "side_bg": "rgba(232,237,244,235)", "side_border": "#cfd8e4",
    "nav_hover": "rgba(0,0,0,10)", "nav_check": "rgba(0,0,0,16)",
    "win_hover": "rgba(0,0,0,14)",
    "card_bg": "rgba(255,255,255,200)", "card_border": "#d5dde8",
    "card_hover": "rgba(255,255,255,240)", "card_title": "#18202c",
    "badge_bg": "#e3f3e9", "badge_border": "#b9dfc7", "badge_text": "#1c7c4a",
    "btn_bg": "#ffffff", "btn_border": "#cfd7e3",
    "btn_hover": "#f2f5fa", "btn_text": "#1f2937",
    "btn_pressed": "#e2e8f0", "btn_pressed_border": "#b9c4d4",
    "primary_pressed": "#005398", "win_pressed": "rgba(0,0,0,20)",
    "nav_pressed": "rgba(0,0,0,18)",
    "accent": "#0067c0", "primary_bg": "#0067c0",
    "primary_hover": "#005aa8", "primary_text": "#ffffff",
    "primary_disabled_bg": "#c8d1dd", "primary_disabled_text": "#7b8798",
    "danger_bg": "#fde7e9", "danger_border": "#f3b4b7", "danger_text": "#b42318",
    "input_bg": "#ffffff", "input_border": "#cbd4e1",
    "input_hover": "#9fb3cc", "input_text": "#1f2937",
    "list_bg": "#ffffff", "list_border": "#cbd4e1",
    "list_hover": "#eef4fb", "list_sel": "#d7e9fb", "list_sel_text": "#10233a",
    "chip_bg": "#ffffff", "chip_border": "#cfd8e5",
    "chip_text": "#334155", "chip_hover_border": "#9fb3cc",
    "chip_drop_bg": "#e3f1ff", "chip_drop_border": "#0067c0",
    "chip_spin_bg": "#ffffff", "chip_spin_border": "#cbd4e1",
    "chip_no": "#0067c0", "chip_name": "#1f2937", "chip_x": "#7b8798",
    "progress_bg": "#dbe3ee", "progress_chunk": "#0067c0",
    "scroll_handle": "#9aa8bb", "scroll_handle_hover": "#7d8ea6",
    "popup_bg": "#ffffff", "dialog_bg": "#f5f7fb",
    "menu_bg": "#ffffff", "menu_border": "#cfd8e4",
    "menu_selected_bg": "#d7e9fb", "menu_text": "#1f2937",
    "tab_bg": "#eef2f8", "tab_selected_bg": "#ffffff",
    "suppress_bg": "#ffffff", "suppress_border": "#cfd8e4",
    "loop_bg": "#e3f1ff", "loop_border": "#9fc2e6",
    "loop_text": "#005a9e", "loop_hover_border": "#0067c0",
    "indicator_bg": "#ffffff", "indicator_border": "#8a99ad",
    "indicator_hover": "#0067c0", "indicator_checked": "#0067c0",
}
THEMES = {"dark": _dark, "glass": _glass, "light": _light}

QSS_TEMPLATE = """
/* 只保留自绘/专属控件的配色和尺寸。
   按钮、下拉框、输入框、开关、进度条、弹窗已经交给 qfluentwidgets 自己绘制，
   原来那批 QPushButton#Primary / QComboBox / QSpinBox / QProgressBar / QDialog 规则全部删掉，
   免得全局样式表和 Fluent 组件抢同一块背景。 */
* { font-family: "Microsoft YaHei UI", "Segoe UI"; }
QWidget { color: $text; font-size: 14px; }
QWidget#TabPage { background: transparent; }

QLabel#CardTitle { color: $card_title; font-size: 14px; font-weight: 600; }
QLabel#CardSub { color: $muted; font-size: 12.5px; }
QFrame#Banner { border-radius: 12px; }

QLabel#State { color: $muted; font-size: 13px; padding: 2px; }
QLabel#Hint { color: $muted; font-size: 12.5px; }
QLabel#PageTitle { color: $title; font-size: 20px; font-weight: 600; }
QLabel#PageSub { color: $muted; font-size: 12.5px; }
QLabel#ChipNo { color: $chip_no; font-weight: 600; }
QLabel#ChipName { color: $chip_name; }

/* 计划方块和次数框：序号、拖动、对调都在这套自绘控件里 */
QFrame#Chip { background: $chip_bg; border: 1px solid $chip_border; border-radius: 8px; }
QFrame#Chip:hover { border-color: $chip_hover_border; }
QFrame#ChipDrop { background: $chip_drop_bg; border: 1px dashed $chip_drop_border; border-radius: 8px; }
QSpinBox#ChipSpin {
  background: $chip_spin_bg; border: 1px solid $chip_spin_border; border-radius: 5px;
  color: $chip_text; padding: 0px 2px; min-height: 16px;
}
QSpinBox#ChipSpin::up-button, QSpinBox#ChipSpin::down-button {
  width: 13px; border: none; background: transparent;
}
QPushButton#ChipX { background: transparent; border: none; color: $chip_x; font-size: 14px; padding: 0px; }
QPushButton#ChipX:hover { color: #ff8a8a; }

/* 关卡勾选列表保留整行点击逻辑，外观跟深色卡片统一 */
QListWidget {
  background: $list_bg; border: 1px solid $list_border; border-radius: 7px;
  color: $text; padding: 4px; outline: none;
}
QListWidget::item { padding: 4px 6px; border-radius: 5px; }
QListWidget::item:hover { background: $list_hover; }
QListWidget::item:selected { background: $list_sel; color: $list_sel_text; }
QListWidget::indicator {
  width: 15px; height: 15px; border: 1px solid $indicator_border;
  border-radius: 3px; background: $indicator_bg;
}
QListWidget::indicator:hover { border-color: $indicator_hover; }
QListWidget::indicator:checked {
  background: $indicator_checked; border-color: $indicator_checked;
  image: url("@ASSETS@/icons/check-on.svg");
}

/* 刷本页两层滚动区保持透明，滚轮各滚各的 */
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget { background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }

/* 内置帮助面板 HelpOverlay 是自绘遮罩，里面仍是 Qt 原生页签/浏览器/复选框 */
QFrame#HelpPanel { background: $dialog_bg; border: 1px solid $win_border; border-radius: 14px; }
QFrame#SuppressBox { background: $suppress_bg; border: 1px solid $suppress_border; border-radius: 8px; }
QCheckBox#SuppressCk { color: $text; font-size: 15px; spacing: 10px; padding: 2px; }
QCheckBox#SuppressCk::indicator {
  width: 20px; height: 20px; border: 2px solid $indicator_border;
  border-radius: 5px; background: $indicator_bg;
}
QCheckBox#SuppressCk::indicator:hover { border-color: $accent; }
QCheckBox#SuppressCk::indicator:checked {
  background: $indicator_checked; border-color: $indicator_checked;
  image: url("@ASSETS@/icons/check-on.svg");
}
QTextBrowser {
  background: $list_bg; border: 1px solid $list_border; border-radius: 8px;
  color: $text; padding: 14px; font-size: 17px;
}
QTabWidget::pane { border: 1px solid $list_border; border-radius: 8px; top: -1px; }
QTabBar::tab {
  background: $tab_bg; color: $muted; padding: 7px 16px; margin-right: 4px;
  border-top-left-radius: 8px; border-top-right-radius: 8px;
}
QTabBar::tab:selected { background: $tab_selected_bg; color: $title; }
QTabBar::tab:hover { color: $title; }

/* 右键菜单与滚动条（自绘列表/文本框用） */
QMenu { background: $menu_bg; border: 1px solid $menu_border; border-radius: 8px; padding: 4px; color: $menu_text; }
QMenu::item { padding: 5px 24px 5px 18px; border-radius: 5px; background: transparent; }
QMenu::item:selected { background: $menu_selected_bg; color: $menu_text; }
QMenu::item:disabled { color: $subtle; }
QMenu::separator { height: 1px; background: $menu_border; margin: 4px 10px; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 12px 2px; border-radius: 4px; }
QScrollBar::handle:vertical { background: $scroll_handle; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: $scroll_handle_hover; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px 12px; border-radius: 4px; }
QScrollBar::handle:horizontal { background: $scroll_handle; border-radius: 4px; min-width: 24px; }
QScrollBar::handle:horizontal:hover { background: $scroll_handle_hover; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""

def build_qss(key="dark"):
    import string
    t = THEMES.get(key or "dark", THEMES["dark"])
    s = string.Template(QSS_TEMPLATE).substitute(t)
    return s.replace("@ASSETS@", str(ASSETS).replace("\\", "/"))


QSS = build_qss("dark")


def app_icon() -> QIcon:
    """
    程序图标：把 app.ico（或 app.png）放进 assets/ 就会自动生效。
    优先级：app.ico > app.png > app.jpg > 内置 svg
    """
    for name in ("app.ico", "app.png", "app.jpg"):
        p = ASSETS / name
        if p.exists():
            ic = QIcon(str(p))
            if not ic.isNull():
                return ic
    p = ASSETS / "icons" / "gamepad-2.svg"
    if p.exists():
        return QIcon(svg_pixmap("gamepad-2", 64))
    return QIcon()


class MainWindow(FarmMixin, SettingsMixin, UpdateMixin, LaunchMixin, LogMixin, FluentWindow):
    # 更新检查在后台线程跑，结果用信号送回主线程
    update_found = Signal(dict)
    update_done = Signal(bool, str)
    update_progress = Signal(int, int, str)

    def __init__(self):
        super().__init__()
        self.cfg = config.load()
        self.worker = None
        self._run_active = False
        self._stop_requested = False
        self._pending_log_lines = []
        self._log_flush_scheduled = False
        self._launch_state = "idle"
        # FluentWindow 不是 QMainWindow，没有 statusBar()；老代码里有几处状态栏提示，
        # 挂一个隐藏的 QStatusBar 兼容，界面上重要提示另外走 _toast (InfoBar)。
        self._status_bar = QStatusBar(self)
        self._status_bar.hide()

        # 按屏幕可用高度收一点：1366×768 的笔记本上 720 会顶到任务栏
        _scr = QApplication.primaryScreen()
        _avail = _scr.availableGeometry().height() if _scr else 720
        self._theme = str(self.cfg.get("ui_theme") or "dark")
        if self._theme not in THEMES:
            self._theme = "dark"
        apply_fluent_theme(self._theme)

        self.setWindowTitle(f"{APP_NAME}  v{VERSION}")
        self.setWindowIcon(app_icon())
        self.resize(1050, max(600, min(720, _avail - 96)))
        try:
            self.setMicaEffectEnabled(False)
        except Exception:
            pass

        # 导航栏：FluentWindow 自带的 NavigationInterface，展开宽度收窄到接近原来的侧栏
        nav = self.navigationInterface
        try:
            nav.setExpandWidth(196)
            nav.setMinimumExpandWidth(760)
            nav.setCollapsible(True)
        except Exception:
            pass

        # 页面仍然沿用原来的四个构建函数和全部属性名，只把外壳换成 FluentWindow
        self.page_launch = self._page_launch()
        self.page_launch.setObjectName("launchPage")
        self.page_farm = self._page_farm()
        self.page_farm.setObjectName("farmPage")
        self.page_settings = self._page_settings()
        self.page_settings.setObjectName("settingsPage")
        self.page_log = self._page_log()
        self.page_log.setObjectName("logPage")
        self._pages = [self.page_launch, self.page_farm,
                       self.page_settings, self.page_log]
        self.stack = self.stackedWidget
        self.addSubInterface(self.page_launch, FluentIcon.HOME, "主页")
        self.addSubInterface(self.page_farm, FluentIcon.GAME, "任务")
        self.addSubInterface(self.page_settings, FluentIcon.SETTING, "设置")
        self.addSubInterface(self.page_log, FluentIcon.DOCUMENT, "日志")
        try:
            self.navigationInterface.setCurrentItem("launchPage")
            self.stack.setCurrentWidget(self.page_launch)
            # Fluent 导航默认是 48px 图标条，这里按原界面习惯默认展开成带文字的侧栏
            self.navigationInterface.expand(useAni=False)
        except Exception:
            pass

        try:
            self.statusBar().showMessage("就绪")
            self.statusBar().hide()
        except Exception:
            pass
        self._apply_theme(self._theme, save=False)
        self._ready = False          # 初始化期间不触发"回主界面"
        self._filling = False        # 填关卡勾选列表时不要把信号当成用户操作
        self._on_type_changed()
        self._ready = True

        # 连接状态自动检测（3 秒一次，只做轻量端口检查）
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_conn)
        self.timer.start(3000)
        self._refresh_conn()
        self._refresh_run_cfg()

        # 第一次使用：窗口显示后尽快弹出帮助
        QTimer.singleShot(600, self._maybe_show_help)

        # 说明文档自动留档：启动时 + 每 3 分钟检查一次内容变化
        # 这样你手动改的说明不会因为被覆盖而丢失
        try:
            import docwatch
            added = docwatch.snapshot()
            if added:
                self.append_log(f">>> 已备份说明文档 {len(added)} 个版本到 data/doc_history/")
            self.doctimer = QTimer(self)
            self.doctimer.timeout.connect(self._snapshot_docs)
            self.doctimer.start(3 * 60 * 1000)
        except Exception as e:
            self.append_log(f"!!! 文档备份不可用：{e}")

        # 更新检查：后台线程跑、结果用信号回主线程；顺手清掉上次更新留下的残渣
        self.update_found.connect(self._on_update_found)
        self.update_done.connect(self._on_update_done)
        self.update_progress.connect(self._on_update_progress)
        updater.cleanup_leftovers()
        QTimer.singleShot(0, self._confirm_update)
        QTimer.singleShot(8000, self._check_update)

        # 每天提醒一次：曜日任務还没读（不再自动静默读取）
        QTimer.singleShot(2000, self._maybe_remind_weekday)
        self.daytimer = QTimer(self)
        self.daytimer.timeout.connect(self._maybe_remind_weekday)
        self.daytimer.start(30 * 60 * 1000)   # 每 30 分钟检查一次是否跨天
        QTimer.singleShot(3000, self._check_profile_mismatch)

    def statusBar(self):
        """兼容旧代码里的 self.statusBar().showMessage(...)；FluentWindow 本身没有状态栏。"""
        return self._status_bar

    # ---------------- 主题与页面切换 ----------------
    def _apply_theme(self, key, save=True):
        global QSS, UI_THEME
        key = key if key in THEMES else "dark"
        UI_THEME = key
        self._theme = key
        # 先让 Fluent 切主题和主题色，再套一层只针对自绘控件的老配色
        apply_fluent_theme(key)
        QSS = build_qss(key)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(QSS)
        if hasattr(self, "cb_theme"):
            idx = self.cb_theme.findData(key)
            if idx >= 0 and self.cb_theme.currentIndex() != idx:
                self.cb_theme.blockSignals(True)
                self.cb_theme.setCurrentIndex(idx)
                self.cb_theme.blockSignals(False)
        if save:
            self.cfg["ui_theme"] = key
            config.save(self.cfg)

    def _on_theme_changed(self, idx):
        key = self.cb_theme.itemData(idx) or "dark"
        self._apply_theme(key)

    def _goto(self, idx):
        """兼容旧调用：切到第 idx 个页面，并同步导航栏高亮。"""
        try:
            page = self._pages[idx]
            self.switchTo(page)
            self.navigationInterface.setCurrentItem(page.objectName())
        except Exception:
            pass

    def _toast(self, title, content="", kind="success"):
        """右下角/右上角浮出一条 InfoBar 提示，不挡操作。"""
        try:
            fn = {"success": InfoBar.success, "warning": InfoBar.warning,
                  "error": InfoBar.error, "info": InfoBar.info}.get(kind, InfoBar.success)
            fn(title=title, content=content, orient=Qt.Horizontal, isClosable=False,
               duration=2200, position=InfoBarPosition.TOP_RIGHT, parent=self)
        except Exception:
            pass

    # ---------------- 页面1：启动游戏 ----------------

    def _page_launch(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(14)

        v.addWidget(Banner("にじたま 工具箱", ""))

        c1 = Card("gamepad-2", "启动游戏")
        self.btn_launch = _button("启动", primary=True)
        self.btn_launch.clicked.connect(self.open_game)
        c1.add_right(self.btn_launch)
        v.addWidget(c1)

        # 连接状态原来在侧栏底部，侧栏换成 Fluent 导航后挪到主页单独一张卡片
        cconn = Card("circle-dot", "连接状态", "调试端口 9222 是否在监听，每一两秒自动刷新")
        self.lbl_conn = QLabel("")
        cconn.add_right(self.lbl_conn)
        v.addWidget(cconn)

        # 窗口大小直接在这里选，不再跳转设置
        c2 = Card("monitor", "窗口大小")
        self.cb_win_launch = QComboBox()
        for key, name, *_r in WINDOW_PRESETS:
            self.cb_win_launch.addItem(name, key)
        self.cb_win_launch.setMinimumWidth(220)
        self.cb_win_launch.setCurrentIndex(
            0 if self.cfg.get("window_mode", "small") == "small" else 1)
        self.cb_win_launch.currentIndexChanged.connect(self._sync_window_preset)
        c2.add_right(self.cb_win_launch)
        v.addWidget(c2)

        # 当前运行设置（只读展示）
        c3 = Card("power", "当前运行设置")
        self.lbl_run_cfg = QLabel("")
        self.lbl_run_cfg.setObjectName("CardSub")
        c3.add_right(self.lbl_run_cfg)
        v.addWidget(c3)

        c5 = Card("scroll-text", "帮助", "点击这里查看使用说明和功能说明", clickable=True)
        c5.clicked.connect(self.show_docs)
        chev = QLabel()
        chev.setPixmap(svg_pixmap("chevron-down", 18))
        chev.setFixedSize(20, 20)
        c5.add_right(chev)
        v.addWidget(c5)

        c6 = Card("external-link", "项目主页", "GitHub 上的源码、更新日志和下载", clickable=True)
        c6.clicked.connect(self.open_project_page)
        chev2 = QLabel()
        chev2.setPixmap(svg_pixmap("external-link", 16))
        chev2.setFixedSize(20, 20)
        c6.add_right(chev2)
        v.addWidget(c6)

        v.addStretch(1)
        return w

    def show_docs(self):
        self._open_help(first_run=False)

    def open_project_page(self):
        QDesktopServices.openUrl(QUrl("https://github.com/pangXiongYuan/nijitama-toolbox"))

    def _refresh_browser_item(self):
        """「自定义」那一项直接显示选中的 exe 名，不另开输入框"""
        idx = self.cb_browser.findData("custom")
        if idx < 0:
            return
        name = os.path.basename(self._browser_path) if self._browser_path else ""
        self.cb_browser.setItemText(
            idx, ("自定义：%s" % name) if name else "自定义…")

    def _on_browser_changed(self, _i=None):
        """选中「自定义」当场弹文件选择框；取消就退回原来那个选项"""
        data = str(self.cb_browser.currentData() or "")
        if data != "custom":
            self._prev_browser = data
            return
        p, _f = QFileDialog.getOpenFileName(
            self, "选一个 Chromium 内核的浏览器",
            self._browser_path or "", "程序 (*.exe)")
        if not p:
            self.cb_browser.blockSignals(True)
            self.cb_browser.setCurrentIndex(
                max(0, self.cb_browser.findData(self._prev_browser)))
            self.cb_browser.blockSignals(False)
            return
        self._browser_path = p
        self._refresh_browser_item()

    def _open_help(self, first_run=False):
        """打开内置帮助面板（覆盖在主窗口上，不另开窗口）"""
        if getattr(self, "_help", None) is not None:
            try:
                self._help.deleteLater()
            except Exception:
                pass
        self._help = HelpOverlay(self, first_run=first_run)
        self._help.closed.connect(
            lambda sup: self._on_help_closed(sup, first_run))
        self._help.show_overlay()
        self.append_log(">>> 帮助面板已打开（看完点「开始使用」或按 Esc 关闭）")
        # 如果没显示出来（窗口还没就绪），300ms 后再试一次
        QTimer.singleShot(300, self._ensure_help_visible)

    def _ensure_help_visible(self):
        ov = getattr(self, "_help", None)
        if ov is None:
            return
        if not ov.isVisible() and not getattr(self, "_help_closed_once", False):
            self.append_log(">>> 帮助面板未显示，重试")
            ov.show_overlay()

    def _on_help_closed(self, suppress, first_run):
        self._help_closed_once = True
        self.append_log(f">>> 帮助面板已关闭（不再提示={suppress}）")
        if first_run:
            if suppress:
                self.cfg["show_help_on_start"] = False
                config.save(self.cfg)
                self.append_log(">>> 已关闭启动时自动显示帮助（随时可在【帮助】里打开）")
            else:
                self.append_log(">>> 下次启动仍会显示帮助（可在面板里勾选不再提示）")
        try:
            self._help.deleteLater()
            self._help = None
        except Exception:
            pass

    def _snapshot_docs(self):
        """定时检查说明文档是否被改过，改过就留一份历史"""
        try:
            import docwatch
            for item in docwatch.snapshot():
                self.append_log(
                    f">>> 说明文档有变化，已存档：{item['name']}"
                    f"（{item['size']} 字，{item['hash']}）")
        except Exception:
            pass

    def _maybe_show_help(self):
        """第一次使用自动弹出帮助；勾选「不再提示」后不再弹"""
        if not self.cfg.get("show_help_on_start", True):
            self.append_log(">>> 启动帮助已设为不再弹出（可在【帮助】里手动打开）")
            return
        if not self.isVisible() or self.isMinimized():
            self.append_log(">>> 窗口还没就绪，1 秒后再弹帮助")
            QTimer.singleShot(1000, self._maybe_show_help)
            return
        self._help_closed_once = False
        self._open_help(first_run=True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        ov = getattr(self, "_help", None)
        if ov is not None and ov.isVisible():
            ov.setGeometry(0, 0, self.width(), self.height())

    # ---------------- 页面2：刷本 ----------------


    # ---------------- 页面3：设置 ----------------

    # ---------------- 页面4：日志 ----------------
    def _page_log(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)

        head = QLabel("日志")
        head.setObjectName("PageTitle")
        v.addWidget(head)

        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumBlockCount(5000)
        f = QFont("Consolas"); f.setPointSize(9)
        self.txt_log.setFont(f)
        v.addWidget(self.txt_log, 1)

        row = QHBoxLayout()
        b1 = _button("清空")
        b1.clicked.connect(self._clear_logs)
        b2 = _button("复制全部")
        b2.clicked.connect(self._copy_log)
        b3 = _button("错误日志")
        b3.setToolTip("打开 data/error.log（程序出错时自动记录）")
        b3.clicked.connect(self._open_error_log)
        b4 = _button("会话日志")
        b4.setToolTip("打开 data/session.log（完整操作记录，卡死时用它排查）")
        b4.clicked.connect(self._open_session_log)
        row.addWidget(b1); row.addWidget(b2); row.addWidget(b3); row.addWidget(b4)
        row.addStretch(1)
        v.addLayout(row)
        return w

    def _open_error_log(self):
        p = paths.DATA_DIR / "error.log"
        if not p.exists():
            DarkMsg.info(self, "没有错误记录", "程序还没有记录到异常。")
            return
        try:
            os.startfile(str(p))
        except Exception as e:
            DarkMsg.warn(self, "打不开", f"{e}\n\n文件位置：\n{p}")

    def _open_session_log(self):
        p = paths.DATA_DIR / "session.log"
        if not p.exists():
            DarkMsg.info(self, "还没有日志", "刷本一次后就会有记录。")
            return
        try:
            os.startfile(str(p))
        except Exception as e:
            DarkMsg.warn(self, "打不开", f"{e}\n\n文件位置：\n{p}")

    # ---------------- 行为 ----------------


    # ---------------- 刷本计划 ----------------


    # ---- 读取 ----


    # ---------------- 检查更新 ----------------



    # ---------- 刷本进度（中途停掉也能接着刷） ----------


def _win32_foreground(win):
    """
    用 Win32 强制抢前台。
    Qt 的 raise_/activateWindow 在 Windows 上经常被系统忽略（焦点还给别的程序），
    这里直接调 SetForegroundWindow 更可靠。
    """
    try:
        import ctypes
        hwnd = int(win.winId())
        u = ctypes.windll.user32
        u.AllowSetForegroundWindow(-1)      # ASFW_ANY
        u.ShowWindow(hwnd, 9)               # SW_RESTORE
        u.BringWindowToTop(hwnd)
        u.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _win32_topmost(win, on: bool):
    """
    调整窗口置顶状态。
    不用 Qt 的 setWindowFlag —— 那会销毁并重建原生窗口，界面会闪一下；
    SetWindowPos 是原地调整，不会闪。
    """
    try:
        import ctypes
        hwnd = int(win.winId())
        SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
        hwnd_insert = -1 if on else -2       # HWND_TOPMOST / HWND_NOTOPMOST
        ctypes.windll.user32.SetWindowPos(
            hwnd, hwnd_insert, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    except Exception:
        pass


def bring_to_front(win, force_top=True):
    """把窗口拉到最前面（不重建窗口，避免闪烁）"""
    try:
        if win.isMinimized():
            win.setWindowState(win.windowState() & ~Qt.WindowMinimized)
        if not win.isVisible():
            win.show()
        if force_top:
            _win32_topmost(win, True)
        win.raise_()
        win.activateWindow()
    except Exception:
        pass
    _win32_foreground(win)


def _unpin(win):
    _win32_topmost(win, False)


def install_error_handler(get_window):
    """
    全局异常捕获。
    程序用 pythonw 启动时没有控制台，异常会被静默吞掉，
    表现为「点了没反应」。这里统一写入 data/error.log 并在界面提示。
    """
    import threading
    import traceback

    def write_log(kind, text):
        try:
            paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
            p = paths.DATA_DIR / "error.log"
            with open(p, "a", encoding="utf-8") as f:
                f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} [{kind}] =====\n{text}")
        except Exception:
            pass

    def show(text, exc):
        win = get_window()
        if win is None:
            return
        try:
            win.append_log(f"!!! 程序异常：{exc}")
            win.append_log(f"    详情已写入 data/error.log")
        except Exception:
            pass
        try:
            DarkMsg.warn(win, "出错了",
                         f"{type(exc).__name__}: {exc}\n\n"
                         f"详细信息已写入 data/error.log\n"
                         f"可以把文件发给开发者排查。")
        except Exception:
            pass

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        write_log("main", text)
        show(text, exc)
        try:
            sys.__excepthook__(exc_type, exc, tb)
        except Exception:
            pass

    def thread_hook(args):
        text = "".join(traceback.format_exception(
            args.exc_type, args.exc_value, args.exc_traceback))
        write_log(f"thread:{getattr(args.thread, 'name', '?')}", text)
        show(text, args.exc_value)

    sys.excepthook = hook
    try:
        threading.excepthook = thread_hook
    except Exception:
        pass


def main():
    # 让 Windows 把本程序当成独立应用，而不是 pythonw.exe 的子进程
    # 否则任务栏会显示 Python 的图标、分组也不对
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "nijitama.toolbox.app")
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("にじたま 工具箱")
    # 全局也挂一份：右键菜单这类弹窗的 parent 可能是空，只靠窗口样式管不到
    app.setStyleSheet(QSS)
    sessionlog.write(f"=== 启动 {APP_NAME} v{VERSION} ===",
                     paths.DATA_DIR / "session.log")
    ic = app_icon()
    if not ic.isNull():
        app.setWindowIcon(ic)      # 让所有窗口/对话框都用这个图标
    win = MainWindow()
    # 装全局异常捕获：pythonw 没有控制台，异常必须写文件+弹提示
    install_error_handler(lambda: win)
    if not ic.isNull():
        win.setWindowIcon(ic)      # 标题栏 + 任务栏
    bring_to_front(win)
    # 临时置顶 2.5 秒再取消：足够让用户看到窗口弹出来
    QTimer.singleShot(2500, lambda: _unpin(win))
    QTimer.singleShot(150, lambda: bring_to_front(win, force_top=False))
    QTimer.singleShot(600, lambda: bring_to_front(win, force_top=False))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
