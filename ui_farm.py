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
from ui_common import CHAPTERED, ENTRIES, _button, cdp_alive, game_day
from ui_dialogs import DarkMsg, InnerScrollArea


"""刷本页：布局、关卡读取、选择计划与拖拽排序。"""

class FarmMixin(object):
    def _page_farm(self) -> QWidget:
        # 整页套一层滚动区：内容比窗口高时能滚，矮屏（768 高）不会被任务栏切掉
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        self.farm_scroll = QScrollArea()
        self.farm_scroll.setWidgetResizable(True)
        self.farm_scroll.setFrameShape(QFrame.NoFrame)
        self.farm_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(14)

        head_row = QHBoxLayout()
        head = QLabel("任务")
        head.setObjectName("PageTitle")
        head_row.addWidget(head)
        head_row.addStretch(1)
        v.addLayout(head_row)

        # 运行模式（可展开/收起，完成后并入其中）
        self.acc_mode = Accordion("swords", "运行设置")
        # 六个常用项排成两行三列。原来一行一个竖着摆，整页撑得比屏幕还高，
        # 矮屏（768 高）底下会被任务栏压掉一截。
        self.cb_mode = QComboBox()
        # 一条龙先不开放：worker 里那套启动浏览器的逻辑还在，只是界面上不给选；
        # 老配置里存着 oneclick 的，打开后也会归成「普通」，保存时写回 attach。
        self.cb_mode.addItem("普通", "attach")
        self.cb_mode.setMinimumWidth(150)
        self.cb_mode.setCurrentIndex(0)

        self.cb_after = QComboBox()
        self.cb_after.addItem("留在游戏里", "keep")
        self.cb_after.addItem("关闭游戏窗口", "close")
        self.cb_after.setMinimumWidth(150)
        self.cb_after.setCurrentIndex(0 if self.cfg.get("after") == "keep" else 1)

        self.sp_interval = QDoubleSpinBox()
        self.sp_interval.setRange(0, 120)
        self.sp_interval.setSingleStep(0.5)
        self.sp_interval.setDecimals(1)
        self.sp_interval.setFixedWidth(132)
        self.sp_interval.setValue(float(self.cfg.get("interval", 2.0)))

        self.cb_order = QComboBox()
        self.cb_order.addItem("按勾选先后", "picked")
        self.cb_order.addItem("按列表顺序", "list")
        self.cb_order.setMinimumWidth(150)
        self.cb_order.setCurrentIndex(
            max(0, self.cb_order.findData(self.cfg.get("stage_order", "picked"))))
        self.cb_order.setToolTip(
            "按勾选先后：计划区里拖动能调顺序\n"
            "按列表顺序：顺序固定跟游戏里的关卡排列，拖动变灰")
        self.cb_order.currentIndexChanged.connect(self._on_order_changed)

        self.sp_bath_accel = QSpinBox()
        self.sp_bath_accel.setRange(0, 600)
        self.sp_bath_accel.setValue(int(self.cfg.get("bath_accel_after", 5) or 0))
        self.sp_bath_accel.setFixedWidth(132)
        self.sp_bath_accel.setSuffix(" 分")
        self.sp_bath_accel.setToolTip(
            "剩余时间超过这个分钟数，就用 1 个道具把角色直接治好（默认 5 分钟）；\n"
            "填 0 = 不用加速，让它自然泡")

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        for _col, (_lab, _w) in enumerate((("模式", self.cb_mode),
                                           ("完成后", self.cb_after),
                                           ("间隔(秒)", self.sp_interval))):
            grid.addWidget(QLabel(_lab), 0, _col * 2)
            grid.addWidget(_w, 0, _col * 2 + 1)
        for _col, (_lab, _w) in enumerate((("刷本顺序", self.cb_order),
                                           ("入浴加速阈值", self.sp_bath_accel))):
            grid.addWidget(QLabel(_lab), 1, _col * 2)
            grid.addWidget(_w, 1, _col * 2 + 1)
        # 魂守：按数量（默认，等于老行为）还是按种类顺序
        self.cb_tm_order = QComboBox()
        self.cb_tm_order.addItem("按数量", "count")
        self.cb_tm_order.addItem("按种类", "kind")
        self.cb_tm_order.setMinimumWidth(150)
        self.cb_tm_order.setToolTip(
            "按数量：小/中魂守里挑所持最多的那款（默认）\n"
            "按种类：按右边选的顺序来，这一档没货才看下一档")
        self.cb_tm_order.setCurrentIndex(
            max(0, self.cb_tm_order.findData(self.cfg.get("tamamori_order", "count"))))
        self.cb_tm_order.currentIndexChanged.connect(self._on_tm_order_changed)

        self.cb_tm_kind = QComboBox()
        self.cb_tm_kind.addItem("小 → 中", ["small", "mid"])
        self.cb_tm_kind.addItem("中 → 小", ["mid", "small"])
        self.cb_tm_kind.setMinimumWidth(120)
        _ord = self.cfg.get("tamamori_kind_order") or ["small", "mid"]
        self.cb_tm_kind.setCurrentIndex(0 if list(_ord) == ["small", "mid"] else 1)
        self.cb_tm_kind.setEnabled(self.cb_tm_order.currentData() == "kind")

        grid.addWidget(QLabel("魂守优先级"), 2, 0)
        grid.addWidget(self.cb_tm_order, 2, 1)
        grid.addWidget(self.cb_tm_kind, 2, 3)

        grid.setColumnStretch(6, 1)     # 右边留白，别把控件拉变形
        self.acc_mode.add_layout(grid)

        self.cb_mode.currentIndexChanged.connect(self._on_mode_changed)
        self.cb_after.currentIndexChanged.connect(lambda _i: self._refresh_mode_title())
        self._refresh_mode_title()
        # 运行设置整行放在两栏下面，宽度够放下两行三列
        self.acc_mode.set_open(True)      # 运行设置默认展开，里面装的是常用项

        # 任务设置
        c3 = Card("gamepad-2", "任务设置")
        c3.layout().setStretch(1, 0)      # 标题列不再吃掉宽度
        c3.layout().insertSpacing(2, 40)  # 控件块离标题的间距（想让整块往右就调大）
        c3.layout().addStretch(1)         # 剩下的空白留到右边，控件整块靠左
        col = QVBoxLayout(); col.setSpacing(8)

        row0 = QHBoxLayout()
        self.cb_type = QComboBox()
        for _name, _key, _node in ENTRIES:
            self.cb_type.addItem(_name, _key)
        self.cb_type.setMinimumWidth(120)
        _idx = self.cb_type.findData(self.cfg.get("entry", "junreki"))
        self.cb_type.setCurrentIndex(_idx if _idx >= 0 else 0)
        self.cb_type.currentIndexChanged.connect(self._on_type_changed)
        self.lbl_copy = QLabel("副本")
        self.lbl_copy.setFixedWidth(44)     # 和下面「话」等宽，两个下拉框才能左边界对齐
        # 「读取」放在副本这一行：关卡那行只留标签和列表，按钮挪上来位置够
        self.btn_read_stages = _button("读取")
        self.btn_read_stages.setFixedWidth(72)
        self.btn_read_stages.setToolTip(
            "重新读取关卡列表（曜日任務就重新读今天的关卡）")
        self.btn_read_stages.clicked.connect(self.read_stages_list)
        row0.addWidget(self.lbl_copy); row0.addWidget(self.cb_type)
        row0.addSpacing(10)
        row0.addWidget(self.btn_read_stages)
        row0.addStretch(1)
        col.addLayout(row0)

        # 话：只有分话的副本才有这一层
        rowc = QHBoxLayout()
        self.lbl_chapter = QLabel("话")
        self.lbl_chapter.setFixedWidth(44)  # 和「副本」同宽
        self.cb_chapter = QComboBox()
        self.cb_chapter.setMinimumWidth(420)   # 和关卡列表同宽（最小/最大都一样），窄窗口也不跑偏
        self.cb_chapter.setMaximumWidth(600)   # 和下面关卡列表同宽，两行右边界才对得齐
        self.cb_chapter.currentIndexChanged.connect(self._on_chapter_changed)
        self.btn_read_chapters = _button("读取话列表")
        self.btn_read_chapters.setFixedWidth(128)
        self.btn_read_chapters.clicked.connect(self.read_chapters_list)
        # 曜日任務没有「话」这一层，那一行空着浪费，放个「金曜日（周五）」
        self.lbl_weekday = QLabel("")
        self.lbl_weekday.setObjectName("Hint")
        rowc.addWidget(self.lbl_chapter)
        rowc.addWidget(self.cb_chapter, 1)
        rowc.addWidget(self.btn_read_chapters)
        rowc.addWidget(self.lbl_weekday)
        col.addLayout(rowc)

        # 关卡：可勾多关，按列表顺序轮着刷
        row1 = QHBoxLayout()
        self.lst_stages = CheckList()
        self.lst_stages.setMinimumWidth(420)
        self.lst_stages.setMaximumWidth(600)
        self.lst_stages.setFixedHeight(132)   # 固定高度，别跟着关卡数量忽高忽矮
        self.lst_stages.itemChanged.connect(self._on_stage_item_changed)
        self.lbl_stage_tag = QLabel("关卡")
        self.lbl_stage_tag.setFixedWidth(44)     # 和「副本」「话」等宽，三行的左边界才齐
        row1.addWidget(self.lbl_stage_tag)
        row1.addWidget(self.lst_stages, 1)
        col.addLayout(row1)

        # 刷本计划：勾了的关卡排成一行小方块（序号 / 关卡名 / 次数 / 取消）
        rowplan = QHBoxLayout()
        self._plan_pad = QWidget()
        self._plan_pad.setFixedWidth(0)
        rowplan.addWidget(self._plan_pad)
        self.plan_scroll = InnerScrollArea()
        self.plan_scroll.setWidgetResizable(True)
        self.plan_scroll.setFrameShape(QFrame.NoFrame)
        # 只留竖向滚动条：横向的会盖住右列的字
        self.plan_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.plan_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.plan_scroll.setFixedHeight(90)     # 两行半：28 × 2 + 间距 6，再露出半行，一眼能看出下面还有
        self.plan_scroll.setMaximumWidth(600)
        self.chip_box = QWidget()
        self.chip_lay = QGridLayout(self.chip_box)
        self.chip_lay.setContentsMargins(0, 0, 12, 0)   # 右边留出滚动条的位置
        self.chip_lay.setHorizontalSpacing(6)
        self.chip_lay.setVerticalSpacing(6)
        self.plan_scroll.setWidget(self.chip_box)
        self._chips = []
        self._drag_pos = None          # 拖动中指针的全局坐标（自动滚动用）
        self._drag_src = None          # 正在拖第几个
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(30)
        self._auto_timer.timeout.connect(self._autoscroll_tick)
        rowplan.addWidget(self.plan_scroll, 1)
        col.addLayout(rowplan)

        rowp = QHBoxLayout()
        self.lbl_pick = QLabel("")
        self.lbl_pick.setObjectName("CardSub")
        rowp.addWidget(self.lbl_pick, 1)
        col.addLayout(rowp)

        c3.right.addLayout(col)

        rbox = CardWidget()
        rbox.setBorderRadius(10)
        rcol = QVBoxLayout(rbox)
        rcol.setContentsMargins(14, 10, 14, 10)
        rcol.setSpacing(6)
        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        rtitle = QLabel("运行控制")
        rtitle.setObjectName("CardTitle")
        top_row.addWidget(rtitle)

        # 只勾一个关卡时出现：勾上一就不数场次，一直打这一关
        self.ck_loop = CheckBox()
        self.ck_loop.setText("一直刷")
        self.ck_loop.setToolTip(
            "只勾一个关卡时可用。勾上就不数场次，一直打这一关，直到点「停止」。\n"
            "负伤、魂守不足这些还是会照常停下来处理。")
        self.ck_loop.setVisible(False)
        self.ck_loop.setFixedHeight(22)
        self.ck_loop.toggled.connect(lambda _v: self._refresh_plan_text())
        top_row.addWidget(self.ck_loop)
        top_row.addStretch(1)

        self.btn_start = _button("开始刷本", primary=True)
        self.btn_start.setFixedHeight(32)
        self.btn_start.clicked.connect(self.on_start)
        self.btn_pause = _button("暂停")
        self.btn_pause.setFixedHeight(32)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setToolTip("立刻停手；正在打的那一场会自己打完，停在结算界面，点「继续」接着刷")
        self.btn_pause.clicked.connect(self.on_pause)
        self.btn_stop = _button("停止")
        self.btn_stop.setFixedHeight(32)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.on_stop)
        top_row.addWidget(self.btn_start)
        top_row.addWidget(self.btn_pause)
        top_row.addWidget(self.btn_stop)
        rcol.addLayout(top_row)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(10)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(10)
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        bottom_row.addWidget(self.progress, 1)

        self.lbl_state = QLabel("未开始")
        self.lbl_state.setObjectName("State")
        bottom_row.addWidget(self.lbl_state)
        rcol.addLayout(bottom_row)

        lbox = CardWidget()
        lbox.setBorderRadius(10)
        lcol = QVBoxLayout(lbox)
        lcol.setContentsMargins(16, 14, 16, 14)
        lcol.setSpacing(6)
        ltitle = QLabel("最近日志")
        ltitle.setObjectName("CardTitle")
        lcol.addWidget(ltitle)
        self.lbl_recent = QLabel("还没有日志")
        self.lbl_recent.setObjectName("CardSub")
        self.lbl_recent.setWordWrap(True)
        self.lbl_recent.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.lbl_recent.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lcol.addWidget(self.lbl_recent, 1)

        # 任务页内的三个子页签改用 Fluent Pivot（带滑动指示条）
        self.farm_pivot = Pivot()
        for i, name in enumerate(("任务", "运行设置", "最近日志")):
            self.farm_pivot.addItem("farm_tab_%d" % i, name)
        self.farm_pivot.currentItemChanged.connect(self._reveal_farm_tab)
        tab_row = QHBoxLayout()
        tab_row.addWidget(self.farm_pivot)
        tab_row.addStretch(1)
        v.addLayout(tab_row)

        p_task = QWidget(); p_task.setObjectName("TabPage")
        l_task = QVBoxLayout(p_task)
        l_task.setContentsMargins(0, 0, 0, 0)
        l_task.setSpacing(12)
        l_task.addWidget(rbox)
        l_task.addWidget(c3)
        l_task.addStretch(1)

        p_run = QWidget(); p_run.setObjectName("TabPage")
        l_run = QVBoxLayout(p_run)
        l_run.setContentsMargins(0, 0, 0, 0)
        l_run.setSpacing(12)
        l_run.addWidget(self.acc_mode)
        l_run.addStretch(1)

        p_log = QWidget(); p_log.setObjectName("TabPage")
        l_log = QVBoxLayout(p_log)
        l_log.setContentsMargins(0, 0, 0, 0)
        l_log.setSpacing(12)
        l_log.addWidget(lbox, 1)

        self._farm_pages = [p_task, p_run, p_log]
        for p in self._farm_pages:
            v.addWidget(p)
        v.addStretch(1)
        self._show_farm_tab(0)
        self.farm_scroll.setWidget(w)
        outer.addWidget(self.farm_scroll)
        return page

    def _reveal_farm_tab(self, key):
        try:
            idx = int(str(key).rsplit("_", 1)[-1])
        except Exception:
            return
        for i, p in enumerate(self._farm_pages):
            p.setVisible(i == idx)

    def _show_farm_tab(self, idx):
        try:
            self.farm_pivot.setCurrentItem("farm_tab_%d" % idx)
        except Exception:
            pass
        for i, p in enumerate(self._farm_pages):
            p.setVisible(i == idx)

    def _refresh_mode_title(self):
        if not hasattr(self, "acc_mode"):
            return
        self.acc_mode.title.setText(
            f"运行设置 · {self.cb_mode.currentText()} · {self.cb_after.currentText()}")

    def _on_type_changed(self, *_):
        """切换副本入口：分话的显示「话」这一行，曜日任務直接读关卡"""
        self._show_chapter_row()
        self._fill_chapters()
        self._fill_stages()
        self.cfg["entry"] = self._entry_key()
        config.save(self.cfg)
        self._ensure_home_after_switch("副本")

    def _show_chapter_row(self):
        need = self._entry_key() in CHAPTERED
        for w in (self.lbl_chapter, self.cb_chapter, self.btn_read_chapters):
            w.setVisible(need)
        self.btn_read_stages.setText("读取")   # 按钮挪到副本那行了，位置窄，固定两个字
        if need:
            self.lbl_weekday.setVisible(False)
        else:
            no = weekdaylog.day_no_now()
            self.lbl_weekday.setText("%s（%s）" % (weekdaylog.day_jp(no),
                                                   weekdaylog.day_name(no)))
            self.lbl_weekday.setVisible(True)

    def _fill_chapters(self):
        """用缓存的话列表填下拉框（不用内置、不联网）"""
        self.cb_chapter.blockSignals(True)
        self.cb_chapter.clear()
        entry = self._entry_key()
        saved = config.get_entry(self.cfg, entry).get("chapter") or {}
        if entry not in CHAPTERED:
            self.cb_chapter.blockSignals(False)
            return
        chapters = config.get_entry(self.cfg, entry).get("chapters") or []
        if not chapters:
            self.cb_chapter.addItem("（还没读过，点「读取话列表」）", {})
        else:
            for c in chapters:
                text = "%s　%s" % (c.get("title", ""), c.get("sub", "")) if c.get("sub") \
                    else c.get("title", "")
                self.cb_chapter.addItem(text, c)
            want = config.ckey(saved)
            for i in range(self.cb_chapter.count()):
                if config.ckey(self.cb_chapter.itemData(i) or {}) == want:
                    self.cb_chapter.setCurrentIndex(i)
                    break
        self.cb_chapter.blockSignals(False)

    def _fill_stages(self):
        """用缓存的关卡列表填勾选列表，勾上之前选过的那些"""
        self._filling = True
        try:
            entry = self._entry_key()
            self.lst_stages.clear()
            stages = config.entry_stages(self.cfg, entry)
            picked = [config.ckey({"title": s.get("title"), "sub": s.get("sub")})
                      for s in config.entry_selected(self.cfg, entry)]
            if not stages:
                tip = "（还没读过，点「读取关卡」）" if entry in CHAPTERED else \
                    "（还没读过，点「读取曜日关卡」）"
                it = QListWidgetItem(tip)
                it.setFlags(Qt.NoItemFlags)
                it.setForeground(QColor("#7c828d"))
                self.lst_stages.addItem(it)
            else:
                for s in stages:
                    text = "%s　%s" % (s.get("title", ""), s.get("sub", "")) if s.get("sub") \
                        else s.get("title", "")
                    it = QListWidgetItem(text)
                    it.setData(Qt.UserRole, s)
                    it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                    key = config.ckey({"title": s.get("title"), "sub": s.get("sub")})
                    it.setCheckState(Qt.Checked if key in picked else Qt.Unchecked)
                    self.lst_stages.addItem(it)
            self._fill_plan()
        finally:
            self._filling = False

    def _order_mode(self) -> str:
        return str(self.cfg.get("stage_order", "picked"))

    def _ordered_selected(self, entry=None) -> list:
        """当前勾了的关卡，带次数，按「勾选先后」或「列表顺序」排好"""
        entry = entry or self._entry_key()
        sel = []
        for s in config.entry_selected(self.cfg, entry):
            if not isinstance(s, dict):
                continue
            sel.append({"title": s.get("title", ""), "sub": s.get("sub", ""),
                        "times": max(1, int(s.get("times", 1) or 1))})
        if self._order_mode() == "list":
            pos = {config.ckey(s): i
                   for i, s in enumerate(config.entry_stages(self.cfg, entry))}
            sel.sort(key=lambda s: pos.get(config.ckey(s), 999))
        return sel

    def _save_selected(self, sel: list):
        entry = self._entry_key()
        config.set_entry_selected(self.cfg, entry, list(sel))
        # 记一笔「用户自己动过勾选」，重启后别拿池子把勾选全选盖掉
        config.get_entry(self.cfg, entry)["picked"] = True
        config.save(self.cfg)

    def _refresh_plan_text(self):
        self.lbl_pick.setText(self._plan_text(self._ordered_selected()))

    def _plan_text(self, sel) -> str:
        if not sel:
            return "还没勾关卡（点关卡就能勾上，可以勾多关）"
        if len(sel) == 1 and getattr(self, "ck_loop", None) is not None \
                and self.ck_loop.isChecked():
            return "1 关 · 一直刷（不数场次，点「停止」才停）"
        total = sum(s["times"] for s in sel)
        if len(sel) == 1:
            return "1 关 · %d 场（%s ×%d）" % (total, sel[0]["title"], sel[0]["times"])
        tail = "（顺序跟列表）" if self._order_mode() == "list" else ""
        return "%d 关 · 共 %d 场%s" % (len(sel), total, tail)

    def _fill_plan(self):
        """把已选关卡画成一行方块"""
        self._plan_fill = True
        try:
            sel = self._ordered_selected()
            while self.chip_lay.count():
                it = self.chip_lay.takeAt(0)
                w = it.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
            self._chips = []
            locked = self._order_mode() == "list"
            for i, s in enumerate(sel):
                chip = PlanChip(i, s, s.get("times", 1), draggable=not locked)
                chip.moved.connect(self._chip_moved)
                chip.dragging.connect(self._chip_dragging)
                chip.removed.connect(self._chip_removed)
                chip.timesChanged.connect(self._set_times)
                self.chip_lay.addWidget(chip, i // 2, i % 2)   # 两列，往下排
                self._chips.append(chip)
            has = bool(sel)
            self.plan_scroll.setVisible(has)
            self._plan_pad.setVisible(has)
            # 左边空出「关卡」标签那么宽，跟上面的列表对齐
            self._plan_pad.setFixedWidth(self.lbl_stage_tag.sizeHint().width())
            # 计划框宽度交给布局撑满，和上面的关卡列表同宽；内容多了在框里滚
            self.plan_scroll.updateGeometry()
            self.plan_scroll.setToolTip(
                "顺序跟关卡列表走，去【设置】里切回「按勾选先后」才能拖"
                if locked else "按住方块拖到另一关上，两关直接对调序号，✕ 取消这一关")
            single = len(sel) == 1
            self.ck_loop.setVisible(single)
            if not single and self.ck_loop.isChecked():
                self.ck_loop.setChecked(False)      # 多选时强制取消
            self.lbl_pick.setText(self._plan_text(sel))
        finally:
            self._plan_fill = False

    def _set_times(self, key, value):
        """次数改了：只存和更新汇总，不重建表（重建会把正在用的输入框干掉）"""
        if getattr(self, "_plan_fill", False):
            return
        sel = self._ordered_selected()
        for s in sel:
            if config.ckey(s) == key:
                s["times"] = max(1, int(value))
        self._save_selected(sel)
        self.lbl_pick.setText(self._plan_text(sel))

    def _target_index(self, global_pos):
        """指针离哪个方块最近，就是跟哪个换位置"""
        p = self.chip_box.mapFromGlobal(global_pos)
        best, best_d = None, None
        for i, ch in enumerate(self._chips):
            c = ch.geometry().center()
            d = (c.x() - p.x()) ** 2 + (c.y() - p.y()) ** 2
            if best_d is None or d < best_d:
                best, best_d = i, d
        return best

    def _clear_hint(self):
        for ch in self._chips:
            ch.set_hint(False)

    def _hint_only(self, src, tgt):
        """只把 tgt 那个方块点亮"""
        for i, ch in enumerate(self._chips):
            ch.set_hint(tgt is not None and i == tgt and i != src)

    def _chip_dragging(self, src: int, global_pos):
        """拖的过程中高亮「松手会跟它换位」的那个方块"""
        if self._order_mode() != "picked":
            return
        self._drag_pos = global_pos
        self._drag_src = src
        self._hint_only(src, self._target_index(global_pos))
        if not self._auto_timer.isActive():
            self._auto_timer.start()

    def _autoscroll_tick(self):
        """拖到计划区上下边缘就自己滚，指针停着也滚（否则一排 8 关根本拖不下去）"""
        if self._drag_pos is None or self._order_mode() != "picked":
            self._auto_timer.stop()
            return
        vp = self.plan_scroll.viewport()
        p = vp.mapFromGlobal(self._drag_pos)
        edge = 18
        step = 0
        if p.y() < edge:
            step = -max(2, int((edge - p.y()) / edge * 14))
        elif p.y() > vp.height() - edge:
            step = max(2, int((p.y() - (vp.height() - edge)) / edge * 14))
        if not step:
            return
        bar = self.plan_scroll.verticalScrollBar()
        bar.setValue(bar.value() + step)
        # 滚完可选区变了，高亮跟着更新（方块在 chip_box 里，坐标已跟着滚动变）
        self._hint_only(self._drag_src, self._target_index(self._drag_pos))

    def _chip_moved(self, src: int, global_pos):
        """方块松手：跟落点上那个方块互换序号（3 拖到 1 上，1 变 3、3 变 1）"""
        self._clear_hint()
        self._auto_timer.stop()
        self._drag_pos = None
        self._drag_src = None
        if self._order_mode() != "picked":
            return
        tgt = self._target_index(global_pos)
        if tgt is None or tgt == src:
            return
        sel = self._ordered_selected()
        if not (0 <= src < len(sel) and 0 <= tgt < len(sel)):
            return
        sel[src], sel[tgt] = sel[tgt], sel[src]
        self._save_selected(sel)
        self._fill_plan()

    def _chip_removed(self, index: int):
        """点 ✕：取消这一关（列表里的勾也一起去掉）"""
        sel = self._ordered_selected()
        if not (0 <= index < len(sel)):
            return
        key = config.ckey(sel[index])
        sel.pop(index)
        self._save_selected(sel)
        self._filling = True
        try:
            for i in range(self.lst_stages.count()):
                it = self.lst_stages.item(i)
                d = it.data(Qt.UserRole)
                if isinstance(d, dict) and config.ckey(d) == key:
                    it.setCheckState(Qt.Unchecked)
                    break
        finally:
            self._filling = False
        self._fill_plan()

    def _on_tm_order_changed(self, *_):
        self.cb_tm_kind.setEnabled(self.cb_tm_order.currentData() == "kind")

    def _on_order_changed(self, *_):
        self.cfg["stage_order"] = self.cb_order.currentData() or "picked"
        config.save(self.cfg)
        self._fill_plan()

    def _on_chapter_changed(self, *_):
        if getattr(self, "_filling", False):
            return
        entry = self._entry_key()
        chapter = self.cb_chapter.currentData() or {}
        if not isinstance(chapter, dict):
            chapter = {}
        config.get_entry(self.cfg, entry)["chapter"] = dict(chapter)
        config.save(self.cfg)
        self._fill_stages()

    def _on_stage_item_changed(self, item):
        """勾上就追加到计划末尾，取消就摘掉；已有次数保留"""
        if getattr(self, "_filling", False):
            return
        data = item.data(Qt.UserRole)
        if not isinstance(data, dict):
            return
        key = config.ckey(data)
        sel = self._ordered_selected()
        if item.checkState() == Qt.Checked:
            if all(config.ckey(s) != key for s in sel):
                sel.append({"title": data.get("title", ""),
                            "sub": data.get("sub", ""), "times": 1})
        else:
            sel = [s for s in sel if config.ckey(s) != key]
        self._save_selected(sel)
        self._fill_plan()

    def _need_game(self, what: str, silent: bool = False) -> bool:
        if cdp_alive():
            return True
        if silent:
            return False
        DarkMsg.info(
            self, "需要先打开游戏",
            f"读取{what}要连上游戏：\n"
            "先到【启动游戏】点「启动」，等画面出来后回来点读取。")
        return False

    def _busy(self) -> bool:
        lw = getattr(self, "lw", None)
        return bool(lw and lw.isRunning())

    def read_chapters_list(self):
        entry = self._entry_key()
        if entry not in CHAPTERED:
            return
        if not self._need_game("话列表") or self._busy():
            return
        from worker import ListWorker
        self.btn_read_chapters.setEnabled(False)
        self.btn_read_chapters.setText("读取中")
        self.append_log(">>> 正在读取「%s」的话列表…" % self.cb_type.currentText())
        self.lw = ListWorker(self.cfg, "chapters", entry=entry, parent=self)
        self.lw.sig_done.connect(self._on_list_done)
        self.lw.start()

    def read_stages_list(self, silent: bool = False):
        entry = self._entry_key()
        if not self._need_game("关卡列表", silent=silent) or self._busy():
            return
        from worker import ListWorker
        chapter = {} if entry not in CHAPTERED else (self.cb_chapter.currentData() or {})
        if entry in CHAPTERED and not chapter.get("title"):
            DarkMsg.info(self, "先选话", "先点「读取话列表」，然后选一话再读关卡。")
            return
        self.btn_read_stages.setEnabled(False)
        self.btn_read_stages.setText("读取中")
        what = "曜日任務" if entry == "weekday" else "「%s / %s」" % (
            self.cb_type.currentText(), chapter.get("title", ""))
        self.append_log(f">>> 正在读取{what}的关卡…")
        kind = "weekday" if entry == "weekday" else "stages"
        self.lw = ListWorker(self.cfg, kind, entry=entry, chapter=chapter, parent=self)
        self.lw.sig_done.connect(self._on_list_done)
        self.lw.start()

    def _sync_stages_silent(self):
        """勾选和今天的名单对不上时，静默从游戏读一次关卡名，把勾选对回去"""
        if not getattr(self, "_stage_sync", False):
            return
        if self.worker and self.worker.isRunning():
            return
        if not cdp_alive():
            self.append_log(">>> 游戏还没开，勾选等开刷前核对时再对")
            return
        self.append_log(">>> 自动读一次曜日关卡名，把勾选对回去…")
        self.read_stages_list(silent=True)

    def refresh_stages(self):
        """兼容旧按钮/提醒逻辑：按当前入口读该读的那一层"""
        entry = self._entry_key()
        if entry in CHAPTERED:
            self.read_stages_list()
        else:
            self.read_stages_list()

    def _on_list_done(self, cards, err):
        self.btn_read_chapters.setEnabled(True)
        self.btn_read_chapters.setText("读取话列表")
        self.btn_read_stages.setEnabled(True)
        self.btn_read_stages.setText("读取关卡" if self._entry_key() in CHAPTERED
                                     else "读取曜日关卡")
        if err:
            self.append_log(f"!!! 读取失败：{err}")
            DarkMsg.warn(self, "读取失败", err)
            return

        lw = getattr(self, "lw", None)
        kind = getattr(lw, "kind", "stages")
        entry = getattr(lw, "entry", self._entry_key())
        e = config.get_entry(self.cfg, entry)
        data = [{"title": c.get("title", ""), "sub": c.get("sub", ""),
                 "idx": c.get("idx", i)} for i, c in enumerate(cards)]

        if kind == "chapters":
            e["chapters"] = data
            # 之前选的话还在就保留；否则默认最后一话（列表是新的在上，最后一话是最早解锁的，
            # 通常才是有战场可打的那一话，最新一话常常还在剧情没推过去）
            old = config.ckey(e.get("chapter") or {})
            keep = next((c for c in data if config.ckey(c) == old), None)
            e["chapter"] = dict(keep or (data[-1] if data else {}))
            config.save(self.cfg)
            self._fill_chapters()
            self._fill_stages()
            self.append_log(f">>> 读到 {len(data)} 话")
            return

        if entry == "weekday":
            e["stages"] = data
            e["day"] = game_day()
            if getattr(self, "_stage_sync", False):
                # 勾选的名字和池子对不上（换了语言/池子更新），现在手里有游戏的真名单了，
                # 先按名字对，对不上按关卡顺序对，次数原样保留。
                self._stage_sync = False
                prev = [s for s in (e.get("stages_prev") or []) if isinstance(s, dict)]
                by_key = {(s.get("title"), s.get("sub", "")): s for s in data}
                pos = {}
                for i, s in enumerate(prev):
                    pos.setdefault((s.get("title"), s.get("sub", "")), i)
                new_sel = []
                for s in (e.get("selected") or []):
                    if not isinstance(s, dict):
                        continue
                    hit = by_key.get((s.get("title"), s.get("sub", "")))
                    if hit is None:
                        i = pos.get((s.get("title"), s.get("sub", "")))
                        if i is not None and i < len(data):
                            hit = data[i]
                    if hit is not None:
                        new_sel.append({"title": hit["title"], "sub": hit.get("sub", ""),
                                        "times": max(1, int(s.get("times", 1) or 1))})
                if new_sel:
                    e["selected"] = new_sel
                    self.append_log(
                        f">>> 勾选已按游戏里的关卡名对上 {len(new_sel)} 关（次数保留）")
                e.pop("stages_prev", None)
        else:
            e.setdefault("stage_lists", {})[config.ckey(e.get("chapter"))] = data
            # 重读后把已勾的关卡过滤一遍（关卡可能变了）
            old = e.get("selected", {}).get(config.ckey(e.get("chapter"))) or []
            keys = {config.ckey(s) for s in data}
            e["selected"][config.ckey(e.get("chapter"))] = [
                s for s in old if config.ckey(s) in keys]
        config.save(self.cfg)
        self._fill_stages()
        extra = f"（{e.get('day')} 有效）" if entry == "weekday" else ""
        self.append_log(f">>> 读到 {len(data)} 个关卡{extra}")

    def _on_mode_changed(self, *_):
        self._refresh_mode_title()
        self._ensure_home_after_switch("运行模式")

    def _ensure_home_after_switch(self, reason: str):
        """
        切换模式/副本类型后，确保游戏回到主界面。
        否则游戏可能停在编队/报告书/章末界面，直接开刷会定位失败。
        """
        if not getattr(self, "_ready", False):
            return
        if self.worker and self.worker.isRunning():
            return
        if not cdp_alive():
            return
        self.append_log(f">>> {reason}已切换，把游戏带回主界面…")
        from worker import HomeWorker
        self.hw = HomeWorker(self.cfg, self)
        self.hw.sig_done.connect(
            lambda ok, msg: self.append_log(
                ">>> 已回到主界面" if ok else f"!!! 未能回到主界面：{msg}"))
        self.hw.start()

    def _maybe_remind_weekday(self):
        """
        每天提醒一次：曜日任務的关卡列表还没读。
        不再自动静默读取，改成弹窗问用户。
        跨天时会先把上一游戏日读到的列表和勾选清掉——曜日任务每天轮换，
        旧关卡今天点不到，留着会让刷本一直撞「点不动」。
        """
        today = game_day()
        wk = config.get_entry(self.cfg, "weekday")
        old_day = wk.get("day") or ""
        # 今天已经从游戏里读到过真名单（source=game）就别拿池子盖掉；
        # 池子填的、或者老版本没标 source 的，每次启动都按当前池子 + 语言重填一遍——
        # 池子换过（补了中文、加了新关卡）重启就能生效。
        if old_day == today and (wk.get("source") or "") == "game":
            return
        if self.worker and self.worker.isRunning():
            return                      # 正在刷本，别打扰（也先别清界面）
        # 本次运行只重填一次：daytimer 每 30 分钟会再调进来，别反复盖掉用户改过的勾选
        if getattr(self, "_weekday_refilled", False):
            return
        self._weekday_refilled = True

        # 1.9.8：不再弹窗问「去读吗」。assets/weekday_pool.json 里就有每天该有的关卡
        # （从游戏主数据表抽的），直接拿来把列表填好；勾选不自动勾，由用户自己挑。
        # 池子可能比游戏旧，所以开刷前还会拿游戏里的实际名单核一遍，不会点错关。
        pool = weekdaylog.pool_stages(lang=self.cfg.get("lang_mode", "auto"))
        if pool:
            if old_day and old_day != today:
                self.append_log(f">>> 游戏日变了（{old_day} → {today}），按曜日池子重填")
            prev_stages = list(wk.get("stages") or [])
            wk["stages"] = pool
            # 曜日池子只负责把当天的关卡列出来，不再自动勾选任何关。
            # 跨天清掉昨天的勾选，同一天保留用户已经勾好的（次数也保留）。
            new_day = bool(old_day and old_day != today)
            keys = {(s.get("title", ""), s.get("sub", "")) for s in pool}
            old_sel = [s for s in (wk.get("selected") or []) if isinstance(s, dict)]
            if new_day:
                wk["selected"] = []
                wk["picked"] = False          # 新的一天，等用户自己勾
            else:
                keep = [s for s in old_sel
                        if (s.get("title", ""), s.get("sub", "")) in keys]
                if keep:
                    wk["selected"] = keep         # 今天挑过的照旧，次数也保留
                elif old_sel and wk.get("picked"):
                    # 名字一个都对不上（换了语言、池子更新）：勾选先留着，
                    # 记住旧名单的顺序，稍后拿游戏里的真名单按顺序对回去
                    wk["stages_prev"] = prev_stages
                    wk["selected"] = old_sel
                    self._stage_sync = True
                elif wk.get("picked"):
                    wk["selected"] = []           # 用户主动全取消过，别自动又勾上
                else:
                    wk["selected"] = []           # 没勾过也别自动勾，等用户自己挑
            wk["day"] = today
            wk["source"] = "pool"
            self.cfg["weekday_remind_day"] = today
            config.save(self.cfg)
            self.append_log(
                f">>> 已按曜日池子填好今天的 {len(pool)} 关（{weekdaylog.day_name()}），"
                f"勾选保留 {len(wk['selected'])} 关；开刷前会再和游戏里的实际名单核一次")
            if getattr(self, "_stage_sync", False):
                self.append_log(">>> 勾选的名字和今天的名单对不上，稍后自动从游戏读一次对回去")
                QTimer.singleShot(1500, self._sync_stages_silent)
            if self._entry_key() == "weekday":
                self._show_chapter_row()      # 顺带把「金曜日（周五）」刷成今天
                self._fill_stages()
                self._fill_plan()
            return

        # 池子里没有今天的数据（游戏加了新关卡？）→ 退回原来的提醒
        if old_day and old_day != today:
            had = len(wk.get("stages") or []), len(wk.get("selected") or [])
            wk["stages"] = []
            wk["selected"] = []
            wk["day"] = ""              # 空 = 今天还没读
            config.save(self.cfg)
            self.append_log(f">>> 游戏日变了（{old_day} → {today}），"
                            f"曜日任務列表和勾选已清空（旧：{had[0]} 关 / 勾了 {had[1]} 个）")
            if self._entry_key() == "weekday":
                self._fill_stages()
                self._fill_plan()

        # 记下"今天提醒过"，避免每次启动都弹
        self.cfg["weekday_remind_day"] = today
        config.save(self.cfg)

        go = DarkMsg.confirm(
            self, "曜日任務还没刷新",
            f"今天是新的游戏日（{today}），曜日任務的关卡列表还没读取。\n\n"
            "现在去读吗？\n\n"
            "· 读之前请先把游戏打开并进入主界面\n"
            "· 也可以稍后在【刷本】页手动点「刷新」",
            ok_text="现在读取", cancel_text="稍后再说")
        if not go:
            self.append_log(">>> 已推迟曜日任務刷新（稍后可在【刷本】页点「刷新」）")
            return

        if not cdp_alive():
            DarkMsg.info(
                self, "还没有游戏窗口",
                "读取关卡需要连上游戏：\n\n"
                "1. 到【启动游戏】点「启动」\n"
                "2. 等游戏进入主界面\n"
                "3. 回来点【刷本】页的「刷新」")
            self.append_log(">>> 想读取曜日任務，但游戏没打开")
            return

        self.append_log(">>> 按提醒刷新曜日任務…")
        self.refresh_stages()
