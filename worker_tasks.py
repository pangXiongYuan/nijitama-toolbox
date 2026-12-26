# -*- coding: utf-8 -*-
"""刷本任务：一条龙执行一次刷本。只通过宿主(self)暴露的接口工作。

宿主需要提供 cfg、sig_*、is_paused()、_stopped()、_wait_if_paused()、
_sleep_between(seconds)、_set_game(g)、_reloaded。浏览器由宿主另管。
停止用 run_control.checkpoint 抛 StopRequested(BaseException)，只能在这里的
任务边界接住；收尾永远保留浏览器，不替用户关窗口。"""
import traceback

import farmcore
import gamebot
import run_control
import weekdaylog
from gamebot import Game
from worker_browser import SetupAbort


class BattleTasks:
    def __init__(self, host):
        self.host = host

    def _check(self):
        run_control.checkpoint(self.host._stopped)

    def _emit_done(self, msg, done):
        self.host.sig_done.emit(msg, done)

    def _reset_lists(self, g):
        # 列表缓存标记在 gamebot 实例上是约定字段；保留原行为。
        g._battle_list_of = None
        g._chapter_list_of = None

    def _recover(self, g, done, force_refresh, entry, ctitle, csub):
        self._check()
        ok = g.settle_to_list(force_refresh=force_refresh, entry=entry,
                              chapter_title=ctitle, chapter_sub=csub,
                              stop_check=self.host._stopped)
        self._check()
        if not ok:
            self._emit_done("恢复失败，已停止", done)
        return ok

    def _renavigate(self, g, done, entry, ctitle, csub):
        self.host.sig_status.emit("重新导航…")
        ok = g.to_stage_select(stop_check=self.host._stopped)
        self._check()
        if not ok:
            self._emit_done("重新导航失败", done)
            return False
        if entry == "weekday":
            g.open_weekday(stop_check=self.host._stopped)
            self._check()
            return True
        ok = g.to_battle_list(entry=entry, chapter_title=ctitle,
                             chapter_sub=csub, stop_check=self.host._stopped)
        self._check()
        if not ok:
            self._emit_done("重新导航失败", done)
            return False
        return True

    def _bath(self, g, done, cfg):
        host = self.host
        log = host.sig_log.emit
        status = host.sig_status.emit
        stop = host._stopped
        if not cfg.get("bath_auto", True):
            self._emit_done(
                "出阵条件不满足：队伍里有角色负伤，且没开「自动入浴」。\n"
                "先去游戏里治疗，治好了再点「开始刷本」。", done)
            return False
        log("  ⚠ 有人负伤，自动放进浴槽")
        status("放伤员进浴槽…")
        _acc = int(cfg.get("bath_accel_after", 5) or 0)
        _amax = int(cfg.get("bath_accel_max", 3) or 3)
        put = g.bath_heal(accel_after_min=_acc, accel_max=_amax, stop_check=stop)
        self._check()
        if put == -1:
            self._emit_done(
                "负伤，但没能走到入浴界面（多半卡在编队这类界面退不出来）。\n"
                "日志里搜「退不出来」看卡在哪一步，处理完再点「开始刷本」。", done)
            return False
        if put == -2:
            self._emit_done(
                "负伤，浴槽有空位，但没能把人放进去（选人那一步没成功）。\n"
                "日志里搜「列表里没有」看详情，处理完再点「开始刷本」。", done)
            return False
        if put == 0:
            # 四个槽全占着：等哪个先空出来就放哪个，然后照常等恢复。
            log("  ⚠ 四个浴槽都占着（或还没解锁），等空出来…")
            status("等浴槽空出来…")
            for _round in range(3):
                ok = g.bath_wait_free_slot(stop_check=stop, timeout=6 * 3600,
                                           accel_after_min=_acc)
                self._check()
                if not ok:
                    if stop():
                        self._emit_done("已停止", done)
                    else:
                        self._emit_done(
                            "等了 6 小时还是没空浴槽，先停手。"
                            "去游戏里看看是不是都在泡、或者槽还没解锁。", done)
                    return False
                put = g.bath_heal(accel_after_min=_acc, accel_max=_amax,
                                  stop_check=stop)
                self._check()
                if put != 0:
                    break
                log("  ⚠ 刚空出来又没放进去，再等一轮")
            if put == 0:
                self._emit_done("等到了空槽还是没放进人，先停手", done)
                return False
            if put < 0:
                self._emit_done(
                    "浴槽有空位，但没能把人放进去（选人那一步没成功）。\n"
                    "日志里搜「列表里没有」看详情。", done)
                return False
        log(f"  放进浴槽 {put} 个，等恢复…")
        status("等浴槽恢复…")
        ok = g.bath_wait_done(stop_check=stop, timeout=6 * 3600,
                              accel_after_min=_acc)
        self._check()
        if not ok:
            self._emit_done("等浴槽恢复时被停止（或超时 6 小时）", done)
            return False
        log("  ✓ 伤势恢复了，接着刷")
        # 泡完人还站在 Bath 界面，先回主页再接着刷，避免从错误界面找按钮。
        status("回主页…")
        self._reset_lists(g)
        ok = g.to_home(stop_check=stop)
        self._check()
        if not ok:
            self._emit_done("伤势好了，但从入浴界面回不到主页，先停手", done)
            return False
        return True

    def execute(self):
        host = self.host
        cfg = host.cfg
        log = host.sig_log.emit
        status = host.sig_status.emit
        stop = host._stopped
        done = host._start_done
        fails = 0
        target = int(cfg.get("runs", 5))
        interval = float(cfg.get("interval", 2.0))
        entry = cfg.get("entry", cfg.get("stage_type", "junreki"))
        entry = "weekday" if entry == "weekday" else entry
        chapter = cfg.get("chapter") or {}
        stages = cfg.get("stages") or []
        keep = False
        try:
            page = host._connect()
            g = Game(page, log=log)
            # 必须紧跟构造：gamebot 里的等待与点击靠这个回调感知停止。
            g.cancel_check = stop
            host._set_game(g)
            g.release_mouse()
            self._check()
            if gamebot.on_login_page(page):
                _st = gamebot.auto_login(page, *host._acc(), log=log,
                                         stop_check=stop)
                self._check()
                if _st == "failed":
                    self._emit_done(
                        "自动登录失败：账号或密码不对。请到【设置】里改一下，"
                        "或者手动在浏览器窗口里登录一次。", 0)
                    return
            if "/login" in (page.url or "").lower():
                self._emit_done(
                    "还没登录：请点【启动游戏】，在弹出的窗口里输入账号密码登录一次。"
                    "（登录状态会保存在程序目录，以后不用再登）", 0)
                return
            self._check()
            status("加载游戏…")
            ok = g.boot(reuse=(host._mode == "attach"))
            self._check()
            if not ok:
                if "/login" in (page.url or "").lower():
                    self._emit_done("还没登录：请点【启动游戏】登录一次后再试", 0)
                else:
                    self._emit_done("启动失败：引擎未就绪", 0)
                return
            status("检查当前界面…")
            ok = g.ensure_stage_select(log=log, stop_check=stop)
            self._check()
            if not ok:
                self._emit_done(f"没走到选关界面：{g.screen_label()}", 0)
                return
            log("  已到选关：" + g.screen_label())
            if not stages:
                self._emit_done("还没选关卡。先在刷本页选「话」和关卡（可以勾多关，"
                                "按列表顺序轮着刷）", 0)
                return
            ctitle = chapter.get("title", "")
            csub = chapter.get("sub", "")
            if entry == "weekday":
                ok = g.open_weekday(stop_check=stop)
                self._check()
                if not ok:
                    self._emit_done(
                        "没能进入曜日任務列表。\n"
                        "请确认游戏里那个曜日任務图标是亮的（已解锁）。", 0)
                    return
                # 留档记全天实际名单，不是只勾了要刷的那几关。
                cards = []
                if not stop():
                    try:
                        cards = g.weekday_cards()
                    except Exception:
                        cards = []
                self._check()
                if cards:
                    try:
                        rec = weekdaylog.record(
                            [{"title": c["title"], "sub": c.get("sub", "")}
                             for c in cards])
                        if rec:
                            log("曜日留档：" + weekdaylog.describe(rec))
                    except Exception:
                        pass
                # 列表由池子填的（source=pool）时，先和游戏实际名单核对。
                wsrc = ((cfg.get("entries") or {}).get("weekday") or {}).get("source")
                if wsrc == "pool" and not stop():
                    status("核对曜日名单…")
                    if cards:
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
                                new_stages.append(s)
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
                ok = g.to_battle_list(entry=entry, chapter_title=ctitle,
                                      chapter_sub=csub, stop_check=stop)
                self._check()
                if not ok:
                    self._emit_done(f"未进入战场列表：{g.screen_label()}", 0)
                    return
            self._check()
            # 把「每关刷几次」摊平成一条顺序队列：A×3 B×2 → A A A B B
            plan = []
            for _s in stages:
                _t = max(1, int(_s.get("times", 1) or 1))
                plan.extend([_s] * _t)
            if not plan:
                self._emit_done("刷本计划是空的", 0)
                return
            log("  计划：" + " → ".join(
                f"{s.get('title', '')}×{max(1, int(s.get('times', 1) or 1))}"
                for s in stages))

            status("开始刷本")
            while (target == 0 or done < target) and not stop():
                host._wait_if_paused()
                self._check()
                host.sig_progress.emit(done, target if target else done + 1)
                if not farmcore.ensure_battle_list(g, log, entry, chapter, stop_check=stop):
                    if stop():
                        break
                    if not self._renavigate(g, done, entry, ctitle, csub):
                        return
                stage = plan[done % len(plan)]
                if len(plan) > 1:
                    _t = max(1, int(stage.get("times", 1) or 1))
                    log("  本轮目标：%s / %s%s" % (
                        stage.get("title", ""), stage.get("sub", ""),
                        "（这一关刷 %d 次）" % _t if _t > 1 else ""))
                self._check()
                status(f"第 {done + 1} 轮" + (f"/{target}" if target else ""))
                st = farmcore.run_once(g, done + 1, stage, log,
                                       stop_check=stop, entry=entry,
                                       pause_check=host.is_paused)
                self._check()
                if st == "ok":
                    done += 1
                    fails = 0
                    log(f"  [{done}] ✓ 完成，累计 {done} 轮")
                    host.sig_progress.emit(done, target if target else done)
                elif st == "stopped":
                    self._check()
                    break
                elif st == "paused":
                    # 这一场交给游戏自己打完，停在结算界面等恢复。
                    host._wait_if_paused()
                    self._check()
                    host.sig_status.emit("恢复中…")
                    if not self._recover(g, done, False, entry, ctitle, csub):
                        return
                    continue
                elif st == "tamamori":
                    if not cfg.get("tamamori_auto", True):
                        self._emit_done(
                            "魂守数量不足，出不了阵（自动换魂守关着）。\n"
                            "去编队界面把魂守补上再来。", done)
                        return
                    log("  ⚠ 魂守数量不足，自动换魂守")
                    status("换魂守…")
                    ok = g.equip_tamamori(
                        allow_all=True,
                        order=cfg.get("tamamori_order", "count"),
                        kind_order=cfg.get("tamamori_kind_order") or ("small", "mid"))
                    self._check()
                    if not ok:
                        self._emit_done(
                            "魂守数量不足，自动换魂守没成功。\n"
                            "可能是真没货，也可能没点中——往日志里找「挑了」和「逐个装了」"
                            "那几行看它停在哪一步。", done)
                        return
                    log("  ✓ 魂守装好了，重试出阵")
                    continue
                elif st == "wounded":
                    if not self._bath(g, done, cfg):
                        return
                    continue
                elif st == "shortage":
                    self._emit_done("道具/资源不足，已停止", done)
                    return
                elif st == "retry":
                    continue
                elif st == "no_cards":
                    msg = ("这一话里没有可打的战场（剧情还没推过去？）"
                           if entry != "weekday"
                           else "曜日任務列表是空的（今天的关卡还没读取？）")
                    fails += 1
                    # 列表可能在切换途中还没实例化出来，先重建一次再下结论。
                    if fails >= 2:
                        log(f"  ✗ {msg}")
                        self._emit_done(msg, done)
                        return
                    log(f"  ! 列表里没卡片，重建一次确认（{msg}）")
                    if not self._recover(g, done, True, entry, ctitle, csub):
                        return
                elif st == "click_dead":
                    # 列表里有卡片但点了进不去：先分清是画面停了还是输入卡死。
                    alive = g.frame_alive()
                    self._check()
                    if alive is False:
                        log("  ✗ 游戏画面不走了（窗口被最小化或被完全挡住），点不动")
                        self._emit_done(
                            "游戏画面停住了：把游戏窗口露出来（别最小化）再点开始", done)
                        return
                    fails += 1
                    log(f"  ✗ 点了没反应（连续 {fails} 次）")
                    if fails >= 4:
                        self._emit_done("连续失败过多，已停止", done)
                        return
                    if fails >= 2 and not host._reloaded:
                        host._reloaded = True
                        log("  鼠标点击像是卡住了，重载页面自救一次…")
                        ok = g.reload_and_home()
                        self._check()
                        if not ok:
                            log("  重载后回不到主页面（登录状态可能失效了）")
                            self._emit_done(
                                "重载页面后进不了游戏，请在浏览器窗口里重新登录一次再开", done)
                            return
                        log("  重载成功，重新进关卡列表")
                        fails = 0
                        continue
                    if not self._recover(g, done, True, entry, ctitle, csub):
                        return
                else:
                    fails += 1
                    log(f"  ✗ 失败（连续 {fails} 次）")
                    if fails >= 4:
                        self._emit_done("连续失败过多，已停止", done)
                        return
                    if not self._recover(g, done, True, entry, ctitle, csub):
                        return
                host._sleep_between(interval)
                self._check()

            # while 因停止条件退出时，走停止边界，不能继续执行正常结束的关窗。
            self._check()
            log(f"刷本结束，游戏停在：{g.screen_label()}")
            if cfg.get("after", "keep") == "close":
                self._check()
                status("关闭游戏窗口…")
                log("按设置关闭游戏窗口")
                host._close_browser()
            else:
                keep = True
                status("已保留游戏窗口")
                log("按设置保留游戏窗口，可以直接接着玩")
            self._emit_done(f"完成 {done} 轮", done)
        except run_control.StopRequested:
            self._stopped_finish(done, cfg)
        except SetupAbort:
            pass  # 宿主已发过提示；不要报成程序异常
        except Exception as e:
            keep = True  # 出错后状态不明，同样不擅自关掉用户的浏览器
            log(f"异常：{e}")
            log(traceback.format_exc(limit=3))
            self._emit_done(f"出错：{e}", done)
        finally:
            g = host.g
            try:
                if g is not None:
                    g.release_mouse()   # 别把「按下」留给下一次
            except Exception:
                pass
            # 手动停止或异常一律保留浏览器；只有正常完成才由上面的分支决定。
            host._finish(keep=keep or stop())

    def _stopped_finish(self, done, cfg):
        host = self.host
        host.sig_log.emit("已停止。游戏内正在进行的战斗会自己打完，脚本不再操作")
        # after=close 也不在停止时关窗口：保留浏览器让用户自己处理。
        host.sig_done.emit("已停止", done)
