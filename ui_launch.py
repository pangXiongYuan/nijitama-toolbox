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
from ui_common import WINDOW_PRESETS, cdp_alive
from ui_dialogs import DarkMsg, LoginProbe


"""启动游戏、连接探测、自动登录与刷本任务控制。"""

class LaunchMixin(object):
    def _entry_key(self) -> str:
        return self.cb_type.currentData() or "junreki"

    def _preset(self):
        key = self.cb_win_launch.currentData()
        for k, name, w_, h_, m_ in WINDOW_PRESETS:
            if k == key:
                return k, w_, h_, m_
        return "small", 960, 540, False

    def _sync_window_preset(self, *_):
        src = self.sender()
        other = self.cb_win_set if src is self.cb_win_launch else self.cb_win_launch
        key = self._preset()[0] if src is self.cb_win_launch else self.cb_win_set.currentData()
        for i in range(other.count()):
            if other.itemData(i) == key:
                other.blockSignals(True)
                other.setCurrentIndex(i)
                other.blockSignals(False)
                break
        self._refresh_run_cfg()

    def _sound_effective(self) -> bool:
        """无头模式强制静音"""
        return bool(self.sw_sound.isChecked()) and not self.sw_headless.isChecked()

    def _refresh_run_cfg(self):
        if not hasattr(self, "lbl_run_cfg"):
            return
        win = self.cb_win_launch.currentText()
        sound = "声音开" if self._sound_effective() else "静音"
        head = "无头" if self.sw_headless.isChecked() else "有窗口"
        self.lbl_run_cfg.setText(f"{win} · {sound} · {head}")

    def _set_launch_button(self, state):
        """启动按钮三态：idle=可启动 / starting=等窗口 / running=已连上（灰掉显示游戏中）"""
        self._launch_state = state
        if not hasattr(self, "btn_launch"):
            return
        if state == "running":
            self.btn_launch.setEnabled(False)
            self.btn_launch.setText("游戏中")
        elif state == "starting":
            self.btn_launch.setEnabled(False)
            self.btn_launch.setText("启动中")
        else:
            self.btn_launch.setEnabled(True)
            self.btn_launch.setText("启动")

    def _refresh_conn(self):
        """
        连接状态轮询：探测放到后台线程，UI 线程完全不被阻塞。
        并且只在状态变化时才改文字/样式（重设样式表很贵）。
        """
        if not hasattr(self, "lbl_conn"):
            return
        probe = getattr(self, "_probe", None)
        if probe is not None and probe.isRunning():
            return
        self._probe = ConnProbe(CDP_PORT, self)
        self._probe.sig_result.connect(self._on_conn_result)
        self._probe.start()

    def _on_conn_result(self, ok: bool):
        if ok == getattr(self, "_conn_state", None):
            return
        self._conn_state = ok
        if ok:
            self.lbl_conn.setText("● 已连接")
            self.lbl_conn.setStyleSheet("color:#5fbf7f; font-size:13px;")
            self._set_launch_button("running")
        else:
            self.lbl_conn.setText("○ 未检测到")
            self.lbl_conn.setStyleSheet("color:#7c828d; font-size:13px;")
            # 启动中不要被一次探测失败改回「启动」；等轮询超时自己恢复
            if getattr(self, "_launch_state", "idle") != "starting":
                self._set_launch_button("idle")

    def open_game(self):
        from gamebot import chrome_args, clean_session_restore, find_chrome, profile_for
        self._check_profile_mismatch()
        _browser = str(self.cb_browser.currentData() or "edge")
        _custom = self._browser_path
        exe = find_chrome(_browser, _custom)
        if not exe:
            DarkMsg.warn(
                self, "找不到浏览器",
                "按当前设置没找到浏览器。\n\n"
                "「自动」会用 Edge，其次 Chrome；\n"
                "「自定义」只支持 Chromium 内核（Firefox 玩不了这个协议）。")
            return
        if cdp_alive():
            self.statusBar().showMessage("游戏窗口已经在运行了", 4000)
            self._refresh_conn()
            return
        key, w_, h_, maximized = self._preset()
        profile = profile_for(_browser)
        # 同一个用户目录已有浏览器进程、但它没开调试端口时，再启动一次只会把网址
        # 交给旧进程（Edge 留后台的进程就会这样），游戏开得起来、工具箱却一直连不上。
        # 先把这种旧进程关掉，再用同一目录重新启动。
        try:
            stale = gamebot.close_stale_profile_browsers(profile, CDP_PORT)
        except Exception:
            stale = []
        if stale:
            self.append_log("!!! 发现旧的浏览器进程占着配置目录、但没开调试端口，已先关掉："
                            + "、".join("%s(PID %d)" % (n, p) for p, n in stale))
            time.sleep(0.3)
        clean_session_restore(profile)   # 别让旧 profile 的会话恢复出多余标签页
        # 启动参数只有 gamebot.chrome_args 一份，避免两边不一致
        args = chrome_args(
            gpu_mode=self.cb_gpu.currentData(),
            width=w_, height=h_, maximized=maximized,
            mute=not self._sound_effective(),
            profile=profile, port=CDP_PORT)
        args.append(GAME_URL)
        try:
            paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
            self._chrome_log = paths.DATA_DIR / "chrome_start.log"
            lf = open(self._chrome_log, "wb")
            subprocess.Popen([exe] + args,
                             creationflags=0x00000008 | 0x00000200,
                             stdout=lf, stderr=subprocess.STDOUT,
                             close_fds=True)
            lf.close()
            self.append_log(f">>> 启动命令: {exe}")
            self.append_log("    " + " ".join(args))
        except Exception as e:
            DarkMsg.warn(self, "打开失败", f"无法启动浏览器：\n{e}")
            return

        # 不能立刻说成功：等调试端口真的起来
        self.append_log(f">>> 正在启动游戏窗口（{key}"
                        f"{'，静音' if not self._sound_effective() else ''}）")
        self._set_launch_button("starting")
        self._launch_deadline = time.time() + 45
        self._poll_launch()

    def _auto_login_bg(self):
        """启动游戏后，停在登录页就用保存的账号登一下（后台线程，不卡界面）"""
        email, pw = account.load()
        if not email or not pw or not cdp_alive():
            return
        # 正在刷本时别插一脚，两个 Playwright 抢同一个窗口容易出事
        if self.worker and self.worker.isRunning():
            return
        busy = getattr(self, "_login_probe", None)
        if busy is not None and busy.isRunning():
            return
        self._login_probe = LoginProbe(self)
        self._login_probe.sig_log.connect(self.append_log)
        self._login_probe.sig_done.connect(self._on_login_probe_done)
        self._login_probe.start()

    def _on_login_probe_done(self, ok, msg):
        if msg:
            self.append_log("!! " + msg)
            DarkMsg.warn(self, "自动登录失败", msg)

    def _poll_launch(self):
        """轮询等待浏览器调试端口就绪"""
        if cdp_alive():
            self._set_launch_button("running")
            self.append_log(">>> 游戏窗口已就绪")
            self.statusBar().showMessage("游戏窗口已启动", 5000)
            self._refresh_conn()
            # 停一会儿再判断要不要自动登录：页面还在加载时 URL 还没跳到 /login
            QTimer.singleShot(7000, self._auto_login_bg)
            return
        if time.time() > getattr(self, "_launch_deadline", 0):
            self._set_launch_button("idle")
            self.append_log("!!! 浏览器没有起来（调试端口未就绪）")
            detail = ""
            try:
                log_p = getattr(self, "_chrome_log", None)
                if log_p and Path(log_p).exists():
                    lines = Path(log_p).read_text(
                        encoding="utf-8", errors="ignore").strip().splitlines()
                    if lines:
                        detail = "\n\n----- Chrome 输出（最后几行）-----\n" + \
                                 "\n".join(lines[-6:])
                        self.append_log("\n".join(lines[-6:]))
            except Exception:
                pass
            DarkMsg.warn(
                self, "启动失败",
                "浏览器没能启动。常见原因：\n\n"
                "1. 已经有一个游戏窗口在使用同一份配置目录\n"
                "   → 先把它关掉再试\n"
                "2. Chrome 被安全软件拦住了\n"
                f"\n日志文件：data\\chrome_start.log{detail}")
            return
        QTimer.singleShot(500, self._poll_launch)

    def _plan_sig(self) -> str:
        """计划指纹：入口 + 话 + 关卡×次数 + 顺序模式，任一变了就不算同一次"""
        ch = self.cfg.get("chapter") or {}
        payload = {
            "entry": self.cfg.get("entry"),
            "chapter": [ch.get("title", ""), ch.get("sub", "")],
            "stages": [[s.get("title", ""), s.get("sub", ""),
                        int(s.get("times", 1) or 1)]
                       for s in (self.cfg.get("stages") or [])],
            "order": self._order_mode(),
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

    def _save_progress(self, done: int, target: int, why=None):
        if int(done) <= 0:
            # 一场都没完成，没有“上次刷到哪”可言，别留空记录
            if self.cfg.get("run_progress"):
                self.cfg["run_progress"] = {}
                config.save(self.cfg)
            return
        rp = self.cfg.get("run_progress") or {}
        if why is None:
            why = rp.get("why", "")
        self.cfg["run_progress"] = {
            "sig": getattr(self, "_run_sig", "") or rp.get("sig", ""),
            "done": int(done),
            "target": int(target),
            "saved_at": time.strftime("%Y-%m-%d %H:%M"),
            "why": str(why)[:60],
        }
        config.save(self.cfg)

    def _ask_resume(self, target: int) -> int:
        """有上次没跑完的进度就问一句，返回从第几场开始（0 = 从头）"""
        self._run_sig = self._plan_sig()
        rp = self.cfg.get("run_progress") or {}
        done = rp.get("done")
        if isinstance(done, int) and target and done >= target:
            # 上次其实已经跑满了（比如跑完没点过开始），旧记录直接扔掉
            self.append_log(">>> 上次已经跑满 %d/%d，清掉旧记录" % (done, target))
            self.cfg["run_progress"] = {}
            config.save(self.cfg)
            return 0
        if not isinstance(done, int) or not (0 < done < target):
            return 0
        if rp.get("sig") != self._run_sig:
            self.append_log(">>> 计划变了，忽略上次进度 %s/%s" % (done, rp.get("target")))
            self.cfg["run_progress"] = {}
            config.save(self.cfg)
            return 0

        why = rp.get("why") or "未知原因"
        self.append_log(">>> 上次刷到 %d/%d（停在：%s，%s）"
                        % (done, target, why, rp.get("saved_at", "")))
        go = DarkMsg.confirm(
            self, "接着上次的进度？",
            "上次刷到 %d/%d，停在「%s」。\n\n"
            "· 「继续」：从第 %d 场接着刷\n"
            "· 「从头开始」：清掉旧进度重新数\n\n"
            "如果是负伤停的，先去游戏里把伤治好，不然一开始又会被拦下。"
            % (done, target, why, done + 1),
            ok_text="继续", cancel_text="从头开始")
        if go:
            self.append_log(">>> 选择继续：从第 %d 场接着刷" % (done + 1))
            return done
        self.append_log(">>> 选择从头开始：已清空 %d/%d 的进度" % (done, target))
        self.cfg["run_progress"] = {}
        config.save(self.cfg)
        return 0

    def on_start(self):
        from worker import BotWorker

        # 点击后先占位，连点、弹窗重入和旧任务收尾期间都不能再开第二个线程。
        old_worker = getattr(self, "worker", None)
        if getattr(self, "_run_active", False) or (old_worker is not None and old_worker.isRunning()):
            self.statusBar().showMessage("刷本已在运行，请勿重复启动", 3000)
            return False

        if self.cb_mode.currentData() == "attach" and not cdp_alive():
            DarkMsg.info(
                self, "还没有游戏窗口",
                "普通模式需要先打开游戏：\n"
                "1. 到【启动游戏】点「启动」\n"
                "2. 等游戏画面出来\n"
                "3. 回来点「开始刷本」\n\n"
                "或把模式改成【一条龙】，它会自动打开。")
            return

        name = self._collect_cfg()
        config.save(self.cfg)
        if not self.cfg.get("stages"):
            DarkMsg.info(
                self, "还没选关卡",
                "先在【刷本】页选好副本和话，点「读取关卡」，"
                "再把要刷的关卡勾上（可以勾多关，按列表顺序轮着刷）。")
            return

        target = self.cfg["runs"] or 1
        self._run_target = int(self.cfg.get("runs") or 0)   # 0 = 一直刷
        # 从这里开始进入「恢复进度选择 → 创建线程」，_ask_resume 会转事件循环，
        # 所以先占住运行状态，失败时在下面统一释放。
        self._run_active = True
        self._stop_requested = False
        worker = None
        try:
            start_done = self._ask_resume(target)
            self.progress.setMaximum(max(target, 1))
            self.progress.setValue(start_done)
            self.lbl_state.setText("启动中…")
            worker = BotWorker(self.cfg, self, start_done=start_done)
            self.worker = worker
            worker.sig_log.connect(self._queue_log)
            worker.sig_status.connect(lambda s, w=worker: self._on_worker_status(s, w))
            worker.sig_progress.connect(lambda cur, total, w=worker: self._on_progress(cur, total, w))
            worker.sig_done.connect(lambda summary, done, w=worker: self._on_done(summary, done, w))
            worker.start()
            self.btn_start.setEnabled(False)
            self.btn_pause.setEnabled(True)
            self.btn_pause.setText("暂停")
            self.btn_stop.setEnabled(True)
            self.append_log(f"===== 开始（{self.cb_mode.currentText()}）：{name} =====")
        except Exception as exc:
            # 没真正跑起来时别把按钮永久锁死，也不要留下「启动中」的假象。
            if worker is not None:
                worker.deleteLater()
            self.worker = None
            self._run_active = False
            self._stop_requested = False
            self.btn_start.setEnabled(True)
            self.btn_pause.setEnabled(False)
            self.btn_pause.setText("暂停")
            self.btn_stop.setEnabled(False)
            self.lbl_state.setText("启动失败")
            self.append_log(f">>> 启动失败：{exc}")
            DarkMsg.warn(self, "启动失败", f"没能开始刷本：\n{exc}")
            return False
        # 开始刷本后自动最小化，不挡着游戏窗口
        QTimer.singleShot(300, self.showMinimized)
        return True

    def _on_worker_status(self, text, worker=None):
        if worker is not None and worker is not getattr(self, "worker", None):
            return
        self.lbl_state.setText(text)
        self.statusBar().showMessage(text)

    def _on_progress(self, cur, total, worker=None):
        if worker is not None and worker is not getattr(self, "worker", None):
            return
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(cur)
        if cur > 0:
            self._save_progress(cur, total)

    def _on_done(self, summary, done, worker=None):
        if worker is not None and worker is not getattr(self, "worker", None):
            return
        # 先画完最后一批缓冲日志，再写结束行，保证界面顺序与线程发出顺序一致。
        self._flush_pending_logs()
        self._run_active = False
        self._stop_requested = False
        self.lbl_state.setText(summary)
        self.statusBar().showMessage(summary, 5000)
        self.append_log(f"===== {summary} =====")
        self.btn_start.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setText("暂停")
        self.btn_stop.setEnabled(False)
        self.progress.setValue(done)
        self._refresh_conn()

        target = getattr(self, "_run_target", None)
        if target is None:
            target = int(self.cfg.get("runs") or 0)
        if not target:
            # 一直刷：没有「跑满」这回事，清掉进度记录就完事
            if self.cfg.get("run_progress"):
                self.cfg["run_progress"] = {}
                config.save(self.cfg)
            self.append_log(">>> 一直刷结束，这轮一共刷了 %d 场" % done)
        elif done >= target:
            if self.cfg.get("run_progress"):
                self.cfg["run_progress"] = {}
                config.save(self.cfg)
                self.append_log(">>> 已跑满 %d 场，进度记录已清空" % target)
        else:
            self._save_progress(done, target, why=summary)
            self.append_log(">>> 已记下进度 %d/%d（%s），下次点「开始刷本」可以接着刷"
                            % (done, target, summary))

    def on_pause(self):
        """暂停/继续：暂停不会打断正在打的那一场，只在两轮之间生效"""
        if not (self.worker and self.worker.isRunning()):
            return
        if self.worker.is_paused():
            self.worker.request_resume()
            self.btn_pause.setText("暂停")
            self.append_log(">>> 已继续")
        else:
            self.worker.request_pause()
            self.btn_pause.setText("继续")
            self.append_log(">>> 已暂停：脚本立刻停手，这一场让游戏自己打完")
            self.lbl_state.setText("已停手（这一场会自己打完）")

    def on_stop(self):
        worker = getattr(self, "worker", None)
        if not (worker and worker.isRunning()):
            return False
        # 重复点停止不重复发请求；真正完成以 BotWorker 的 sig_done 为准。
        if getattr(self, "_stop_requested", False):
            self.statusBar().showMessage("已发出停止请求，正在等脚本收尾…", 3000)
            return False
        self._stop_requested = True
        self.lbl_state.setText("正在停止，等脚本收尾…")
        self.append_log(">>> 已发出停止请求，正在等脚本收尾…")
        self.btn_pause.setEnabled(False)
        self.btn_pause.setText("暂停")
        self.btn_stop.setEnabled(False)
        self.statusBar().showMessage("已发出停止请求，正在等脚本收尾…", 5000)
        worker.request_stop()
        return True

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            if not DarkMsg.confirm(self, "确认退出", "刷本还在运行，确定退出吗？"):
                event.ignore()
                return
            self.worker.request_stop()
            # 最多等 6 秒，超时就直接放弃（浏览器是独立进程，不会被带崩）
            if not self.worker.wait(6000):
                self.append_log(">>> 后台线程未在 6 秒内退出，强制结束")
                self.worker.terminate()
                self.worker.wait(2000)
        self._collect_cfg()
        config.save(self.cfg)
        probe = getattr(self, "_probe", None)
        if probe is not None and probe.isRunning():
            probe.wait(1500)
        event.accept()
