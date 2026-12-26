"""从 Game 精准拆出的 NavMixin；点击、按键、JS、跳转和等待统一经 CoreMixin 取消检查。"""

import time
import re

import run_control
from gamebot import *
from gamebot import _norm_text, _sub_features


class NavMixin:

    def ensure_stage_select(self, log=None, stop_check=None, tries=4):
        """
        不管现在停在哪个界面，都想办法走到「选关」里。

        每轮先拍快照、按界面决定动作；认不出来就先退一层再拍，连退几轮还不行
        才走 to_home 兜底重载。以前是「在不在 StageSelect → 不在就 to_home」，
        停在编队/入浴/报告书上时 to_home 会去等一个不存在的「開始」按钮。
        返回 True = 已经站在选关里（层不定，上层再去进对应的入口/话）。
        """
        def say(m):
            if log is not None:
                log(m)

        def stopped():
            self.checkpoint(stop_check)
            return False

        for _ in range(max(1, int(tries))):
            if stopped():
                return False
            snap = self.snapshot()
            say("  当前界面：" + self.screen_label(snap))
            scr = snap.get("screen")

            if snap.get("blocked"):
                say("  有提示框挡着，先关掉")
                self._dismiss_hint()
                continue

            if scr == "stage":
                return True

            if scr in ("home", "title"):
                if self.to_home(stop_check=stop_check) and                         self.to_stage_select(stop_check=stop_check):
                    return True
                continue

            if scr == "battle":
                # 游戏里那场没打完，脚本只能等（战斗中不能中断）
                say("  战斗还在进行，等它打完…")
                t0 = time.time()
                while time.time() - t0 < 900:
                    if stopped():
                        return False
                    if self.js("()=>__gt.reportReady()"):
                        break
                    self.wait_ms(3000)
                continue

            if scr in ("result", "chapter_end"):
                say("  停在%s，先处理掉" % self.SCREEN_CN.get(scr, scr))
                if self.to_home(stop_check=stop_check) or self.ui_active("StageSelect"):
                    if self.to_stage_select(stop_check=stop_check):
                        return True
                continue

            # team / select / bath / loading / unknown：退一层再看
            say("  从「%s」退一层" % self.SCREEN_CN.get(scr, scr))
            res = self.press("scene/Canvas/UI/DownBack/BackBtn")
            if not (isinstance(res, dict) and res.get("ok")):
                self.press("scene/Canvas/UI/StageSelect/backBtn")
            self.wait_ms(1500)
            if scr in ("loading", "unknown") and self.ui_active("StageSelect"):
                return True

        if stopped():
            return False
        say("  退不出来，走回主页兜底")
        return bool(self.to_home(stop_check=stop_check)
                    and self.to_stage_select(stop_check=stop_check))
    def boot(self, timeout=240, reuse=False):
        """
        等引擎 + 穿门到 Top。
        reuse=True 时，如果当前页面已经在游戏里就不重新导航（普通模式用，
        避免把用户已经打开的页面刷掉）。
        """
        self._battle_list_of = None      # 页面一旦重来，之前的战场列表结论就作废
        self._chapter_list_of = None
        if not (reuse and "tamacolle" in (self.page.url or "")):
            self.goto(SWITCH, wait_until="domcontentloaded", timeout=90000)
        for _ in range(120):
            try:
                if self.js("!!(window.cc && cc.director && cc.director.getScene())"):
                    break
            except Exception:
                pass
            self.wait_ms(1000)
        self.js(JS_LIB)
        if not self.js("typeof __gt !== 'undefined'"):
            self.log("      !! JS 辅助库没注入成功（__gt 不存在），导航和点击都会失灵")
            return False

        # 普通模式/读取关卡时，可能已经停在主界面或关卡列表，
        # 这时不该再等「标题画面」。
        # 注意：只看“有没有任意 UI 层”是不够的（新闻层常驻），
        # 必须确认真的是游戏里的某个界面；否则重载页面自救。
        if reuse:
            known = ("Top", "Home", "StageSelect", "Team", "Battle",
                     "Result", "ResultGamen", "Garden", "Syouen")
            try:
                sc = self.screens() or []
                # 除了「新闻/公告」这些常驻层，只要还有别的界面就算在游戏里。
                # 以前只认上面几个名字，一旦玩家进了商店/澡堂/远征之类，
                # 这里就以为「不在游戏里」→ page.goto 重载，看着像游戏反复重启。
                in_game = any(not str(s).lower().startswith("news") for s in sc)
                if any(k in sc for k in known) or in_game:
                    self.log(f"    已在游戏内({sc})，跳过标题等待")
                    return True
                # 界面还没出来可能只是加载慢，先等一会儿再决定要不要重载
                for _ in range(15):
                    self.wait_ms(1000)
                    sc = self.screens() or []
                    if any(not str(s).lower().startswith("news") for s in sc):
                        self.log(f"    界面已就绪({sc})，跳过标题等待")
                        return True
                # 再宽限 5 秒：整场景刚建好、层还没激活的时候急着重载反而更慢
                for _ in range(5):
                    self.wait_ms(1000)
                    _s = self.snapshot()
                    if _s.get("screen") not in ("unknown", "loading"):
                        self.log("    界面终于出来了（%s），跳过标题等待" % self.screen_label(_s))
                        return True
                self.log(f"    当前没有可用界面{sc}（{self.screen_label()}），重新加载游戏")
                self.goto(SWITCH, wait_until="domcontentloaded", timeout=90000)
                for _ in range(120):
                    try:
                        if self.js("!!(window.cc && cc.director && cc.director.getScene())"):
                            break
                    except Exception:
                        pass
                    self.wait_ms(1000)
                self.js(JS_LIB)
            except Exception as e:
                self.log(f"    复用检查失败: {e}")

        # 周期性点击穿门，直到 Top 激活
        t0 = time.time()
        last = 0
        while time.time() - t0 < timeout:
            if self.ui_active("Top"):
                self.log(f"    Top 就绪 ({time.time()-t0:.0f}s)")
                return True
            if time.time() - last > 6:
                # 先试着关掉挡路的面板（编成/通知/确认框）
                closed = False
                try:
                    hit = self.js("(t)=>__gt.findLabelXY(t)",
                                  ["閉じる", "とじる", "OK", "確認", "キャンセル", "×"])
                    if hit and hit.get("xy"):
                        self.log(f"    关闭遮挡面板「{hit.get('text')}」")
                        self.mouse_click(hit["xy"][0], hit["xy"][1])
                        self.wait_ms(1500)
                        closed = True
                except Exception:
                    pass
                if not closed:
                    self.tap_center()
                last = time.time()
            self.wait_ms(1000)
        self.log(f"    boot 超时，当前界面={self.screens()}")
        return False

    def to_home(self, timeout=90, stop_check=None):
        """
        Top -> Home。
        开场链（新闻/登录奖励/教程）用「边催边查」的方式推进，
        不做固定长睡眠，比原来的固定 20 秒等待快很多。

        1.9.1：加 stop_check。入浴流程里 to_home 会连跑好几次长等待，
        以前谁都没查停止标志，按了停止还要再转半分钟才收手。
        """
        def stopped():
            self.checkpoint(stop_check)
            return False

        if self.ui_active("Home"):
            return True

        # 先看一眼现在停在哪。认不出来就先退一层，别直接转去等「開始」按钮——
        # 停在商店 / 远征 / 公告这类没登记的界面上，那一步会白等 80 秒（坑 #34）。
        snap = self.snapshot()
        if snap.get("screen") in ("unknown", "loading"):
            if not snap.get("raw"):
                self.wait_ms(1500)
            snap = self.snapshot()
            if snap.get("screen") in ("unknown", "loading"):
                self.log("    界面认不出来（%s），先按一次返回" % self.screen_label(snap))
                self.press("scene/Canvas/UI/DownBack/BackBtn")
                self.wait_ms(1500)

        # 通用确认框是全屏遮罩，它在的时候游戏里所有按钮的 handler 都会被短路
        # （TeamReturnBtn / ChapterBackBtn 都是这个毛病：调到、没反应）。先关掉它。
        if self.info_open() or self.confirm_open():
            self.log("    有提示框挡着，先关掉")
            self._dismiss_hint()

        # 停在任务报告书 / 章末界面时，先处理掉再回主页
        try:
            # 如果战斗还在进行，只能等它打完（脚本无法中断游戏内战斗）
            if self.ui_active("Battle") and not self.js("()=>__gt.reportReady()"):
                self.log("    战斗进行中，等它结束…")
                t0w = time.time()
                while time.time() - t0w < 300:
                    if stopped():
                        return False
                    if self.js("()=>__gt.reportReady()") or self.ui_active("chapterEnd"):
                        break
                    self.wait_ms(5000)

            if self.js("()=>__gt.reportReady()"):
                self.log("    停在任务报告书，先点承認")
                self.press_approval()
                self.wait_ms(3000)
            if self.ui_active("chapterEnd"):
                self.log("    停在章末界面，选择继续")
                self.choose_stay()
                self.wait_ms(2000)
        except Exception:
            pass
        if self.ui_active("Home"):
            return True
        if self.ui_active("Team"):
            # 负伤/资源不足停手时经常停在编队界面。这里不认的话会去等「開始」按钮，
            # 那按钮在编队界面根本不存在，白等 80 秒还失败两次。
            # 1.9.1：真机实测 press 只调 handler，编队界面的返回按钮不吃这套
            # （2026-12-10 连按 12 次都没退出来），所以补 tap_button 兜底。
            self.log("    当前在编队界面，先退回上一页")
            # 先补一次「抬起」：万一之前那次拖拽/点击的 up 丢了，
            # 游戏会一直认为有手指按着，后面按什么都没反应
            try:
                self.release_mouse()
            except Exception:
                pass
            exited = False
            for how, act in (
                # 1.9.3：游戏自己的「从编队回章节」。源码是干净的单句
                #   changeGamen.Change(Gamen.X)
                # 不像 returnBtn 那样外面套着一层 GV 状态短路，所以放第一档。
                ("returnchapter", lambda: self.call("TeamGamen", "ReturnToChapter")),
                ("tap", lambda: self.tap_button("scene/Canvas/UI/Team/returnBtn")),
                ("click", lambda: self.click("scene/Canvas/UI/Team/returnBtn", "编队返回")),
                ("press", lambda: self.press("scene/Canvas/UI/Team/returnBtn")),
                ("back", lambda: self.tap_button("scene/Canvas/UI/DownBack/BackBtn")),
            ):
                try:
                    act()
                except Exception as e:
                    self.log(f"    编队返回（{how}）抛异常: {e}")
                for _ in range(8):
                    self.wait_ms(500)
                    if stopped():
                        return False
                    if not self.ui_active("Team"):
                        exited = True
                        break
                if exited:
                    self.log(f"    编队界面退出了（{how}）")
                    break
            if not exited:
                # 2026-12-10 真机抓到的真相：四档都能「调到」，但界面不动。
                # 把 Buttons.TeamReturnBtn 的源码 dump 出来看，它开头是一个 && 短路：
                #   先查一个 GV 状态，条件不成立就整句跳过，连 SE 都不播。
                # 也就是说按钮没坏、handler 也进去了，是游戏内部状态把返回挡掉了——
                # 和第四节第 11 条那种「输入卡死」一个表现：画面正常、按钮正常、就是没反应。
                # 这种只能重载页面把输入/界面状态整个重置。
                self.log(f"    ⚠ 五档都按不动（含 ReturnToChapter），界面={self.screen_label()}")
                now = time.time()
                if now - self._home_reload_at < 60:
                    self.log("    一分钟内刚重载过，不重复重载，先停手")
                    return False
                self._home_reload_at = now
                self.log("    改重载页面自救（最后一档，别的基本都试过了）")
                return self.reload_and_home(stop_check=stop_check)
            if self.ui_active("Home"):
                return True

        # 入浴 / 选人 / 商店这类子界面：点全局返回键回主页。
        # 不做这一步的话会掉进下面的「等開始按钮」循环，白等 80 秒。
        for _ in range(4):
            if self.ui_active("Home"):
                return True
            if not self.ui_active("DownBack"):
                break
            self.log("    当前在子界面，按返回键回主页")
            self.tap_button("scene/Canvas/UI/DownBack/BackBtn")
            for _ in range(12):
                self.wait_ms(500)
                if stopped():
                    return False
                if self.confirm_open():
                    self._confirm_click("ok")
                if self.ui_active("Home"):
                    return True
        if self.ui_active("Home"):
            return True

        if self.ui_active("StageSelect"):
            self.log("    当前在关卡界面，先返回主页面")
            # 从「戦場列表」回主页要连按多次（列表→章节→选关→主页）
            for attempt in range(1, 4):
                if self.ui_active("Home"):
                    return True
                if not self.ui_active("StageSelect"):
                    break
                if self.info_open() or self.confirm_open():
                    self.log("    关卡界面还挂着提示框，先关")
                    self._dismiss_hint()
                # 1.9.4：ChapterBackBtn 和 TeamReturnBtn 一个毛病——handler 外面套着状态短路，
                # 调到、没反应。直接调 StageSelectGamen 自己的返回方法（PushBackBtn 是
                # 按钮 handler 最后落到的地方，BackParentBtn 是往上退一层）。
                tried = []
                for how, act in (
                    ("call.PushBackBtn", lambda: self.call("StageSelectGamen", "PushBackBtn")),
                    ("press", lambda: self.press("scene/Canvas/UI/StageSelect/backBtn")),
                    ("call.BackParentBtn", lambda: self.call("StageSelectGamen", "BackParentBtn")),
                    ("tap", lambda: self.tap_button("scene/Canvas/UI/StageSelect/backBtn")),
                ):
                    if stopped():
                        return False
                    try:
                        r = act()
                    except Exception as e:
                        r = f"ERR {e}"
                    tried.append(f"{how}={r}")
                    for _ in range(6):
                        self.wait_ms(700)
                        if stopped():
                            return False
                        if self.ui_active("Home"):
                            self.log(f"    返回键#{attempt} 生效（{how}）")
                            return True
                        if not self.ui_active("StageSelect"):
                            break
                    if not self.ui_active("StageSelect"):
                        break
                if not self.ui_active("StageSelect"):
                    break
                self.log(f"    返回键#{attempt} 四档都没退出去: {'; '.join(tried)}")
            if self.ui_active("Home"):
                return True

        CHAIN = ("NewsEnd", "LoginBonusEnd", "TutorialEnd",
                 "GameStartHomeAfter", "GameStartHomeEnd")

        for round_no in range(1, 5):
            if self.ui_active("Home"):
                return True

            # 关键：等「開始」按钮真的可点再点，否则第一次点击完全无效（会白等 30 秒）
            ready = False
            for _ in range(40):
                if stopped():
                    return False
                if self.ui_active("Home"):
                    return True
                if self.is_active(P_START):
                    ready = True
                    break
                self.wait_ms(500)
            if not ready:
                # 编队/入浴这类界面本来就没有「開始」，再转下去纯属空转
                self.log(f"    開始按钮一直不可点（第 {round_no} 轮），"
                         f"界面={self.screen_label()}")
                continue

            self.click(P_START, f"StartBtn#{round_no}")
            self.wait_ms(600)

            deadline = time.time() + 6
            i = 0
            while time.time() < deadline:
                if stopped():
                    return False
                if self.ui_active("Home"):
                    self.log(f"    Home ✓（第 {round_no} 轮，{i * 0.6:.0f}s）")
                    return True
                # 有公告先关
                if self.is_active(P_NEWS):
                    self.click(P_NEWS, "关公告")
                    self.wait_ms(600)
                    continue
                # 轮流催开场链
                meth = CHAIN[i % len(CHAIN)]
                self.call("HomeGamen", meth)
                i += 1
                self.wait_ms(600)

            self.log(f"    第 {round_no} 轮未进 Home，界面={self.screen_label()}")

        return self.ui_active("Home")

    def reload_and_home(self, stop_check=None):
        """页面卡死时：重载 -> 等引擎 -> 回主页"""
        self.log("      重载页面…")
        try:
            self.goto(SWITCH, wait_until="domcontentloaded", timeout=90000)
        except Exception as e:
            self.log(f"      重载失败: {e}")
            return False
        if not self.boot():
            self.log("      重载后引擎未就绪")
            return False
        return self.to_home(stop_check=stop_check)

    def _wait_stage_select(self, timeout=2.0, stop_check=None):
        """等 StageSelect 出现；返回是否成功"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.wait_ms(300)
            self.checkpoint(stop_check)
            if self.ui_active("StageSelect"):
                return True
        return self.ui_active("StageSelect")

    def _frame_delta(self, seconds=1.5):
        """1.5 秒里游戏跑了多少帧；读不到返回 None"""
        try:
            f1 = self.js("()=>cc.director.getTotalFrames()")
            self.wait_ms(int(seconds * 1000))
            f2 = self.js("()=>cc.director.getTotalFrames()")
            if f1 is None or f2 is None:
                return None
            return f2 - f1
        except Exception:
            return None

    def to_stage_select(self, tries=3, allow_reload=True, stop_check=None):
        """
        Home -> StageSelect。

        真机踩到过：press 把 handler 发出去了（日志里有 emit），界面却纹丝不动、
        后面一路「没进净化巡历」；而窗口明明在前台、帧数也在涨。
        那种情况下补一次**真实坐标点击**往往就进去了，所以现在每个入口都试两种点法：
        press(handler) -> 等 2 秒 -> 没反应就 click(坐标) -> 等 3 秒。
        全部失败时先把现场写进日志（出陣是否可点 / stageState / 帧数 / 界面文字），
        再决定要不要重载——不然日志只有「未进入战场列表」，看不出根因。
        """
        for i in range(1, tries + 1):
            self.checkpoint(stop_check)
            if self.ui_active("StageSelect"):
                return True

            depart_ok = self.is_active(P_DEPART)
            r = self.press(P_DEPART) if depart_ok else {"called": None}
            self.log(f"      出陣#{i} press={r.get('called')} 可点={depart_ok}")
            if self._wait_stage_select(2, stop_check):
                return True

            # handler 发了但界面没动：换真实鼠标点击再试一次
            self.log("      出陣没反应，改用触摸回调再试")
            self.tap_button(P_DEPART)
            if self._wait_stage_select(3, stop_check):
                return True

        if self.ui_active("StageSelect"):
            return True

        # 放弃前留证据（界面文字扫一次就够，别调两遍）
        try:
            st = self.js("__gt.stageState()") or {}
        except Exception:
            st = {}
        probe = self.scene_probe(10) or {}
        self.log(f"      出陣失败现场：可点={self.is_active(P_DEPART)} "
                 f"确认框={self.confirm_open()} stageState={st} "
                 f"1.5秒帧增量={self._frame_delta()} 界面={self.screen_label()}")
        self.log(f"      当前界面文字：{probe.get('texts', '')}")

        if allow_reload:
            self.checkpoint(stop_check)
            self.log("      出陣一直无响应（疑似游戏卡死），自动重载恢复")
            if self.reload_and_home(stop_check=stop_check):
                return self.to_stage_select(tries=2, allow_reload=False,
                                            stop_check=stop_check)
        return False

    # ---------- 副本列表 ----------
    def _wait_card(self, keywords, timeout=15, stop_check=None):
        """等某张卡片出现；stop_check 为真时立刻放弃"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.checkpoint(stop_check)
            card = self.js("(k)=>__gt.findCardXY(k)", list(keywords))
            if card:
                return card
            self.wait_ms(1000)
        return None

    # ---------- 副本入口 / 章节 ----------
    def entry_btn_path(self, entry="junreki"):
        return "scene/Canvas/UI/StageSelect/topBtns/%s" % ENTRY_NODE.get(entry, "junrekiBtn")

    def _at_entry_menu(self) -> bool:
        """
        是不是停在「入口菜单」那一层（顶部一排入口按钮，列表区没有卡片）。

        不能只看 stageState().type：游戏会记住上次停留的层，
        重新打开出陣时 type 还停在 2（战场列表），但界面上明明是入口菜单。
        以前按 type 判断 → 以为还差一层 → 去按 backBtn → 整块 StageSelect 被关掉
        → 回头一看「StageSelect 不在」→ 报「没进净化巡历」，反复重载也修不好。
        """
        try:
            if not self.ui_active("StageSelect"):
                return False
            if not self.js("() => __gt.isActive('scene/Canvas/UI/StageSelect/topBtns')"):
                return False
            return not (self.js("__gt.cards()") or [])
        except Exception:
            return False

    def back_to_entry_menu(self, stop_check=None):
        """
        把选关界面退回最外层（顶部一排入口按钮那层）。
        选关共三层：入口菜单 → 某入口的章节列表 → 某章的战场列表。
        一层一层按 backBtn 退，「有入口按钮但没有卡片」就是最外层。
        """
        for _ in range(4):
            self.checkpoint(stop_check)
            try:
                st = self.js("__gt.stageState()") or {}
                cards = self.js("__gt.cards()") or []
            except Exception:
                return False
            if not self.ui_active("StageSelect"):
                return False
            if self._at_entry_menu():
                return True
            # 只用 backBtn 一层层退。chapterBase/firstMenuBtn（ChapterBackParentBtn）
            # 是「回主菜单」，一按直接回主页，别用
            self.press("scene/Canvas/UI/StageSelect/backBtn")
            # 等界面真的变了再看下一轮，别在过渡期间连按
            t0 = time.time()
            while time.time() - t0 < 3.5:
                self.wait_ms(300)
                self.checkpoint(stop_check)
                if not self.ui_active("StageSelect"):
                    return False
                st = self.js("__gt.stageState()") or {}
                cards = self.js("__gt.cards()") or []
                if self._at_entry_menu():
                    return True
        return False

    def _has_cards(self) -> bool:
        try:
            return bool(self.js("__gt.cards()") or [])
        except Exception:
            return False

    def _wait_chapter_list(self, timeout=20, stop_check=None) -> bool:
        """
        等到「这个入口的列表里出现了卡片」。
        以前要求 stageState().type == 0，可游戏会记住上次停在战场列表（type=2），
        卡片明明已经出来也判失败 → 概率性「没进四方山绘卷」。现在只看界面：
        有卡片、且不在入口菜单，就算进来；是章节还是战场，交给 _ensure_chapter_layer。
        """
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.checkpoint(stop_check)
            if self._has_cards() and not self._at_entry_menu():
                self.wait_ms(900)      # 等列表把卡片实例化齐
                return True
            self.wait_ms(1000)
        return False

    def _ensure_chapter_layer(self, stop_check=None) -> bool:
        """
        确认停在「章节列表」。如果游戏还记着上次的战场列表（type==2）、而且卡片有内容，
        就按一次 backBtn 往上退一层（真机验证：战场列表按 backBtn 会回到章节列表，
        StageSelect 不会关；只有入口菜单按 backBtn 才会整块关掉）。
        """
        try:
            st = self.js("__gt.stageState()") or {}
        except Exception:
            return False
        if st.get("type") != 2 or not self._has_cards():
            return True
        self.log("      当前停在战场列表，按返回键回章节列表")
        self.press("scene/Canvas/UI/StageSelect/backBtn")
        t0 = time.time()
        while time.time() - t0 < 8:
            self.wait_ms(500)
            self.checkpoint(stop_check)
            if not self.ui_active("StageSelect"):
                return False
            if not self._has_cards():
                return True
            st = self.js("__gt.stageState()") or {}
            if st.get("type") != 2:
                return True
        return False

    def open_entry(self, entry="junreki", stop_check=None):
        """退回最外层 → 点进指定入口 → 等章节列表出现（失败就回主页重来一次）"""
        if entry == "weekday":
            if not self.ui_active("StageSelect"):
                self.to_home(stop_check=stop_check)
                if not self.to_stage_select(stop_check=stop_check):
                    return False
            return self.open_weekday(stop_check=stop_check)

        name = ENTRY_NAME.get(entry, entry)
        for attempt in (1, 2):
            self.checkpoint(stop_check)
            # 已经在这个入口的列表上就别再绕一圈（层数不对会自己退一层）
            if self._chapter_list_of == entry and self._has_cards() \
                    and not self._at_entry_menu():
                if self._ensure_chapter_layer(stop_check):
                    return True

            if not self.ui_active("StageSelect"):
                self.to_home(stop_check=stop_check)
                if not self.to_stage_select(stop_check=stop_check):
                    continue

            if self.back_to_entry_menu(stop_check):
                self.press(self.entry_btn_path(entry))
                ok = self._wait_chapter_list(timeout=8, stop_check=stop_check)
                if not ok:
                    # 有的入口按钮 handler 会抛异常（比如期間限定），press 打不开就点坐标
                    xy = self.js("(p)=>__gt.clickXY(p)", self.entry_btn_path(entry))
                    if xy:
                        self.log(f"      press 没打开「{name}」，改点坐标 ({xy[0]:.0f},{xy[1]:.0f})")
                        self.mouse_click(xy[0], xy[1])
                        ok = self._wait_chapter_list(timeout=12, stop_check=stop_check)
                        if not ok:
                            xy2 = self.js("(p)=>__gt.clickXY(p)", self.entry_btn_path(entry))
                            if xy2:      # 再点一次（第一次可能只是把界面唤醒）
                                self.mouse_click(xy2[0], xy2[1])
                                ok = self._wait_chapter_list(timeout=12, stop_check=stop_check)
                if ok and self._ensure_chapter_layer(stop_check):
                    self._chapter_list_of = entry
                    return True

            self.log(f"      第{attempt}次没进「{name}」，回主页重走")
            self._chapter_list_of = None
            self.to_home(stop_check=stop_check)
        return False

    @staticmethod
    def _clean_cards(cards):
        """收集到的卡片里混着「戻る」这种返回按钮节点，去掉"""
        skip = {"戻る", "もどる", "返回"}
        out = []
        for i, c in enumerate(cards):
            title = str(c.get("title") or "").strip()
            sub = str(c.get("sub") or "").strip()
            if not title or title in skip:
                continue
            out.append({"title": title, "sub": sub, "idx": i})
        return out

    def read_chapters(self, entry="junreki", stop_check=None):
        """进入口 → 滚动收集章节（话）列表：[{title, sub, idx}]"""
        if not self.open_entry(entry, stop_check=stop_check):
            return []
        out = self._clean_cards(self.collect_all_cards(require_sub=False))
        self.scroll_list_top()
        return out

    def read_stages(self, entry="junreki", chapter_title="", chapter_sub="",
                    stop_check=None):
        """进入口 → 点章节 → 切戦闘 → 滚动收集战场：[{title, sub, idx}]"""
        if not self.enter_chapter(entry, chapter_title, chapter_sub, stop_check):
            if entry == "weekday" and self.weekday_ready():
                out = self._clean_cards(self.collect_all_cards(require_sub=False))
                self.scroll_list_top()
                return out
            return []
        # 列表是无限滚动、慢慢实例化的，读到空就再等一会儿重读几次
        out = []
        for _ in range(4):
            self.checkpoint(stop_check)
            out = self._clean_cards(self.collect_all_cards(require_sub=False))
            if out:
                break
            self.wait_ms(1200)
        self.scroll_list_top()
        return out

    def enter_chapter(self, entry="junreki", chapter_title="", chapter_sub="",
                      stop_check=None):
        """进入口 → 点章节卡片 → 切到戦闘 → 等战场列表"""
        if entry == "weekday":
            return self.open_weekday(stop_check=stop_check)
        # 已经停在想要的战场列表上就别再导航（读关卡之后经常就是这个状态）
        if self._battle_list_of == (entry, chapter_title, chapter_sub):
            st = self.js("__gt.stageState()") or {}
            if st.get("type") == 2 and self._has_cards():
                return True
        if not self.open_entry(entry, stop_check=stop_check):
            return False
        if not chapter_title:
            self.log("      没给章节名，无法进章节")
            return False

        xy = None
        try:
            xy = self.scroll_card_into_view(chapter_title, chapter_sub or "")
        except Exception:
            xy = None
        if not xy:
            # 精确标题没命中就按关键词模糊找（汉化文本可能差一两个字）
            hit = self._wait_card([chapter_title], 8, stop_check=stop_check)
            if hit:
                xy = hit.get("xy")
        if not xy:
            self.log(f"      找不到章节卡片「{chapter_title}」，界面={self.screen_label()}")
            return False

        self.mouse_click(xy[0], xy[1])
        self.wait_ms(2500)

        tg = self.js("__gt.toggles()") or {}
        if tg.get("battle"):
            self.click(P_BATTLE_TAB, "戦闘")
        else:
            r = self.call("Buttons", "ChapterBattleBtn")
            self.log(f"      戦闘切换未出现，调用 ChapterBattleBtn {r}")

        t0 = time.time()
        while time.time() - t0 < 25:
            self.checkpoint(stop_check)
            st = self.js("__gt.stageState()") or {}
            if st.get("type") == 2:
                self.wait_ms(900)
                self._battle_list_of = (entry, chapter_title, chapter_sub)
                return True
            self.wait_ms(1000)
        self.log(f"      没进入战场列表，界面={self.screen_label()}")
        return False

    def to_battle_list(self, entry="junreki", chapter_title="", chapter_sub="",
                       stop_check=None):
        """确保停在「某个入口、某一话」的战场列表上（带重试）"""
        want = (entry, chapter_title, chapter_sub)
        if self._battle_list_of == want:
            try:
                st = self.js("__gt.stageState()") or {}
                if st.get("type") == 2 and (self.js("__gt.cards()") or []):
                    return True
            except Exception:
                pass

        for attempt in range(1, 4):
            self.checkpoint(stop_check)
            if self.enter_chapter(entry, chapter_title, chapter_sub, stop_check):
                st = self.js("__gt.stageState()") or {}
                self.log(f"      已进战场列表 stageState={st}")
                self._battle_list_of = want
                return True
            self.log(f"      第{attempt}次：没进战场列表，界面={self.screen_label()}")

        return False

    # ---------- 曜日任務 ----------
    # 曜日任務关卡的副标题固定是「木曜任務　初級」「木曜出張任務　初級」这种
    # 曜日任務的副标题每天不一样：木曜任務 / 金曜出張任務 / 金曜密着取材 …
    # 只要求「星期+曜」，但必须排除顶部菜单按钮「曜日任務」本身
    WEEKDAY_RE = re.compile(r"[月火水木金土日]曜(?!日任務)")

    def sv_rect(self):
        """关卡列表的可视矩形（页面坐标）[x1, y1, x2, y2]"""
        try:
            return self.js("()=>__gt.svRect()")
        except Exception:
            return None

    def list_offset(self):
        """当前列表的滚动位置（内容 y 坐标）"""
        try:
            return self.js("""() => {
              const n = __gt.byPath('scene/Canvas/UI/StageSelect/scrollView');
              if (!n) return null;
              const sv = n.getComponent(cc.ScrollView);
              return (sv && sv.content) ? sv.content.y : null;
            }""")
        except Exception:
            return None

    def wait_scroll_idle(self, timeout=2.5):
        """
        等列表停止滚动。
        滑动有惯性，原地不动才算停；否则点的坐标是旧的，会点偏。
        """
        t0 = time.time()
        last = self.list_offset()
        self.wait_ms(120)
        while time.time() - t0 < timeout:
            cur = self.list_offset()
            if cur is None:
                return
            if last is not None and abs(cur - last) < 0.5:
                return
            last = cur
            self.wait_ms(120)

    def swipe_list(self, dy: int, rect=None):
        """
        在关卡列表里滑动（dy<0 向上滑看下面的内容，dy>0 向下滑）。
        用真实鼠标拖拽模拟，和用户手指滑动效果一致。
        滑完必须等惯性停下，否则后续点击会点偏（曾点到上方的宣传横幅）。
        """
        rect = rect or self.sv_rect()
        if not rect:
            return False
        x1, y1, x2, y2 = rect
        cx = (x1 + x2) / 2
        cy = (y1 + y2) / 2
        # 起点不要贴边，避免被工具栏/黑边吃掉
        start_y = cy + (60 if dy < 0 else -60)
        steps = 10
        self.mouse_move(cx, start_y)
        self.wait_ms(60)
        self.mouse_down()
        try:
            for i in range(1, steps + 1):
                self.mouse_move(cx, start_y + dy * i / steps)
                self.wait_ms(30)
        finally:
            # 取消可能发生在按下后的等待中；释放本身不再检查取消。
            self.mouse_up()
        self.wait_ms(250)
        self.wait_scroll_idle()
        return True

    def card_xy(self, title, sub=""):
        try:
            return self.js("(a)=>__gt.cardXY(a[0], a[1])", [title, sub or ""])
        except Exception:
            return None

    def locate_card_by_scroll(self, title, sub="", max_steps=12):
        """
        在 InfiniteScroller 列表里找卡片：
        当前没实例化就一边滚一边找，滚到底还没找到就回到顶部再往下找。
        """
        xy = self.card_xy(title, sub)
        if xy:
            return xy

        rect = self.sv_rect()
        self.scroll_list_top()
        self.wait_ms(600)

        for _ in range(max_steps):
            xy = self.card_xy(title, sub)
            if xy:
                return xy
            if self.is_list_at_bottom():
                break
            self.swipe_list(-220, rect)
            self.wait_ms(400)

        # 到底了还没有：说明在更上面，回顶再扫一遍
        if not self.scroll_list_top():
            # 1.9.1：刚切到战场列表时 scrollView 可能还没就绪，JS 回顶会直接失败；
            # 这时只靠 swipe_list 一路往下滚，永远回不到顶部那几张卡。
            # 真机（2026-12-10）就是卡在「列表里明明有这张卡，却一直说没找到」。
            self.log("      JS 回顶没成功，改用手势拉回顶部")
            for _ in range(6):
                self.swipe_list(260, rect)
                self.wait_ms(350)
                self.wait_scroll_idle()
        self.wait_ms(600)
        for _ in range(max_steps):
            xy = self.card_xy(title, sub)
            if xy:
                return xy
            if self.is_list_at_bottom():
                break
            self.swipe_list(-220, rect)
            self.wait_ms(400)
        return None

    def scroll_card_into_view(self, title, sub="", top_margin=95, bottom_margin=110):
        """
        把目标卡片滑到游戏画面内（避开顶部横幅和底部工具栏），返回可点坐标。
        判断依据是游戏视口矩形，不是 ScrollView 的包围盒。
        """
        # 卡片可能还没被实例化（无限滚动列表），先滚动找一遍
        if self.card_xy(title, sub) is None:
            found = self.locate_card_by_scroll(title, sub)
            if not found:
                self.log(f"      滚动全列表也没找到「{title}」")
                return None
            self.wait_ms(300)

        for i in range(8):
            self.wait_scroll_idle()          # 惯性没停就别算坐标
            rect = self.sv_rect()
            xy = self.card_xy(title, sub)
            if not rect or not xy:
                self.wait_ms(400)
                continue
            x1, y1, x2, y2 = rect
            y_lo, y_hi = y1 + top_margin, y2 - bottom_margin
            x, y = xy
            # 贴边容忍：卡片中心只差几十像素、或列表已经到底滑不动时，
            # 只要卡片还在视口里就把点击点钳进可用区（差 1px 不该算失败）
            click_y = max(y_lo, min(y, y_hi))
            near_edge = abs(y - click_y) <= 40 and y1 + 10 <= y <= y2 - 10
            inside = (x1 + 30 <= x <= x2 - 30 and
                      (y_lo <= y <= y_hi or near_edge))
            if inside:
                # 点之前再确认一次没在滚（双保险）
                self.wait_scroll_idle()
                xy2 = self.card_xy(title, sub)
                if xy2 and abs(xy2[0] - x) < 6 and abs(xy2[1] - y) < 6:
                    if click_y != y:
                        self.log(f"      卡片 y={y:.0f} 贴边，改点 y={click_y:.0f}")
                    return [x, click_y]
                continue
            self.log(f"      卡片 y={y:.0f} 不在可用区({y_lo:.0f}~{y_hi:.0f})，滑动")
            mid = (y_lo + y_hi) / 2
            # 卡片偏下 -> 上滑（负位移）；偏上 -> 下滑
            self.swipe_list(-150 if y > mid else 150, rect)
        return None

    def scroll_list_top(self, timeout=4.0):
        """把关卡列表滚回顶部，并等它真的到顶再返回。

        回顶是带惯性的：原来只发了 scrollToTop 就返回，调用方等 600ms 就读，
        游戏慢的时候还停在底部，收集被「已到底」提前结束（曜日列表只读到 5 关，
        最上面那关漏掉）。现在轮询 content.y，回到 0 附近才算完。
        """
        try:
            ok = bool(self.js("""() => {
              const n = __gt.byPath('scene/Canvas/UI/StageSelect/scrollView');
              if (!n) return false;
              const sv = n.getComponent(cc.ScrollView);
              if (sv && sv.scrollToTop) { sv.scrollToTop(0.05); return true; }
              return false;
            }"""))
        except Exception:
            return False
        if not ok:
            return False
        t0 = time.time()
        while time.time() - t0 < timeout:
            y = self.list_offset()
            if y is not None and abs(float(y)) <= 1.5:
                return True
            self.wait_ms(120)
        return False

    def is_list_at_bottom(self):
        """
        判断列表是否已经滑到底。

        1.9.1：以前只要读不到滚动范围就一律当「到底」，于是刚切到战场列表、
        内容还没撑开（max.y = 0）的时候直接收工，下面的关卡根本没机会被滚出来
        ——2026-12-10 真机「选关卡住 35 秒」就是这条。现在改成「读不到就当成还没到底」，
        靠调用方的 max_steps 兜底：宁可多滚几次，也别提前放弃。
        """
        try:
            return bool(self.js("""() => {
              const n = __gt.byPath('scene/Canvas/UI/StageSelect/scrollView');
              if (!n) return true;                        // 压根没有列表：算到底
              const sv = n.getComponent(cc.ScrollView);
              if (!sv || !sv.content) return true;
              const max = sv.getMaxScrollOffset ? sv.getMaxScrollOffset() : null;
              if (!max) return false;                     // 读不到范围：还没到底
              if (Math.abs(max.y) < 1) return false;      // 内容没撑开：还没到底
              return Math.abs(sv.content.y - max.y) < 4;
            }"""))
        except Exception:
            return False

    def collect_all_cards(self, max_steps=12, require_sub=True):
        """
        边滚边收集列表里的全部卡片。
        场景用的是 InfiniteScroller：只有滚动到哪，卡片才会被创建，
        所以不能只读当前容器里的节点（否则会漏掉没滚动到的关卡）。

        require_sub=True 时跳过「只有一个标题」的卡片
        —— 那是剧情关，没有战斗，不能当关卡刷。
        """
        # 没有任何卡片节点时直接返回：在菜单页拖屏会被游戏当成点击
        if not self.card_list():
            self.log("      当前没有卡片节点，跳过滚动")
            return []

        seen = {}
        skipped = 0
        rect0 = self.sv_rect()

        def harvest():
            nonlocal skipped
            for c in self.card_list():
                texts = [str(t) for t in (c.get("texts") or [])]
                if not texts:
                    continue
                if require_sub and len(texts) < 2:
                    skipped += 1
                    continue
                key = texts[0] + "|" + (texts[1] if len(texts) > 1 else "")
                if key not in seen:
                    seen[key] = {"title": texts[0],
                                 "sub": texts[1] if len(texts) > 1 else ""}

        # 先回到顶部，再一路往下滚
        self.scroll_list_top()
        self.wait_ms(600)
        harvest()

        for step in range(max_steps):
            if self.is_list_at_bottom():
                self.log(f"      列表已到底（滚动 {step} 次）")
                break
            before = len(seen)
            self.swipe_list(-220, rect0)
            self.wait_ms(500)
            harvest()
            if len(seen) == before and self.is_list_at_bottom():
                break

        self.scroll_list_top()
        self.wait_ms(500)
        if skipped:
            self.log(f"      跳过 {skipped} 张剧情卡（没有副标题，无战斗）")
        return list(seen.values())

    def weekday_cards(self):
        """
        只挑出真正的曜日任務关卡。

        命名每天不一样：「木曜任務」「金曜出張任務」「金曜密着取材」都有，
        所以只要求副标题含「X曜」即可；剧情关的副标题是「クリア条件」，排除。

        曜日一天最多六七张卡（含剧情），回到顶部后全部节点都已经实例化，
        直接读当前这一页就够，不用再拖着鼠标上下扫——扫一轮要等惯性，
        慢的时候要十几秒，而且列表只有一屏时根本扫不出新卡。
        """
        out = []
        try:
            self.scroll_list_top()
            self.wait_ms(300)
            raw = self.card_list()
            if not raw:
                raw = self.collect_all_cards()
            # 序号按「全列表位置」记，和 click_card_smart 里的 cands 下标同一套，
            # 否则两边一个过滤剧情关、一个不过滤，序号会错位
            for i, c in enumerate(raw):
                texts = [str(t) for t in (c.get("texts") or [])]
                title = str(c.get("title") or (texts[0] if texts else ""))
                sub = str(c.get("sub") or (texts[1] if len(texts) > 1 else ""))
                if "クリア条件" in sub:
                    continue
                if self.WEEKDAY_RE.search(sub):
                    out.append({"title": title, "sub": sub,
                                "texts": [title, sub], "xy": None, "idx": i})
        except Exception:
            pass
        return out

    def screen_kind(self):
        """
        判断当前在哪个界面，用于每步前置断言，避免"以为进了"。
        返回 home / chapter_list / weekday_list / battle_list / team / other

        现在内部走 snapshot()，返回的仍是这几个老名字——别的地方还在用，
        想拿更细的信息（被框挡着、战斗中、入浴）直接用 snapshot()。
        """
        s = self.snapshot()
        scr = s.get("screen")
        if scr == "home":
            return "home"
        if scr == "team":
            return "team"
        if scr == "stage":
            if s.get("layer") == "battle":
                return "battle_list"
            if s.get("layer") == "weekday":
                return "weekday_list"
            return "chapter_list"
        return "other"

    def weekday_ready(self):
        """
        是否已经在曜日任務列表。
        注意：这里必须用「不滚动」的轻量判断。
        以前用 weekday_cards()（内部会滚动收集），在菜单页上拖屏会被游戏
        当成点击，点开旁边的「四方山絵巻」，而且白等 20 秒。
        """
        try:
            return bool(self.js("(p)=>__gt.hasCardSub(p)", self.WEEKDAY_RE.pattern))
        except Exception:
            return False

    def open_weekday(self, stop_check=None):
        """
        进入曜日任務关卡列表。
        注意：顶部菜单里也有个「曜日任務」按钮，它的文字会误判成关卡，
        所以判定必须用副标题的「X曜任務」格式。
        """
        if not self.ui_active("StageSelect"):
            return False
        self.wait_ms(1500)
        self.checkpoint(stop_check)

        if self.weekday_ready():
            return True

        top = "scene/Canvas/UI/StageSelect/topBtns/weekdayBtn"

        # 1) 先直接调按钮处理函数（不依赖坐标，最稳）
        r = self.press(top)
        self.log(f"      点曜日任務（press）: {r}")
        for _ in range(8):
            self.wait_ms(1000)
            self.checkpoint(stop_check)
            if self.weekday_ready():
                self.log("      已进入曜日任務列表（press）")
                return True

        # 2) 再试坐标点击
        self.log("      press 无效，改用坐标点击")
        self.click(top, "曜日任務")
        for _ in range(8):
            self.wait_ms(1000)
            self.checkpoint(stop_check)
            if self.weekday_ready():
                self.log("      已进入曜日任務列表（点击）")
                return True

        # 3) 找「期間限定 X曜…」这种入口卡片
        #    出陣菜单上的曜日任務不是按钮，而是一张卡片
        #    （例如「期間限定 / 金曜密着取材」），所以要按「X曜」找。
        entry = None
        for c in self.card_list():
            texts = [str(t) for t in (c.get("texts") or [])]
            if any(self.WEEKDAY_RE.search(t) for t in texts):
                entry = c
                break
        if entry is None:
            # 菜单卡片可能在列表里没实例化，扫一遍
            for c in self.collect_all_cards():
                if self.WEEKDAY_RE.search(c.get("sub", "")) or self.WEEKDAY_RE.search(c.get("title", "")):
                    entry = c
                    break

        if entry is not None:
            texts = [str(t) for t in (entry.get("texts") or
                                      [entry.get("title", ""), entry.get("sub", "")])]
            self.log(f"      点曜日任務入口卡片: {texts[:2]}")
            xy = entry.get("xy")
            if not xy and texts:
                xy = self.scroll_card_into_view(texts[0], texts[1] if len(texts) > 1 else "")
            if xy:
                self.mouse_click(xy[0], xy[1])
                for _ in range(10):
                    self.wait_ms(1000)
                    self.checkpoint(stop_check)
                    if self.weekday_ready():
                        self.log("      已进入曜日任務列表（入口卡片）")
                        return True

        # 4) 最后的兜底：直接找界面上带「曜」字的标签点它
        try:
            hit = self.js("(t)=>__gt.findLabelContains(t)", "曜")
            if hit and hit.get("xy"):
                self.log(f"      按文字兜底点击: 「{hit.get('text')}」")
                self.mouse_click(hit["xy"][0], hit["xy"][1])
                for _ in range(10):
                    self.wait_ms(1000)
                    self.checkpoint(stop_check)
                    if self.weekday_ready():
                        self.log("      已进入曜日任務列表（文字兜底）")
                        return True
        except Exception:
            pass

        self.log(f"      !! 进不了曜日任務列表，界面={self.screens()}")
        try:
            self.log("      当前菜单卡片：")
            for c in self.card_list()[:8]:
                self.log(f"        {(c.get('texts') or [])[:3]}")
        except Exception:
            pass
        return False

    def card_list(self):
        """当前列表里的关卡卡片：[{texts, xy}]"""
        try:
            return self.js("__gt.cardList()") or []
        except Exception:
            return []

    def click_card_smart(self, title, sub="", idx=None):
        """
        汉化容忍的关卡点击：
          1) 收集列表全部卡片（含滚动）
          2) 用「标题 + 副标题特征」打分，取最高分（≥120 才认）
          3) 分数不够就用序号兜底（序号与语言无关）
        返回 True 表示已进入编队界面。
        """
        cands = []
        try:
            cands = self.collect_all_cards()
        except Exception as e:
            self.log(f"      收集列表失败: {e}")
        self._last_cards = cands

        best = None
        best_score = -1
        for c in cands:
            s = card_match_score(title, sub, [c.get("title", ""), c.get("sub", "")])
            if s > best_score:
                best_score, best = s, c

        if best and best_score >= 120:
            self.log(f"      匹配关卡: {best['title']} | {best['sub']}（{best_score} 分）")
            if self.enter_card_by_title(best["title"], best["sub"]):
                return True
            self.log("      按匹配结果点击失败，尝试序号兜底")

        if idx is not None and 0 <= idx < len(cands):
            c = cands[idx]
            if "クリア条件" in (c.get("sub") or ""):
                # 剧情关没有战斗，点进去只会播剧情；宁可失败也不要乱进
                self.log(f"      序号 #{idx} 是剧情关（{c['title']} | {c['sub']}），不点")
            else:
                self.log(f"      按序号 #{idx} 定位: {c['title']} | {c['sub']}")
                if self.enter_card_by_title(c["title"], c["sub"]):
                    return True

        if cands:
            self.log(f"      没匹配上（最高 {best_score} 分），当前列表：")
            for i, c in enumerate(cands[:10]):
                self.log(f"        #{i} {c['title']} | {c['sub']}")
        return False

    def enter_card_by_title(self, title, sub=""):
        """
        点标题匹配的卡片 -> 编队界面。
        先把卡片滚进可视区再点；点歪了（比如点到宣传横幅）会自动退回选关界面。
        """
        want = (title or "").replace("\u3000", "").replace(" ", "")

        for attempt in range(1, 3):
            xy = self.scroll_card_into_view(title, sub)
            if xy:
                self.log(f"      点击目标: {title} @({xy[0]:.0f},{xy[1]:.0f})")
                self.mouse_click(xy[0], xy[1])
                self.wait_ms(4000)
                if self.ui_active("Team"):
                    return True
                # 没进编队，而且已经离开了选关界面 → 点到别的东西了
                sc = self.screens() or []
                if "StageSelect" not in sc:
                    self.log(f"      点歪了（当前界面 {sc}），退回选关")
                    self.mouse_click(
                        (self.sv_rect() or [0, 0, 1024, 600])[0] + 40, 300)
                    self.wait_ms(800)
                    r = self.press("scene/Canvas/UI/StageSelect/backBtn")
                    self.wait_ms(2000)
                    if "StageSelect" not in (self.screens() or []):
                        if not self.to_stage_select(tries=2):
                            self.log(f"      退回失败，界面 {self.screens()}")
                            return False
                self.log(f"      第 {attempt} 次点击没进编队，重试")
            else:
                cards = self.card_list()
                self.log(f"      滑不到「{title}」，当前 {len(cards)} 张卡片：")
                for c in cards[:10]:
                    t = (c.get("texts") or [""])[0]
                    self.log(f"        「{t}」@({c['xy'][0]:.0f},{c['xy'][1]:.0f})")
                self.wait_ms(800)

        self.log(f"      列表里没找到或点不中「{title}」")
        return False

    def enter_stage(self, keywords=("江戸", "火事"), exact_title="武蔵国　江戸　火事",
                    sub=""):
        """
        点目标关卡卡片 -> Team 界面。
        和曜日任務一样：先把卡片滑到可视区再点；同名关卡用副标题区分。
        """
        title = exact_title
        xy = None
        if title:
            xy = self.scroll_card_into_view(title, sub)

        # 精确标题点不到时，按关键词在列表里找
        if not xy and keywords:
            for c in self.card_list():
                texts = [str(t) for t in (c.get("texts") or [])]
                head = texts[:2]
                if any(all(k in t for k in keywords) for t in head):
                    self.log(f"      按关键词命中: {head}")
                    xy = self.scroll_card_into_view(texts[0] if texts else title)
                    if xy:
                        title = texts[0]
                    break

        if not xy:
            self.log(f"      未找到关卡 {exact_title or keywords}")
            cards = self.card_list()
            self.log(f"      当前 {len(cards)} 张卡片：")
            for c in cards[:10]:
                self.log(f"        {(c.get('texts') or [''])[0]}")
            return False

        self.log(f"      选中关卡: {title} @({xy[0]:.0f},{xy[1]:.0f})")
        self.mouse_click(xy[0], xy[1])

        # 正常 1~2 秒就进编队；以前 1 秒一次、最多等 10 秒，白等太久。
        for _ in range(10):
            if self.ui_active("Team"):
                return True
            self.wait_ms(500)

        # 没进编队：可能是「出阵条件不满足」（负伤），也可能是资源不足
        block = self.blocked_text()
        if block:
            self.log(f"      ⚠ 出阵被拦下：{block}")
            self.find_by_handler("ConfirmOK")
            self._dismiss_hint()
            return self.blocked_reason(block) or "wounded"

        short = self.shortage_text()
        if short:
            self.log(f"      ⚠ 进关卡时资源不足: {short}")
            okb = self.find_by_handler("ConfirmOK")
            if okb:
                self.click(okb[0], "关闭提示")
                self.wait_ms(1500)
            return "shortage"

        self.log(f"      未进编队，当前按钮: {[b['handlers'] for b in self.button_handlers()][:8]}")
        return False
