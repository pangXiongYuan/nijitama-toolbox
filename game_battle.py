"""从 Game 精准拆出的 BattleMixin；点击、按键、JS、跳转和等待统一经 CoreMixin 取消检查。"""

import time
import re

import run_control
from gamebot import *
from gamebot import _norm_text, _sub_features


class BattleMixin:

    def battle_started(self):
        """判断战斗是否真的开始了"""
        bs = self.battle_state() or {}
        if bs.get("Battle") or bs.get("Result") or bs.get("chapterEnd"):
            return True
        if bs.get("Team") is False:
            return True
        if self.progress():
            return True
        return False

    def shortage_text(self):
        """检测是否有「不足」类提示（道具/资源不够导致无法出阵）"""
        try:
            return self.js(r"""() => {
              const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
              const hits = [];
              const walk = (n, d) => {
                if (!n || d > 10) return;
                try {
                  const l = n.getComponent(cc.Label);
                  if (l && l.string && n.activeInHierarchy) {
                    const s = l.string;
                    if (s.indexOf('足り') >= 0 || s.indexOf('不足') >= 0 ||
                        s.indexOf('ありません') >= 0) hits.push(s);
                  }
                } catch (e) {}
                if (n.children) for (const c of n.children) walk(c, d + 1);
              };
              walk(ui, 0);
              return hits.slice(0, 5).join(' / ');
            }""")
        except Exception:
            return ""

    _BLOCK_KEYS = ["整っていません", "整いません", "出陣できません", "出陣の条件",
                   "出阵条件", "負傷中", "负伤中", "受傷中", "受伤中",
                   # 魂守不足也是「出阵条件不满足」的一种，但它要靠换魂守解决
                   "魂守の数が不足", "魂守数量不足", "祭壇で"]

    def scene_probe(self, limit=18):
        """
        一次扫描拿两样东西：命中的「出阵条件不满足」类文字 + 界面文字样本。
        以前 blocked_text() 和 visible_texts() 各扫一遍整个场景，出阵失败时
        还要连扫 8 次，没必要。
        """
        try:
            return self.js(r"""(args) => {
              const keys = args[0], limit = args[1];
              const root = cc.director.getScene();
              const hits = [], texts = [];
              // 命中时把节点路径也带上：负伤弹窗到底挂在哪，看日志一眼就知道
              const pathOf = (nd) => {
                const parts = [];
                let x = nd;
                while (x && x.parent) { parts.unshift(x.name || '?'); x = x.parent; }
                return parts.join('/');
              };
              const walk = (n, d) => {
                if (!n || d > 20) return;
                try {
                  if (n.activeInHierarchy) {
                    const l = n.getComponent(cc.Label);
                    let s = (l && l.string) ? String(l.string) : '';
                    if (!s) {
                      const rt = n.getComponent(cc.RichText);
                      if (rt && rt.string) s = String(rt.string);
                    }
                    s = s.replace(/<[^>]*>/g, '').replace(/\s+/g, ' ').trim();
                    if (s) {
                      if (texts.length < limit) texts.push(n.name + '=' + s.slice(0, 40));
                      for (const k of keys) {
                        if (s.indexOf(k) >= 0) {
                          hits.push(pathOf(n) + ' :: ' + s.slice(0, 60));
                          break;
                        }
                      }
                    }
                  }
                } catch (e) {}
                if (n.children) for (const c of n.children) walk(c, d + 1);
              };
              walk(root, 0);
              return {blocked: hits.slice(0, 5).join(' / '), texts: texts.join(' | ')};
            }""", [self._BLOCK_KEYS, int(limit)])
        except Exception:
            return {"blocked": "", "texts": ""}

    def blocked_text(self):
        """有没有「出阵条件不满足」类提示（负伤 / 魂守不足），返回命中的那句"""
        return (self.scene_probe() or {}).get("blocked", "")

    def blocked_reason(self, text=None):
        """
        把命中语翻译成原因：'tamamori'（魂守不足）/ 'wounded'（负伤）/ ''（没有）。

        要把拦截时抓到的那句原文传进来。以前这里自己再读一次界面，
        可调用方已经先把提示框关了，读到的永远是空，最后全按「负伤」兜底——
        魂守不足被当成负伤，跑去入浴界面找伤员（2026-12-14 真机撞到）。
        """
        t = self.blocked_text() if text is None else text
        if not t:
            return ""
        if "魂守" in t or "祭壇で" in t:
            return "tamamori"
        return "wounded"

    def visible_texts(self, limit=18):
        """当前界面上能看到的所有文字，出问题时写进日志方便对结构"""
        return (self.scene_probe(limit) or {}).get("texts", "")

    def _dismiss_hint(self):
        """
        点掉当前提示框（负伤/资源不足这类）。返回是否确认关掉了。

        1.9.4：以前三种打法各试一次就完事，也没打日志，关不掉的时候外面完全看不见。
        现在逐个打法等一会儿确认，关不掉就把状态写进日志——负伤弹窗关不掉的话，
        后面所有界面的返回键都会被它短路，卡在哪儿都退不出来。
        """
        # 负伤/条件不足这类提示挂在 Canvas/Info，不归 Canvas/Confirm 管，先处理它
        if self.info_open():
            return self.close_info()
        if not self.confirm_open():
            return True
        self.log("      关提示框…")
        for how in ("tap", "坐标", "handler"):
            if how == "tap":
                self.tap_button("scene/Canvas/Confirm/all/over/btns/okBtn")
            elif how == "坐标":
                okb = self.find_by_handler("ConfirmOK")
                if okb:
                    self.click(okb[0], "关闭提示")
                else:
                    continue
            else:
                self.call("Buttons", "ConfirmOK")
            for _ in range(6):
                self.wait_ms(300)
                if not self.confirm_open():
                    self.log(f"      提示框关掉了（{how}）")
                    return True
        self.log(f"      ⚠ 提示框关不掉，界面={self.screen_label()}")
        return False

    def start_battle(self):
        """Team 界面点出阵（handler+真实点击双保险，并校验是否开打）"""
        # 注意：不做任何「强制跳转」类清理！战斗/结算进行中绝不能干预。
        if not self.ui_active("Team"):
            self.log(f"      当前不在编队界面，界面={self.screen_label()}")
            return False

        for attempt in range(1, 4):
            if not self.is_active(P_TEAM_START):
                self.log(f"      出阵按钮不可点（attempt {attempt}）")
                self.wait_ms(2000)
                continue

            # handler + 真实点击
            self.press(P_TEAM_START)
            self.click(P_TEAM_START, f"出阵#{attempt}")
            # 负伤提示可能一闪而过（点了出阵才弹、弹完自己关），所以连查几秒
            block = ""
            for _ in range(8):
                self.wait_ms(400)
                block = self.blocked_text()
                if block:
                    break
            if block:
                self.log(f"      ⚠ 出阵被拦下：{block}")
                self._dismiss_hint()
                return self.blocked_reason(block) or "wounded"

            if self.ui_active("ConfirmGamen") or self.find_by_handler("ConfirmOK"):
                self.log("      确认弹窗 -> OK")
                self.call("Buttons", "ConfirmOK")
                self.wait_ms(2500)

            for _ in range(6):
                if self.battle_started():
                    return True
                self.wait_ms(2000)

            # 检查是不是「出阵条件不满足」（负伤等），再查资源不足
            block = self.blocked_text()
            if block:
                self.log(f"      ⚠ 出阵被拦下：{block}")
                self._dismiss_hint()
                return self.blocked_reason(block) or "wounded"

            short = self.shortage_text()
            if short:
                self.log(f"      ⚠ 疑似资源不足: {short}")
                self._dismiss_hint()
                return "shortage"

            self.log(f"      第 {attempt} 次出阵后战斗未开始，界面={self.screen_label()}")

        # 三次都没开打：把界面文字写进日志，下次能直接看弹窗到底写了什么
        self.log(f"      !! 出阵一直没开打，界面文字：{self.visible_texts()}")
        return False

    def progress(self):
        try:
            return self.js("__gt.progressText()")
        except Exception:
            return ""

    def battle_state(self):
        try:
            return self.js("""() => {
              const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
              const out = {};
              for (const n of ['Battle','Result','chapterEnd','ConfirmGamen','Team','StageSelect']) {
                const c = ui.getChildByName(n);
                out[n] = c ? !!c.activeInHierarchy : null;
              }
              return out;
            }""")
        except Exception:
            return {}

    def press_approval(self):
        """
        点「任務報告書」的「承認する」。

        优先调用 ResultGamen.Approval()（按钮本身调的函数，最准），
        避免按文字向上找祖先时点到容器上的其它按钮、反而把别的界面调出来。
        按文字找仅作兜底。
        """
        r = self.call("ResultGamen", "Approval")
        if r.get("ok"):
            return True

        # 兜底 1：按坐标点报告纸右下的「承認する」
        try:
            vr = self.js("()=>__gt.viewportRect()")
            if vr:
                self.mouse_click(vr[0] + (vr[2] - vr[0]) * 0.86,
                                      vr[1] + (vr[3] - vr[1]) * 0.855)
                return True
        except Exception:
            pass

        # 兜底 2：按文字找，但要求该祖先按钮确实绑定了 clickEvents
        for label in ("承認", "確認"):
            try:
                hits = self.js("(t)=>__gt.findByLabelStrict(t)", label)
            except Exception:
                hits = []
            if hits:
                self.click(hits[0]["path"], f"{label}する")
                return True
        return False

    def wait_battle_start(self, timeout=180, stop_check=None):
        """等战斗真正开始（战斗界面 / 加载进度 / 报告 任一出现）"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.checkpoint(stop_check)
            bs = self.battle_state() or {}
            if bs.get("Battle") or bs.get("Result") or bs.get("chapterEnd"):
                return True
            if self.progress():
                return True
            self.wait_ms(1000)
        return False

    def run_battle(self, timeout=1500, on_tick=None, stop_check=None,
                   pause_check=None):
        """
        完整跑一场（可能含多段连续战斗）。

        严格规则：
          - 战斗过程中：不做任何操作（不点屏幕、不点進軍、不跳结算）
          - 只有「任務報告書」渲染完成后，点一次「承認する」
          - 点完不做别的，等界面自己出现「荘園に帰還 / 続けて任務へ」
          - 收到 stop_check 为真时立即中断，返回 'stopped'
          - 收到 pause_check 为真时立刻停手（不再点承認），返回 'paused'，
            这一场由游戏自己打完，停在结算界面等恢复

        返回 'chapterend' / 'stage' / 'no_start' / 'timeout' / 'hang' / 'stopped' / 'paused'
        """
        # 1) 先确认战斗真的开始了
        started = self.wait_battle_start(180, stop_check=stop_check)
        if not started:
            self.log("      战斗未开始（可能会话/资源问题）")
            return "no_start"

        t0 = time.time()
        last_log = -99
        approvals = 0
        last_click = 0.0
        last_sig = None
        last_change = time.time()
        seen_result_false = False   # 本轮是否见过 Result 消失（用于排除残留）
        last_diag = 0.0             # 诊断日志上次打印时间（绝对时间戳）
        seen_battle = False         # 是否真的看到过战斗进行中
        seen_stage = 0              # 连续看到 StageSelect 的次数

        while time.time() - t0 < timeout:
            # 用户点了「停止」：抛 StopRequested，由 worker 统一收尾
            if self._cancel_check() is not None or stop_check is not None:
                self.checkpoint(stop_check)
            # 用户点了「暂停」：立刻停手，这一场交给游戏自己打完
            if pause_check is not None and pause_check():
                self.log("      收到暂停：停手，这一场让它自己打完")
                return "paused"

            bs = self.battle_state() or {}
            if bs.get("chapterEnd"):
                # 刚开打就出现 chapterEnd 一定是残留，忽略
                if approvals > 0 or (time.time() - t0) > 30:
                    return "chapterend"

            # 战斗真的在跑（有战斗层或进度）才算“见过战斗”
            if bs.get("Battle") or self.progress():
                seen_battle = True
                seen_stage = 0

            if self.ui_active("StageSelect"):
                # 关键：进战斗的瞬间 StageSelect 层还没销毁，
                # 必须「见过战斗」或已经过了 25 秒，才认定真的回到了选关界面。
                if seen_battle or (time.time() - t0) > 25:
                    seen_stage += 1
                    if seen_stage >= 2:
                        self.log("      已回到选关界面，本轮结束")
                        return "stage"
                else:
                    self.log("      检测到 StageSelect 层（可能还在过渡），继续等待")
                self.wait_ms(1500)
                continue

            # 任务结束界面已出现（纯文字判断）-> 绝不再点確認/承認
            try:
                if (approvals > 0 or (time.time() - t0) > 30) and \
                   (self.js("(t)=>__gt.hasLabelText(t)", "任務を終え") or
                        self.js("(t)=>__gt.hasLabelText(t)", "続けて任務")):
                    return "chapterend"
            except Exception:
                pass

            sig = (bs.get("Battle"), bs.get("Result"), self.progress())
            if sig != last_sig:
                last_sig = sig
                last_change = time.time()

            # 关键：必须见过「Result 消失」才认为后面的 Result 是本轮的真实结算，
            # 否则会被上一轮残留的 Result 骗到，在战斗刚开始就点承認。
            if not bs.get("Result"):
                seen_result_false = True

            # 结算是否真的可操作：看 Result/decision 按钮区是否激活。
            # Result 节点在战斗过程中也可能挂着标签（地图进度等），只看标签会误判。
            try:
                report_shown = bool(self.js("()=>__gt.reportReady()"))
            except Exception:
                report_shown = False

            approve_ok = report_shown and (approvals > 0 or (time.time() - t0) > 30)

            if bs.get("Result") and approve_ok and self.result_ready(5):
                now = time.time()
                if now - last_click > 6:
                    if self.press_approval():
                        approvals += 1
                        last_click = now
                        self.log(f"      承認 #{approvals}（战斗第 {int(now - t0)} 秒）")
                        self.wait_ms(3000)
                        last_change = time.time()
                        continue

            # 加载/界面长时间毫无变化 -> 判定卡死，交给上层重启
            if time.time() - last_change > 150:
                self.log(f"      界面 {int(time.time()-last_change)}s 无变化，判定卡死")
                self.shot("hang")
                return "hang"

            # 诊断：Result 残留期间定期记录现场（间隔 60 秒，便于事后分析）
            if bs.get("Result") and not approve_ok:
                now_diag = time.time()
                if now_diag - last_diag >= 60:
                    last_diag = now_diag
                    try:
                        ready = self.result_ready(1)
                        self.log(f"      [诊断] Result残留 标签={ready} "
                                 f"Battle={bs.get('Battle')} prog={self.progress()!r} "
                                 f"耗时={int(now_diag - t0)}s")
                        self.shot("diag_result")
                    except Exception:
                        pass

            elapsed = int(time.time() - t0)
            if on_tick and elapsed - last_log >= 25:
                on_tick(elapsed, bs, self.progress())
                last_log = elapsed
            self.wait_ms(2000)
        return "timeout"

    def restart_from_home(self):
        """卡死恢复：不关浏览器，重新加载并回到主页，再走到戦場列表"""
        self.log("      卡死恢复：重新加载 -> 主页 -> 戦場列表")
        try:
            if not self.boot():
                self.log("      重新加载后引擎未就绪")
                return False
            if not self.to_home():
                self.log("      重新加载后未进 Home")
                return False
            if not self.to_stage_select():
                self.log("      重新加载后未进 StageSelect")
                return False
            return self.to_battle_list()
        except Exception as e:
            self.log(f"      恢复异常: {e}")
            return False

    def result_ready(self, timeout=45):
        """等结算界面文字渲染出来（刚出现时是空的）"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                n = self.js("""() => {
                  const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
                  const r = ui.getChildByName('Result');
                  if (!r) return 0;
                  let c = 0;
                  const walk = (x) => {
                    try { const l = x.getComponent(cc.Label); if (l && l.string && x.activeInHierarchy) c++; } catch (e) {}
                    if (x.children) for (const y of x.children) walk(y);
                  };
                  walk(r);
                  return c;
                }""")
            except Exception:
                n = 0
            if n and int(n) > 0:
                return True
            self.wait_ms(1000)
        return False

    # ---------- 结算 ----------
    def find_by_handler(self, handler):
        try:
            return self.js("(h)=>__gt.findByHandler(h)", handler)
        except Exception:
            return []

    def button_handlers(self):
        try:
            return self.js("__gt.buttonHandlers()")
        except Exception:
            return []


    def chapterend_buttons(self):
        """列出 chapterEnd 对话框里当前可点的按钮"""
        try:
            return self.js(r"""() => {
              const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
              const base = ui.getChildByName('chapterEnd');
              if (!base) return [];
              const pathOf = (node) => {
                const parts = []; let n = node;
                while (n && n.parent) { parts.unshift(n.name || '?'); n = n.parent; }
                return 'scene/' + parts.join('/');
              };
              const out = [];
              const walk = (n, d) => {
                if (!n || d > 6) return;
                const b = n.getComponent ? n.getComponent(cc.Button) : null;
                if (b && n.activeInHierarchy) {
                  out.push({ path: pathOf(n),
                             handlers: (b.clickEvents || []).map(e => e.handler) });
                }
                if (n.children) for (const c of n.children) walk(c, d + 1);
              };
              walk(base, 0);
              return out;
            }""")
        except Exception:
            return []

    def choose_stay(self):
        """
        任务结束界面的选择：
          左「荘園に帰還」= 回主界面（有倒计时，会强制返回）
          右「続けて任務へ」= 留在选关  ← 我们要点这个
        优先按文字找，再退回 handler。
        """
        for attempt in range(1, 7):
            if self.ui_active("StageSelect"):
                return True

            # 0) 先关掉「チャプター進行」这类挡路弹窗
            #    （它的关闭按钮是图片，只能按坐标点：画面正中偏下）
            try:
                if self.js("(p)=>__gt.pathActive(p)", "scene/Canvas/UI/chapterEnd/dicision"):
                    pass
                else:
                    r = self.js("()=>__gt.viewportRect()")
                    if r:
                        self.mouse_click((r[0] + r[2]) / 2,
                                              r[1] + (r[3] - r[1]) * 0.71)
                        self.wait_ms(1200)
            except Exception:
                pass

            # 1) 「続けて任務へ」= chapterEnd/dicision/stage，直接点节点的屏幕坐标
            try:
                xy = self.js("()=>__gt.clickXY('scene/Canvas/UI/chapterEnd/dicision/stage')")
                if xy:
                    self.log(f"      点「続けて任務へ」@({xy[0]:.0f},{xy[1]:.0f})")
                    self.mouse_click(xy[0], xy[1])
                    self.wait_ms(3500)
                    if self.ui_active("StageSelect"):
                        return True
                    continue
            except Exception:
                pass

            # 2) 退回按文字找
            for label in ("続けて任務", "続けて", "任務へ"):
                hits = []
                try:
                    hits = self.js("(t)=>__gt.findByLabelStrict(t)", label)
                except Exception:
                    hits = []
                if hits:
                    self.click(hits[0]["path"], f"続けて任務へ(#{attempt})")
                    self.wait_ms(3500)
                    if self.ui_active("StageSelect"):
                        return True
                    break

            if self.ui_active("StageSelect"):
                return True

            # 2) 退回 handler 方式 —— 只用鼠标点击，不调用该界面的组件函数
            paths = self.find_by_handler("ChapterEndStageBtn")
            if paths:
                self.click(paths[0], f"ChapterEndStageBtn(#{attempt})")
                self.wait_ms(3000)
                continue

            # 3) 兜底：点对话框里任意按钮
            btns = self.chapterend_buttons()
            if btns:
                self.log(f"      按文字没找到，点对话框按钮: {[b['handlers'] for b in btns]}")
                self.click(btns[0]["path"], "chapterEnd任意")
                self.wait_ms(3000)
                continue

            self.wait_ms(1500)

        return self.ui_active("StageSelect")

    def settle_to_list(self, max_tries=5, force_refresh=False,
                       entry="junreki", chapter_title="", chapter_sub="",
                       stop_check=None):
        """
        把游戏拉回「关卡列表」。
        以前这里固定跑净化巡历第一话，刷曜日任務时永远找不到「はじまりの旅」章节卡片，
        白等好几分钟；现在按 entry + 话 回到对应列表。
        force_refresh=True 时即使已在列表也重建一次（应对滚动位置错乱）。
        stop_check 为真时立刻退出，别让用户按了停止还在那儿导航。
        """
        def back_to_list():
            if entry == "weekday":
                return self.open_weekday(stop_check=stop_check)
            return self.to_battle_list(entry=entry, chapter_title=chapter_title,
                                       chapter_sub=chapter_sub, stop_check=stop_check)

        for i in range(max_tries):
            self.checkpoint(stop_check)
            if self.ui_active("StageSelect"):
                if force_refresh:
                    self.log(f"      settle{i}: 强制刷新列表")
                    if back_to_list():
                        return True
                    force_refresh = False
                    continue
                st = self.js("__gt.stageState()") or {}
                cards = self.js("__gt.cards()") or []
                if st.get("type") == 2 and len(cards) > 0:
                    return True
                if back_to_list():
                    return True
                continue

            bs = self.battle_state()
            if bs.get("chapterEnd"):
                self.log(f"      settle{i}: 处理 chapterEnd")
                if self.choose_stay():
                    return True
                continue
            if bs.get("Result") or bs.get("Battle") or self.progress():
                # 战斗/结算没走完 -> 交给 run_battle 正常跑完，绝不乱点
                self.log(f"      settle{i}: 战斗流程未结束，交给 run_battle")
                out = self.run_battle(timeout=1200, stop_check=stop_check)
                if out == "chapterend":
                    if self.choose_stay():
                        return True
                elif out == "stage":
                    return True
                elif out == "hang":
                    if not self.restart_from_home():
                        return False
                continue
            if bs.get("Home"):
                self.log(f"      settle{i}: 从 Home 出发")
                self.to_stage_select(stop_check=stop_check)
                continue

            # 其它情况：尝试回 Home 再出发
            self.log(f"      settle{i}: 界面={self.screen_label()} 尝试回 Home")
            self.to_home(stop_check=stop_check)
            self.to_stage_select(stop_check=stop_check)
        return False
