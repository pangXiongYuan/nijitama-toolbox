# -*- coding: utf-8 -*-
"""
worker.py —— 后台刷本线程

两种模式：
  oneclick 一条龙：自己启动浏览器 -> 进游戏 -> 刷本
  attach   普通：连接用户已经打开的游戏窗口（需要 --remote-debugging-port）

完成后：
  after=close  关掉浏览器
  after=keep   保留窗口（可以直接接着玩）

注意：
  - Playwright sync API 必须在本线程创建/使用
  - UI -> 线程：Queue（stop）；线程 -> UI：Qt Signal
  - keep 模式不调用 pw.stop()，并把对象存进全局，防止被回收导致浏览器退出
"""
import queue
import socket
import threading
import time
import traceback

from PySide6.QtCore import QThread, Signal

from playwright.sync_api import sync_playwright

import farmcore
import gamebot
import run_control
import weekdaylog
from gamebot import PROFILE, Game, attach, spawn_chrome, wait_port
from worker_browser import (BrowserConnectError, BrowserSession, SetupAbort,
                            _KEEP_BROWSERS as _KEEP)
from worker_tasks import BattleTasks

# _KEEP 是 worker_browser 的保活容器别名；保留这个名字给旧调用方。


def cdp_alive(port=9222) -> bool:
    s = socket.socket()
    s.settimeout(0.6)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


class ListWorker(QThread):
    """
    临时连接游戏，读取列表
      kind="weekday"  -> 曜日任務关卡（每天轮换）
      kind="chapters" -> 某个入口的章节（话）列表
      kind="stages"   -> 某入口、某话的战场列表
    """
    sig_done = Signal(list, str)   # cards, error

    def __init__(self, cfg: dict, kind="weekday", entry="junreki",
                 chapter=None, parent=None):
        super().__init__(parent)
        self.cfg = dict(cfg)
        self.kind = kind
        self.entry = entry
        self.chapter = dict(chapter or {})
        self._logfile = None

    def _log(self, msg: str):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        try:
            if self._logfile is None:
                import paths
                paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
                self._logfile = open(paths.DATA_DIR / "list_read.log", "a",
                                     encoding="utf-8")
            self._logfile.write(line + "\n")
            self._logfile.flush()
        except Exception:
            pass

    def run(self):
        port = int(self.cfg.get("cdp_port", 9222))
        pw = None
        is_wd = (self.kind == "weekday")
        try:
            self._log("=== 开始读取%s ===" % ("曜日任務" if is_wd else "净化巡历"))
            if not cdp_alive(port):
                self.sig_done.emit([], "没有可连接的游戏窗口。\n"
                                       "请先在【启动游戏】点「启动」并等游戏画面出来。")
                return

            pw = sync_playwright().start()
            browser, ctx, page = attach(pw, port)
            page.set_default_timeout(20000)
            self._log(f"已连接，当前页面: {page.url}")

            if gamebot.on_login_page(page):
                _st = gamebot.auto_login(page, *_acc(), log=self._log)
                if _st == "failed":
                    self.sig_done.emit([], "自动登录失败：账号或密码不对，请到【设置】里改。")
                    return
            g = Game(page, log=self._log)
            g.release_mouse()          # 清掉上一次可能残留的按下
            ok = g.boot(reuse=True)
            self._log(f"boot={ok} 当前界面={g.screen_label()}")
            if not ok:
                self.sig_done.emit([], "游戏未就绪（引擎没加载出来）")
                return

            # 逐级导航到关卡选择。先拍一眼界面快照：停在编队 / 入浴 / 报告书上
            # 也能一层层退出来，不用先回主页绕一圈（PROGRESS 坑 #30、#34）。
            self._log("当前界面：" + g.screen_label())
            if not g.ensure_stage_select(log=self._log):
                self._log(f"没走到选关，界面={g.screen_label()}")
                self.sig_done.emit([], f"停在非选关界面：{g.screen_label()}\n"
                                       "请先在游戏里点进主界面（有出陣按钮那页）")
                return
            self._log("已在选关：" + g.screen_label())

            if is_wd:
                self._log("已在关卡选择，进入曜日任務…")
                if not g.open_weekday():
                    self._log(f"进不了曜日任務列表，界面={g.screen_label()}")
                    self.sig_done.emit([], "没能进入曜日任務列表。\n"
                                           "请确认游戏里那个曜日任務图标是亮的（已解锁）。")
                    return
                kind = g.screen_kind()
                self._log(f"界面判定: {kind}")
                if kind != "weekday_list":
                    self._log(f"没进入曜日任務列表（判定为 {kind}）")
                    self.sig_done.emit([], f"没进入曜日任務列表（当前是 {kind}），请重试。")
                    return
                cards = []
                for i in range(10):
                    cards = g.weekday_cards()
                    if cards:
                        self._log(f"第 {i+1} 次读取到 {len(cards)} 个关卡（含滚动收集）")
                        break
                    page.wait_for_timeout(1000)
                out = [{"title": c["title"], "sub": c.get("sub", ""),
                        "idx": c.get("idx", i)} for i, c in enumerate(cards)]
                rec = weekdaylog.record(out)
                if rec:
                    self._log("曜日留档：" + weekdaylog.describe(rec))
            elif self.kind == "chapters":
                name = gamebot.ENTRY_NAME.get(self.entry, self.entry)
                self._log(f"读取「{name}」的章节列表…")
                out = g.read_chapters(self.entry)
                if not out:
                    self.sig_done.emit([], f"没读到「{name}」的章节。当前界面：{g.screen_label()}")
                    return
            else:
                name = gamebot.ENTRY_NAME.get(self.entry, self.entry)
                ctitle = self.chapter.get("title", "")
                self._log(f"读取「{name} / {ctitle}」的战场列表…")
                out = g.read_stages(self.entry, ctitle, self.chapter.get("sub", ""))
                if not out:
                    self.sig_done.emit([], f"「{ctitle}」里没读到关卡。\n"
                                           f"当前界面：{g.screen_label()}")
                    return

            self._log("读到的前几条：")
            for c in out[:6]:
                self._log(f"   {c['title']} / {c['sub']}")
            self._log(f"完成，共 {len(out)} 条")
            self.sig_done.emit(out, "")
        except Exception as e:
            self._log(f"异常: {e}")
            self.sig_done.emit([], f"{e}")
        finally:
            try:
                if pw is not None:
                    pw.stop()
            except Exception:
                pass
            try:
                if self._logfile:
                    self._logfile.close()
            except Exception:
                pass


class HomeWorker(QThread):
    """
    把游戏带回主界面。
    切换模式/副本类型后必须做这一步：如果游戏停在编队、报告书、
    章末界面，直接开始刷本会定位失败。
    """
    sig_done = Signal(bool, str)   # ok, message

    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.cfg = dict(cfg)

    def run(self):
        port = int(self.cfg.get("cdp_port", 9222))
        pw = None
        try:
            if not cdp_alive(port):
                self.sig_done.emit(False, "没有连接的游戏窗口")
                return
            pw = sync_playwright().start()
            browser, ctx, page = attach(pw, port)
            page.set_default_timeout(20000)
            g = Game(page, log=lambda m: None)
            g.release_mouse()          # 清掉上一次可能残留的按下
            if not g.boot(reuse=True):
                self.sig_done.emit(False, "游戏未就绪")
                return
            ok = g.to_home(timeout=120)
            self.sig_done.emit(ok, "已回到主界面" if ok else f"当前：{g.screen_label()}")
        except Exception as e:
            self.sig_done.emit(False, str(e))
        finally:
            try:
                if pw is not None:
                    pw.stop()
            except Exception:
                pass


def _acc():
    """读加密保存的账号密码；没存过就是空字符串"""
    try:
        import account
        return account.load()
    except Exception:
        return "", ""


class BotWorker(QThread):
    sig_log = Signal(str)
    sig_status = Signal(str)
    sig_done = Signal(str, int)
    sig_progress = Signal(int, int)

    def __init__(self, cfg: dict, parent=None, start_done=0):
        super().__init__(parent)
        self.cfg = dict(cfg)
        self._start_done = int(start_done or 0)   # 从上次进度接着刷
        self._cmds = queue.Queue()
        self._stop = False
        self._pause = threading.Event()
        self.g = None
        self._session = None
        self._mode = "attach"
        self._reloaded = False      # 鼠标点不动时只能重载自救一次，防止来回重载

    # ---------- 外部接口 ----------
    def request_stop(self):
        self._stop = True
        self._pause.clear()          # 停止优先，顺手把暂停解除
        try:
            self._cmds.put_nowait("stop")
        except Exception:
            pass

    def request_pause(self):
        """打完当前这一场后停在选关界面，不再开下一轮"""
        self._pause.set()

    def request_resume(self):
        self._pause.clear()

    def is_paused(self) -> bool:
        return self._pause.is_set()

    def _stopped(self) -> bool:
        return self._stop

    def _wait_if_paused(self):
        """暂停时挂起：不占 CPU，也不碰游戏"""
        if not self._pause.is_set():
            return
        self.sig_status.emit("已暂停（点「继续」接着刷）")
        self.sig_log.emit(">>> 已暂停，脚本停手；点「继续」接着刷")
        while self._pause.is_set() and not self._stop:
            time.sleep(0.2)
        if not self._stop:
            self.sig_status.emit("继续刷本")
            self.sig_log.emit(">>> 已继续")

    def _sleep_between(self, seconds: float):
        """轮间隔；中途点暂停就挂住，点停止立刻退出"""
        end = time.time() + max(seconds, 0.0)
        while not self._stop and time.time() < end:
            if self._pause.is_set():
                self._wait_if_paused()
                return
            time.sleep(0.1)

    def _acc(self):
        return _acc()

    def _set_game(self, g):
        self.g = g

    # ---------- 线程体 ----------
    def _connect(self):
        """在工作线程内连上浏览器；停止发生在连接途中也要收尾。"""
        self._session = BrowserSession(
            self.cfg, log=self.sig_log.emit, status=self.sig_status.emit)
        try:
            return self._session.open(mode=self._mode, stop_check=self._stopped)
        except BrowserConnectError as e:
            self.sig_done.emit(str(e), 0)
            raise SetupAbort()

    def _finish(self, keep):
        """释放本次任务的资源；保留浏览器时把它整组引用留在保活容器。"""
        session = self._session
        if session is None:
            return
        try:
            session.dispose(keep=keep)
        except Exception:
            pass


    # ---------- 线程体 ----------
    def run(self):
        self._task = BattleTasks(self)
        try:
            self._task.execute()
        except run_control.StopRequested:
            # 任务边界兜底：正常时任务自己已收尾。
            self._task._stopped_finish(self._start_done, self.cfg)
            self._finish(keep=True)
        finally:
            self._task = None
