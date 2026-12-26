"""从 Game 精准拆出的 CoreMixin；点击、按键、JS、跳转和等待统一经 CoreMixin 取消检查。"""

import time
import re

import run_control
from gamebot import *
from gamebot import _norm_text, _sub_features


class CoreMixin:

    def __init__(self, page, log=print):
        self.page = page
        self.log = log
        # 最近一次 click_card_smart 收集到的卡片，失败时用来判断「列表本身是空的」
        self._last_cards = []
        # 当前战场列表属于哪个入口/哪一话，用来判断要不要重新导航
        self._battle_list_of = None
        self._chapter_list_of = None      # 当前章节列表属于哪个入口
        # 上次「卡在别的界面退不出来」而重载页面的时间，用来防一分钟内反复重载
        self._home_reload_at = 0.0

    # ---------- 基础 ----------
    def _cancel_check(self):
        """由 worker 在构造后注入取消回调；没有回调的独立使用仍可正常工作。"""
        return getattr(self, "cancel_check", None)

    def checkpoint(self, stop_check=None):
        run_control.checkpoint(self._cancel_check() if stop_check is None else stop_check)

    def wait_ms(self, ms, stop_check=None):
        run_control.wait_ms(self.page, ms, self._cancel_check() if stop_check is None else stop_check)

    def mouse_click(self, x, y, **kwargs):
        self.checkpoint()
        return self.page.mouse.click(x, y, **kwargs)

    def mouse_move(self, x, y, **kwargs):
        self.checkpoint()
        return self.page.mouse.move(x, y, **kwargs)

    def mouse_down(self, **kwargs):
        self.checkpoint()
        return self.page.mouse.down(**kwargs)

    def mouse_up(self):
        # 只负责释放，不能再检查取消：finally 中必须把已按下的键松开。
        return self._release_mouse_raw()

    def key_down(self, key):
        self.checkpoint()
        return self.page.keyboard.down(key)

    def key_up(self, key):
        # 与 mouse_up 相同，收尾释放不能被取消异常截断。
        try:
            return self.page.keyboard.up(key)
        except Exception:
            return None

    def key_press(self, key, **kwargs):
        self.checkpoint()
        return self.page.keyboard.press(key, **kwargs)

    def key_type(self, text, **kwargs):
        self.checkpoint()
        return self.page.keyboard.type(text, **kwargs)

    def goto(self, url, **kwargs):
        self.checkpoint()
        result = self.page.goto(url, **kwargs)
        self.checkpoint()
        return result

    def js(self, expr, arg=None):
        self.checkpoint()
        if arg is None:
            result = self.page.evaluate(expr)
        else:
            result = self.page.evaluate(expr, arg)
        self.checkpoint()
        return result

    def screens(self):
        try:
            return self.js("__gt.screens()")
        except Exception:
            return []

    def ui_active(self, name):
        try:
            return self.js("(n)=>__gt.uiActive(n)", name)
        except Exception:
            return False

    # 界面名 -> 人话。日志里直接打这个，出问题一眼看出卡在哪。
    SCREEN_CN = {
        "home": "主页", "title": "标题画面", "stage": "选关", "team": "编队",
        "select": "选人", "bath": "入浴", "battle": "战斗中", "result": "战斗报告书",
        "chapter_end": "章末界面", "loading": "加载中", "unknown": "认不出来",
    }
    LAYER_CN = {"entry": "入口菜单", "chapter": "章节列表", "battle": "战场列表",
                "weekday": "曜日任務列表"}

    def snapshot(self):
        """
        当前界面快照，一次 JS 调用拿全。

        为什么要它：以前每个地方各写一句 ui_active("Home") / ui_active("StageSelect")，
        判断散在七八处，谁都不完整——「停在编队」「被提示框挡着」「还在打」分不清，
        于是只能一股脑回主页，碰到不认识的子界面白等 80 秒（PROGRESS 坑 #30、#34）。

        返回 dict：
          screen   home / title / stage / team / select / bath / battle
                   / result / chapter_end / loading / unknown
          layer    stage 停在哪一层：entry / chapter / battle / weekday，其余为 None
          blocked  confirm / info / None —— 这俩框是全屏遮罩，开着时游戏按钮全短路
          busy     没有已知界面但有 UI 层，多半在加载/过渡
          raw      Canvas/UI 下当前激活的层名，出问题时打日志用
        """
        try:
            raw = self.js("(p)=>__gt.snap(p)", self.WEEKDAY_RE.pattern) or {}
        except Exception:
            raw = {}
        if not raw:
            return {"screen": "unknown", "layer": None, "blocked": None,
                    "busy": False, "raw": []}

        blocked = "confirm" if raw.get("confirm") else ("info" if raw.get("info") else None)

        if raw.get("battle"):
            screen = "result" if raw.get("report") else "battle"
        elif raw.get("chapterEnd"):
            screen = "chapter_end"
        elif raw.get("result"):
            screen = "result"
        elif raw.get("team"):
            screen = "team"
        elif raw.get("select"):
            screen = "select"
        elif raw.get("bath"):
            screen = "bath"
        elif raw.get("stage"):
            screen = "stage"
        elif raw.get("home"):
            screen = "home"
        elif raw.get("top"):
            screen = "title"
        else:
            screen = "loading" if raw.get("ui") else "unknown"

        layer = None
        if screen == "stage":
            if raw.get("stageEntry"):
                layer = "entry"
            elif raw.get("stageType") == 2:
                layer = "battle"
            elif raw.get("weekday"):
                layer = "weekday"
            else:
                layer = "chapter"

        return {"screen": screen, "layer": layer, "blocked": blocked,
                "busy": screen in ("loading", "unknown"), "raw": raw.get("ui") or []}

    def screen_label(self, snap=None):
        """快照翻成人话：「选关/战场列表」「编队（被确认框挡着）」"""
        s = snap if snap is not None else self.snapshot()
        txt = self.SCREEN_CN.get(s.get("screen"), s.get("screen") or "?")
        if s.get("layer"):
            txt += "/" + self.LAYER_CN.get(s["layer"], s["layer"])
        if s.get("blocked"):
            txt += "（被%s挡着）" % ("确认框" if s["blocked"] == "confirm" else "提示框")
        return txt
    def buttons(self):
        try:
            return self.js("__gt.activeButtons()")
        except Exception:
            return []

    # ---------- 输入自检 ----------
    def _release_mouse_raw(self):
        """
        松开可能残留的鼠标左键。
        拖拽只发出了按下、抬起丢了（脚本被强杀、连接断开、down 之后抛异常），
        游戏会一直等那次触摸结束，之后所有点击都被吞掉——PROGRESS 第四节第 11 条。
        """
        try:
            self.page.mouse.up()
            return True
        except Exception:
            return False

    def release_mouse(self):
        """清理可能残留的按下状态；这是收尾动作，不因已取消而跳过。"""
        return self._release_mouse_raw()

    def frame_alive(self, seconds=1.0):
        """
        游戏帧数还在涨吗？
        True=在跑 / False=画面停了（窗口最小化、被完全遮挡）/ None=读不到。
        输入卡死时帧数照涨但点不动，靠这条把「冻住」和「点不动」分开。
        """
        try:
            f1 = self.js("()=>cc.director.getTotalFrames()")
            self.wait_ms(int(seconds * 1000))
            f2 = self.js("()=>cc.director.getTotalFrames()")
            if not isinstance(f1, (int, float)) or not isinstance(f2, (int, float)):
                return None
            return f2 > f1
        except Exception:
            return None

    def last_card_count(self):
        """最近一次 click_card_smart 看到的卡片数：0 说明列表本身就是空的"""
        return len(self._last_cards or [])

    def is_active(self, path):
        try:
            return self.js("(p)=>__gt.isActive(p)", path)
        except Exception:
            return False

    def call(self, comp, method, args=None):
        try:
            return self.js("([c,m,a])=>__gt.call(c,m,a)", [comp, method, args or []])
        except Exception as e:
            return {"ok": False, "why": str(e)}

    def shot(self, tag):
        try:
            SHOTS.mkdir(exist_ok=True)
            self.page.screenshot(path=str(SHOTS / f"{tag}.png"))
        except Exception:
            pass

    def click(self, path, label=""):
        try:
            pos = self.js("(p)=>__gt.clickXY(p)", path)
        except Exception:
            pos = None
        if not pos:
            self.log(f"      !! 无坐标 {path}")
            return False
        self.mouse_click(pos[0], pos[1])
        return True

    def press(self, path):
        try:
            return self.js("(p)=>__gt.press(p)", path)
        except Exception as e:
            return {"ok": False, "why": str(e)}



    # ---------- 启动 ----------
    def tap_center(self, bias=0.62):
        """点游戏画面中心偏下的位置（用于穿 TOUCH 启动页）"""
        try:
            r = self.js("()=>__gt.viewportRect()")
            if r:
                x = (r[0] + r[2]) / 2
                y = r[1] + (r[3] - r[1]) * bias
                self.mouse_click(x, y)
                return
        except Exception:
            pass
        self.mouse_click(505, 560)
    def tap_button(self, path, hold_ms=0):
        """
        真正“按一下”某个带 cc.Button 的节点。
        不走鼠标坐标（部分界面根本落不进去），也不用 press() 直接调 handler
        （会跳过按钮自己的按下/抬起状态，弹窗类按钮尤其不吃这套）。
        做法是构造 EventTouch 交给 Button 的 _onTouchBegan/_onTouchEnded。
        """
        try:
            ok = self.js(r"""(p) => {
              const n = __gt.byPath(p);
              if (!n || !n.activeInHierarchy) return false;
              const b = n.getComponent(cc.Button);
              if (!b) return false;
              const bb = n.getBoundingBoxToWorld();
              const t = new cc.Touch(bb.x + bb.width / 2, bb.y + bb.height / 2, 0);
              const e = new cc.Event.EventTouch([t], true);
              e.touch = t;
              try { b._onTouchBegan(e); } catch (err) {}
              try { b._onTouchEnded(e); } catch (err) {}
              return true;
            }""", path)
            if hold_ms:
                self.wait_ms(hold_ms)
            return bool(ok)
        except Exception:
            return False

    def tap_picker_item(self, index):
        """按选人列表里的第 index 项（同一层可能有多个同名节点，只能按序号取）"""
        try:
            return bool(self.js(r"""(i) => {
              const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
              const sel = ui.getChildByName('Select');
              const sv = sel && sel.getChildByName('scrollView');
              const content = sv && sv.getChildByName('view') && sv.getChildByName('view').getChildByName('content');
              const it = content && content.children[i];
              const wrap = it && it.getChildByName('UIselectBtn');
              if (!wrap || !wrap.activeInHierarchy) return false;
              // Button 组件挂在 UIselectBtn/btn 上，不是 UIselectBtn 本身
              const btn = wrap.getChildByName('btn') || wrap;
              const b = btn.getComponent(cc.Button);
              if (!b) return false;
              const bb = btn.getBoundingBoxToWorld();
              const t = new cc.Touch(bb.x + bb.width / 2, bb.y + bb.height / 2, 0);
              const e = new cc.Event.EventTouch([t], true);
              e.touch = t;
              try { b._onTouchBegan(e); } catch (err) {}
              try { b._onTouchEnded(e); } catch (err) {}
              return true;
            }""", int(index)))
        except Exception:
            return False

    def _wait_ui(self, name, timeout=5.0, stop_check=None):
        """等某个 UI 层出现；等不到就把当时停在哪写进日志，不要只丢一个 False"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.checkpoint(stop_check)
            if self.ui_active(name):
                self.wait_ms(500, stop_check)
                return True
            self.wait_ms(400, stop_check)
        ok = self.ui_active(name)
        if not ok:
            self.log("      ⚠ 等「%s」没等到（%.0f 秒），当前界面：%s"
                     % (name, timeout, self.screen_label()))
        return ok
    # ---------- 魂守（出阵时数量不足） ----------
    # 耐久决定档位（实测）：20 = 小魂守，50 = 中魂守，>=100 = 大魂守
    TAMAMORI_SMALL_DURA = 20
    TAMAMORI_MID_DURA = 50

    def _tamamori_js(self, expr, arg=None):
        return self.js(expr, arg) if arg is not None else self.js(expr)

    def tamamori_items(self):
        """读当前魂守选择列表：返回 [{i, dura, count, kind}]，读不到返回 []"""
        try:
            raw = self.js(r"""() => {
              const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
              const sel = ui.getChildByName('Select');
              const content = sel && sel.getChildByName('scrollView')
                                && sel.getChildByName('scrollView').getChildByName('view')
                                && sel.getChildByName('scrollView').getChildByName('view').getChildByName('content');
              if (!content) return null;
              const out = [];
              content.children.forEach((it, i) => {
                const box = it.getChildByName('UIselectBtn');
                if (!box || !box.activeInHierarchy) return;
                const numOf = (n) => {
                  if (!n) return null;
                  const walk = (x) => {
                    if (!x) return null;
                    for (const c of x.getComponents(cc.Component)) {
                      if (typeof c.num === 'number') return c.num;
                    }
                    if (x.children) for (const c of x.children) { const v = walk(c); if (v !== null) return v; }
                    return null;
                  };
                  return walk(n);
                };
                const dura = numOf(box.getChildByName('numberUp'));
                const count = numOf(box.getChildByName('timeLimit'));
                out.push({i, dura, count});
              });
              return out;
            }""")
        except Exception:
            return []
        rows = []
        for r in raw or []:
            dura, count = r.get("dura"), r.get("count")
            if dura is None or count is None:
                continue
            kind = ("small" if dura <= self.TAMAMORI_SMALL_DURA
                    else "mid" if dura <= self.TAMAMORI_MID_DURA else "big")
            rows.append({"i": r["i"], "dura": dura, "count": count, "kind": kind})
        return rows

    def tamamori_open(self, plate=0):
        """在编队界面点第 plate 个妖怪的魂守按钮，打开选择列表"""
        try:
            ok = self.js(r"""(idx) => {
              const team = __gt.byPath('scene/Canvas/UI/Team/plateDataParent');
              const pl = team && team.children[idx];       // 子节点本身就是 plateInfo
              const n = pl && pl.getChildByName('tamamori');
              if (!n) return false;
              const b = n.getComponent(cc.Button);
              if (!b) return false;
              const bb = n.getBoundingBoxToWorld();
              const t = new cc.Touch(bb.x + bb.width / 2, bb.y + bb.height / 2, 0);
              const e = new cc.Event.EventTouch([t], true);
              e.touch = t;
              try { b._onTouchBegan(e); } catch (err) {}
              try { b._onTouchEnded(e); } catch (err) {}
              return true;
            }""", int(plate))
        except Exception:
            return False
        return bool(ok) and self._wait_ui("Select", 4)

    def tamamori_tap_item(self, index):
        """点列表里第 index 项（点下去就装上）"""
        try:
            return bool(self.js(r"""(i) => {
              const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
              const content = ui.getChildByName('Select').getChildByName('scrollView')
                                .getChildByName('view').getChildByName('content');
              const it = content && content.children[i];
              const box = it && it.getChildByName('UIselectBtn');
              const btn = box && (box.getChildByName('btn') || box);
              const b = btn && btn.getComponent(cc.Button);
              if (!b) return false;
              const bb = btn.getBoundingBoxToWorld();
              const t = new cc.Touch(bb.x + bb.width / 2, bb.y + bb.height / 2, 0);
              const e = new cc.Event.EventTouch([t], true);
              e.touch = t;
              try { b._onTouchBegan(e); } catch (err) {}
              try { b._onTouchEnded(e); } catch (err) {}
              return true;
            }""", int(index)))
        except Exception:
            return False

    def tamamori_tap_all(self):
        """点「全員」（一键装备开关）"""
        ok = self.tap_button("scene/Canvas/UI/Select/flagBtn")
        self.wait_ms(600)
        return ok

    def equip_tamamori(self, allow_all=True, order="count", kind_order=None):
        """
        出阵被「魂守不足」拦下时用。

        order：
          "count"（默认）：小/中魂守里挑所持最多的那一款 —— 老行为
          "kind"        ：按 kind_order 的顺序来（默认 小 → 中），
                          该档里再挑所持最多的那款；这一档没货才看下一档
        kind_order：只有 order="kind" 用得上，元素是 "small" / "mid"

        所持 > 6 → 走「全員」一键装备；否则逐个妖怪装。
        返回 True 表示至少动手装过（调用方可以再试一次出阵）。
        """
        kinds = [k for k in (kind_order or ("small", "mid")) if k in ("small", "mid")]
        # 换装不扣所持（打过一场才消耗），列表里的 count 装上后不会变少。
        # 所以这次自己记一份剩余额度，不然按种类会六只全挑小魂守。
        left = {}

        def _choose(cand):
            """从候选里按当前策略挑一款；额度用完的视为没货"""
            cand = [x for x in cand if left.get(x["i"], 0) > 0]
            if not cand:
                return None
            if order == "kind":
                for k in kinds:
                    same = [x for x in cand if x["kind"] == k]
                    if same:
                        return max(same, key=lambda x: left.get(x["i"], 0))
            return max(cand, key=lambda x: left.get(x["i"], 0))
        if not self._wait_ui("Team", 3):
            self.log("      不在编队界面，没法换魂守")
            return False
        if not self.tamamori_open(0):
            self.log("      打不开魂守选择列表")
            return False
        items = self.tamamori_items()
        cand = [x for x in items if x["kind"] in ("small", "mid") and x["count"] > 0]
        if not cand:
            self.log("      小/中魂守都没货，换不了")
            self.tap_button("scene/Canvas/UI/Select/ReturnBtn copy")
            return False
        for x in cand:
            left[x["i"]] = int(x["count"])
        best = _choose(cand)
        kind_name = {"small": "小魂守", "mid": "中魂守"}[best["kind"]]
        self.log(f"      挑了{kind_name}（耐久 {best['dura']}，所持 {best['count']}）")

        if allow_all and best["count"] > 6:
            self.tamamori_tap_all()
            self.log("      用了「全員」一键装备")
            self.tamamori_tap_item(best["i"])
            self.wait_ms(1500)
            if self.confirm_open():
                self._confirm_click("ok")
            self._wait_ui("Team", 3)
            return True

        # 逐个装：第 1 个妖怪的列表已经开着、也选好了，直接用这个列表装。
        # 以前这里没关列表就去循环，一开头发现「不在编队界面」（还在选人列表上）
        # 直接退出 → 逐个装了 0 个 → 明明有中魂守也没轮到它（真机撞到）。
        done = 0
        for plate in range(6):
            if plate == 0:
                choice = best
            else:
                if not self._wait_ui("Team", 3):
                    break
                if not self.tamamori_open(plate):
                    break
                items = self.tamamori_items()
                cand = [x for x in items if x["kind"] in ("small", "mid") and x["count"] > 0]
                choice = _choose(cand)
                if choice is None:
                    self.tap_button("scene/Canvas/UI/Select/ReturnBtn copy")
                    break
            _kn = {"small": "小魂守", "mid": "中魂守"}.get(choice["kind"], choice["kind"])
            self.log(f"      第 {plate + 1} 个 · {_kn}（这次还剩 {left.get(choice['i'], 0)} 个可用）")
            if not self.tamamori_tap_item(choice["i"]):
                self.log("      ⚠ 点魂守没反应")
                break
            self.wait_ms(1200)
            if self.confirm_open() and not self._confirm_click("ok"):
                self.log("      ⚠ 魂守确认框没点掉")
                break
            done += 1
            left[choice["i"]] = max(0, left.get(choice["i"], 0) - 1)
        self.log(f"      逐个装了 {done} 个妖怪")
        self._wait_ui("Team", 3)
        return done > 0
