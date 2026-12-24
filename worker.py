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
import weekdaylog
from gamebot import PROFILE, Game, attach, spawn_chrome, wait_port

_KEEP = []  # 保活容器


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

    # ---------- 线程体 ----------
    def run(self):
        cfg = self.cfg
        log = self.sig_log.emit
        status = self.sig_status.emit

        done = self._start_done
        fails = 0
        target = int(cfg.get("runs", 5))
        interval = float(cfg.get("interval", 2.0))
        entry = cfg.get("entry", cfg.get("stage_type", "junreki"))
        entry = "weekday" if entry == "weekday" else entry
        chapter = cfg.get("chapter") or {}
        stages = cfg.get("stages") or []
        # 曜日留档要记「游戏里今天实际有哪几关」，得等连上游戏、真的进了曜日列表再记，
        # 不能拿这里 config 里勾好的 stages 顶替（那可能只是全天的一小部分）。
        # 一条龙先不开放（界面上只有「普通」）。这里再兜一道：老配置里存着 oneclick 的，
        # 也照样按普通模式走。以后要恢复，把下面这行删掉就行，启动浏览器那套逻辑都还在。
        mode = "attach"
        after = cfg.get("after", "keep")

        pw = None
        browser = None
        ctx = None
        keep = False

        try:
            pw = sync_playwright().start()
            port = int(cfg.get("cdp_port", 9222))

            if mode == "attach":
                status("连接已打开的游戏窗口…")
                if not cdp_alive(port):
                    self.sig_done.emit(
                        f"连不上游戏窗口（端口 {port}）。请先点【启动游戏】，"
                        f"等画面出来后点【开始刷本】", 0)
                    return
                browser, ctx, page = attach(pw, port)
                log("已连接到现有游戏窗口")
            else:
                # 一条龙：浏览器由本程序「独立启动」，之后用 CDP 接管。
                # 这样即使关掉工具箱，浏览器也不会跟着被关闭。
                if cdp_alive(port):
                    log("检测到已有游戏窗口，直接连接")
                    browser, ctx, page = attach(pw, port)
                else:
                    status("启动浏览器…")
                    headless = bool(cfg.get("headless", False))
                    # 无头模式强制静音
                    mute = headless or not bool(cfg.get("sound", True))
                    _browser = str(cfg.get("browser") or "edge")
                    spawn_chrome(profile_dir=None, port=port,
                                 browser=_browser,
                                 custom_path=str(cfg.get("browser_path") or ""),
                                 width=int(cfg.get("width", 1024)),
                                 height=int(cfg.get("height", 600)),
                                 maximized=bool(cfg.get("maximized", False)),
                                 headless=headless, mute=mute,
                                 gpu_mode=str(cfg.get("gpu_mode", "auto")))
                    if not wait_port(port, 45):
                        self.sig_done.emit("浏览器启动超时（调试端口未就绪）", 0)
                        return
                    log("浏览器已启动（独立进程）")
                    browser, ctx, page = attach(pw, port)

            page.set_default_timeout(20000)
            g = Game(page, log=log)
            self.g = g
            g.release_mouse()          # 清掉上一次可能残留的按下

            # 未登录就先试一下自动登录（设置页里存了账号才走这条）
            if gamebot.on_login_page(page):
                _st = gamebot.auto_login(page, *_acc(), log=log,
                                         stop_check=self._stopped)
                if _st == "failed":
                    self.sig_done.emit(
                        "自动登录失败：账号或密码不对。请到【设置】里改一下，"
                        "或者手动在浏览器窗口里登录一次。", 0)
                    return

            # 未登录检测：直接给友好提示，不要干等 2 分钟
            if "/login" in (page.url or "").lower():
                self.sig_done.emit(
                    "还没登录：请点【启动游戏】，在弹出的窗口里输入账号密码登录一次。"
                    "（登录状态会保存在程序目录，以后不用再登）", 0)
                return

            if self._stopped():
                self.sig_done.emit("已停止", 0)
                return

            status("加载游戏…")
            if not g.boot(reuse=(mode == "attach")):
                if "/login" in (page.url or "").lower():
                    self.sig_done.emit(
                        "还没登录：请点【启动游戏】登录一次后再试", 0)
                else:
                    self.sig_done.emit("启动失败：引擎未就绪", 0)
                return
            if self._stopped():
                self.sig_done.emit("已停止", 0)
                return

            # 点「开始刷本」这一下：先看清现在停在哪个界面，再决定下一步做什么。
            # 以前只问一句「在不在 StageSelect」，人停在编队 / 入浴 / 报告书 / 公告上
            # 就一股脑走 to_home，而 to_home 碰到不认识的子界面会去等一个不存在的
            # 「開始」按钮，白等 80 秒才失败（PROGRESS 坑 #30、#34）。
            status("检查当前界面…")
            if not g.ensure_stage_select(log=log, stop_check=self._stopped):
                self.sig_done.emit(f"没走到选关界面：{g.screen_label()}", 0)
                return
            log("  已到选关：" + g.screen_label())
            if not stages:
                self.sig_done.emit("还没选关卡。先在刷本页选「话」和关卡（可以勾多关，"
                                   "按列表顺序轮着刷）", 0)
                return

            ctitle = chapter.get("title", "")
            csub = chapter.get("sub", "")
            if entry == "weekday":
                if not g.open_weekday(stop_check=self._stopped):
                    self.sig_done.emit(
                        "没能进入曜日任務列表。\n"
                        "请确认游戏里那个曜日任務图标是亮的（已解锁）。", 0)
                    return
                # 留档记全天实际名单，不是只勾了要刷的那几关。
                # 以前直接拿 config 的 stages 去记，勾 4 关就只留 4 关。
                cards = []
                if not self._stopped():
                    try:
                        cards = g.weekday_cards()
                    except Exception:
                        cards = []
                if cards:
                    try:
                        rec = weekdaylog.record(
                            [{"title": c["title"], "sub": c.get("sub", "")}
                             for c in cards])
                        if rec:
                            log("曜日留档：" + weekdaylog.describe(rec))
                    except Exception:
                        pass
                # 列表如果是池子填的（source=pool），先跟游戏里的实际名单核一遍：
                # 池子的名字可能被汉化改写、顺序也可能不一样，直接照着点容易点错关。
                wsrc = ((cfg.get("entries") or {}).get("weekday") or {}).get("source")
                if wsrc == "pool" and not self._stopped():
                    status("核对曜日名单…")
                    if cards:
                        # 只把勾过的关卡换成游戏里的实际条目（名字 + 卡片位置 idx），
                        # 别把游戏里的全部关卡塞进计划——那会把「只勾 1 关」变成「全刷一遍」。
                        by_key, by_title = {}, {}
                        for i, c in enumerate(cards):
                            by_key.setdefault((c.get("title"), c.get("sub", "")), (i, c))
                            by_title.setdefault(c.get("title"), (i, c))
                        new_stages, miss = [], []
                        for s in stages:
                            hit = by_key.get((s.get("title"), s.get("sub", "")))
                            if hit is None:
                                hit = by_title.get(s.get("title"))
                            if hit is None:
                                miss.append(s.get("title", ""))
                                new_stages.append(s)      # 对不上就照原样，不改用户的计划
                                continue
                            i, c = hit
                            new_stages.append({"title": c["title"],
                                               "sub": c.get("sub", ""),
                                               "times": s.get("times", 1),
                                               "idx": c.get("idx", i)})
                        stages = new_stages
                        if miss:
                            log("这几关游戏里没对上，照原样点：" + "、".join(miss))
                            log("已按游戏里的实际名单核对计划：%d 关（%d 关没对上）"
                                % (len(stages), len(miss)))
                        else:
                            log("已按游戏里的实际名单核对计划：%d 关都在" % len(stages))
                    else:
                        log("游戏里没读到曜日名单，先用池子的 %d 关" % len(stages))
            else:
                if not g.to_battle_list(entry=entry, chapter_title=ctitle,
                                        chapter_sub=csub, stop_check=self._stopped):
                    self.sig_done.emit(f"未进入战场列表：{g.screen_label()}", 0)
                    return

            # 把「每关刷几次」摊平成一条顺序队列：A×3 B×2 → A A A B B
            plan = []
            for _s in stages:
                _t = max(1, int(_s.get("times", 1) or 1))
                plan.extend([_s] * _t)
            if not plan:
                self.sig_done.emit("刷本计划是空的", 0)
                return
            log("  计划：" + " → ".join(
                f"{s.get('title', '')}×{max(1, int(s.get('times', 1) or 1))}"
                for s in stages))

            status("开始刷本")
            while (target == 0 or done < target) and not self._stopped():
                self._wait_if_paused()
                if self._stopped():
                    break
                self.sig_progress.emit(done, target if target else done + 1)

                if not farmcore.ensure_battle_list(g, log, entry, chapter,
                                                   stop_check=self._stopped):
                    if self._stopped():
                        break
                    status("重新导航…")
                    if not g.to_stage_select(stop_check=self._stopped):
                        self.sig_done.emit("重新导航失败", done)
                        return
                    if entry == "weekday":
                        g.open_weekday(stop_check=self._stopped)
                    elif not g.to_battle_list(entry=entry, chapter_title=ctitle,
                                              chapter_sub=csub, stop_check=self._stopped):
                        self.sig_done.emit("重新导航失败", done)
                        return

                stage = plan[done % len(plan)]
                if len(plan) > 1:
                    _t = max(1, int(stage.get("times", 1) or 1))
                    log("  本轮目标：%s / %s%s" % (
                        stage.get("title", ""), stage.get("sub", ""),
                        "（这一关刷 %d 次）" % _t if _t > 1 else ""))
                status(f"第 {done + 1} 轮" + (f"/{target}" if target else ""))
                st = farmcore.run_once(g, done + 1, stage, log,
                                       stop_check=self._stopped,
                                       entry=entry,
                                       pause_check=self.is_paused)

                if st == "ok":
                    done += 1
                    fails = 0
                    log(f"  [{done}] ✓ 完成，累计 {done} 轮")
                    self.sig_progress.emit(done, target if target else done)
                elif st == "stopped":
                    break
                elif st == "paused":
                    # 已经停手了：这一场交给游戏自己打完，停在结算界面等恢复
                    self._wait_if_paused()
                    if self._stopped():
                        break
                    self.sig_status.emit("恢复中…")
                    if not g.settle_to_list(entry=entry, chapter_title=ctitle, chapter_sub=csub,
                                            stop_check=self._stopped):
                        self.sig_done.emit("恢复失败，已停止", done)
                        return
                    continue
                elif st == "tamamori":
                    if not cfg.get("tamamori_auto", True):
                        self.sig_done.emit(
                            "魂守数量不足，出不了阵（自动换魂守关着）。\n"
                            "去编队界面把魂守补上再来。", done)
                        return
                    log("  ⚠ 魂守数量不足，自动换魂守")
                    status("换魂守…")
                    if not g.equip_tamamori(
                            allow_all=True,
                            order=cfg.get("tamamori_order", "count"),
                            kind_order=cfg.get("tamamori_kind_order") or ("small", "mid")):
                        self.sig_done.emit(
                            "魂守数量不足，自动换魂守没成功。\n"
                            "可能是真没货，也可能没点中——往日志里找「挑了」和「逐个装了」"
                            "那几行看它停在哪一步。", done)
                        return
                    log("  ✓ 魂守装好了，重试出阵")
                    continue
                elif st == "wounded":
                    if not cfg.get("bath_auto", True):
                        self.sig_done.emit(
                            "出阵条件不满足：队伍里有角色负伤，且没开「自动入浴」。\n"
                            "先去游戏里治疗，治好了再点「开始刷本」。", done)
                        return
                    log("  ⚠ 有人负伤，自动放进浴槽")
                    status("放伤员进浴槽…")
                    put = g.bath_heal(
                        accel_after_min=int(cfg.get("bath_accel_after", 5) or 0),
                        accel_max=int(cfg.get("bath_accel_max", 3) or 3),
                        stop_check=self._stopped)
                    if put == -1:
                        self.sig_done.emit(
                            "负伤，但没能走到入浴界面（多半卡在编队这类界面退不出来）。\n"
                            "日志里搜「退不出来」看卡在哪一步，处理完再点「开始刷本」。", done)
                        return
                    if put == -2:
                        self.sig_done.emit(
                            "负伤，浴槽有空位，但没能把人放进去（选人那一步没成功）。\n"
                            "日志里搜「列表里没有」看详情，处理完再点「开始刷本」。", done)
                        return
                    if put == 0:
                        # 四个槽全占着。以前直接停手，人得自己回来点一次；
                        # 现在在这儿等，哪个槽先空出来就放哪个，然后照常等恢复。
                        log("  ⚠ 四个浴槽都占着（或还没解锁），等空出来…")
                        status("等浴槽空出来…")
                        _acc = int(cfg.get("bath_accel_after", 5) or 0)
                        _amax = int(cfg.get("bath_accel_max", 3) or 3)
                        for _round in range(3):
                            if not g.bath_wait_free_slot(
                                    stop_check=self._stopped, timeout=6 * 3600,
                                    accel_after_min=_acc):
                                if self._stopped():
                                    self.sig_done.emit("已停止", done)
                                else:
                                    self.sig_done.emit(
                                        "等了 6 小时还是没空浴槽，先停手。"
                                        "去游戏里看看是不是都在泡、或者槽还没解锁。", done)
                                return
                            put = g.bath_heal(accel_after_min=_acc,
                                              accel_max=_amax,
                                              stop_check=self._stopped)
                            if put != 0:
                                break
                            log("  ⚠ 刚空出来又没放进去，再等一轮")
                        if put == 0:
                            self.sig_done.emit("等到了空槽还是没放进人，先停手", done)
                            return
                        if put < 0:
                            self.sig_done.emit(
                                "浴槽有空位，但没能把人放进去（选人那一步没成功）。\n"
                                "日志里搜「列表里没有」看详情。", done)
                            return
                    log(f"  放进浴槽 {put} 个，等恢复…")
                    status("等浴槽恢复…")
                    if not g.bath_wait_done(
                            stop_check=self._stopped, timeout=6 * 3600,
                            accel_after_min=int(cfg.get("bath_accel_after", 5) or 0)):
                        self.sig_done.emit("等浴槽恢复时被停止（或超时 6 小时）", done)
                        return
                    log("  ✓ 伤势恢复了，接着刷")
                    # 泡完人还站在 Bath 界面。后面那套流程是「从主页点出陣」，
                    # 在这儿一个按钮都找不到——真机 23:38 连点 4 次「可点=False」，
                    # 被判成卡死重载，白丢 70 秒。先回主页再接着刷。
                    status("回主页…")
                    g._battle_list_of = None
                    g._chapter_list_of = None
                    if not g.to_home(stop_check=self._stopped):
                        self.sig_done.emit(
                            "伤势好了，但从入浴界面回不到主页，先停手", done)
                        return
                    continue
                elif st == "shortage":
                    self.sig_done.emit("道具/资源不足，已停止", done)
                    return
                elif st == "retry":
                    continue
                elif st == "no_cards":
                    msg = ("这一话里没有可打的战场（剧情还没推过去？）"
                           if entry != "weekday"
                           else "曜日任務列表是空的（今天的关卡还没读取？）")
                    fails += 1
                    # 列表可能在切换途中还没实例化出来，先重建一次再下结论
                    if fails >= 2:
                        log(f"  ✗ {msg}")
                        self.sig_done.emit(msg, done)
                        return
                    log(f"  ! 列表里没卡片，重建一次确认（{msg}）")
                    if self._stopped():
                        break
                    if not g.settle_to_list(force_refresh=True, entry=entry, chapter_title=ctitle, chapter_sub=csub,
                                            stop_check=self._stopped):
                        self.sig_done.emit("恢复失败，已停止", done)
                        return
                elif st == "click_dead":
                    # 列表里有卡片，但点了进不去：先分清是画面停了还是输入卡死
                    alive = g.frame_alive()
                    if alive is False:
                        log("  ✗ 游戏画面不走了（窗口被最小化或被完全挡住），点不动")
                        self.sig_done.emit(
                            "游戏画面停住了：把游戏窗口露出来（别最小化）再点开始", done)
                        return
                    fails += 1
                    log(f"  ✗ 点了没反应（连续 {fails} 次）")
                    if fails >= 4:
                        self.sig_done.emit("连续失败过多，已停止", done)
                        return
                    if fails >= 2 and not self._reloaded:
                        self._reloaded = True
                        log("  鼠标点击像是卡住了，重载页面自救一次…")
                        if not g.reload_and_home():
                            log("  重载后回不到主页面（登录状态可能失效了）")
                            self.sig_done.emit(
                                "重载页面后进不了游戏，请在浏览器窗口里重新登录一次再开", done)
                            return
                        log("  重载成功，重新进关卡列表")
                        fails = 0
                        continue
                    if self._stopped():
                        break
                    if not g.settle_to_list(force_refresh=True, entry=entry, chapter_title=ctitle, chapter_sub=csub,
                                            stop_check=self._stopped):
                        self.sig_done.emit("恢复失败，已停止", done)
                        return
                else:
                    fails += 1
                    log(f"  ✗ 失败（连续 {fails} 次）")
                    if fails >= 4:
                        self.sig_done.emit("连续失败过多，已停止", done)
                        return
                    if self._stopped():
                        break
                    if not g.settle_to_list(force_refresh=True, entry=entry, chapter_title=ctitle, chapter_sub=csub,
                                            stop_check=self._stopped):
                        self.sig_done.emit("恢复失败，已停止", done)
                        return

                self._sleep_between(interval)

            # ---------- 收尾 ----------
            if self._stop:
                # 手动停止：游戏里那场战斗会自己打完，不要在这里干等
                log("已停止。游戏内正在进行的战斗会自己打完，脚本不再操作")
                if after == "close":
                    try:
                        if browser is not None:
                            browser.close()
                    except Exception:
                        pass
                else:
                    keep = True
                self.sig_done.emit("已停止", done)
                return

            # 正常结束：不主动回主页（这一步容易卡住，直接去掉）
            log(f"刷本结束，游戏停在：{g.screen_label()}")

            if after == "close":
                status("关闭游戏窗口…")
                log("按设置关闭游戏窗口")
                try:
                    if browser is not None:
                        browser.close()
                    elif ctx is not None:
                        ctx.close()
                except Exception as e:
                    log(f"关闭浏览器时出错：{e}")
            else:
                keep = True
                status("已保留游戏窗口")
                log("按设置保留游戏窗口，可以直接接着玩")

            self.sig_done.emit("已停止" if self._stop else f"完成 {done} 轮", done)

        except Exception as e:
            log(f"异常：{e}")
            log(traceback.format_exc(limit=3))
            self.sig_done.emit(f"出错：{e}", done)
        finally:
            try:
                if self.g is not None:
                    self.g.release_mouse()   # 别把「按下」留给下一次
            except Exception:
                pass
            if keep:
                _KEEP.append((pw, browser, ctx))
            elif pw is not None:
                try:
                    pw.stop()
                except Exception:
                    pass
