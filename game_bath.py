"""从 Game 精准拆出的 BathMixin；点击、按键、JS、跳转和等待统一经 CoreMixin 取消检查。"""

import time
import re

import run_control
from gamebot import *
from gamebot import _norm_text, _sub_features


class BathMixin:

    # ---------- 入浴（负伤恢复） ----------
    P_BATH_BTN = "scene/Canvas/UI/mainMenu/bathBtn"
    BATH_SLOTS = ["scene/Canvas/UI/Bath/u/bathPlate",
                  "scene/Canvas/UI/Bath/u/bathPlate copy",
                  "scene/Canvas/UI/Bath/d/bathPlate",
                  "scene/Canvas/UI/Bath/d/bathPlate copy"]

    def bath_state(self):
        """
        读四个浴槽的状态。
        unlocked 只看 quickBtn：锁着的槽 SelectBtn 也是亮的，点下去会进购买界面，
        所以「能不能用」必须用 quickBtn 判断，不能看 SelectBtn。
        """
        try:
            return self.js(r"""() => {
              const root = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
              const bath = root.getChildByName('Bath');
              if (!bath) return null;
              const out = [];
              for (const grp of ['u', 'd']) {
                const g = bath.getChildByName(grp);
                if (!g) continue;
                for (const pl of g.children) {
                  const face = pl.getChildByName('face');
                  const quick = pl.getChildByName('quickBtn');
                  const sel = pl.getChildByName('SelectBtn');
                  const cd = pl.getChildByName('countdown');
                  let left = null;
                  if (cd && cd.activeInHierarchy) {
                    const g2 = (n) => {
                      const node = cd.getChildByName(n);
                      const l = node && node.getComponent(cc.Label);
                      return l && l.string ? parseInt(String(l.string), 10) : 0;
                    };
                    left = g2('hr') * 3600 + g2('min') * 60 + g2('sec');
                  }
                  out.push({path: 'scene/Canvas/UI/Bath/' + grp + '/' + pl.name,
                            soaking: !!(face && face.activeInHierarchy),
                            unlocked: !!(quick && quick.activeInHierarchy),
                            can_pick: !!(sel && sel.activeInHierarchy),
                            left: left});
                }
              }
              return out;
            }""")
        except Exception:
            return None

    def open_bath(self, timeout=12, stop_check=None):
        """回主页 → 点「入浴」 → 等 Bath 界面出现"""
        if self.ui_active("Bath"):
            return True
        if not self.to_home(stop_check=stop_check):
            return False
        # 入浴按钮在侧边菜单里：菜单没展开时它不在，直接按会白等两次 3 秒
        if not self.is_active(self.P_BATH_BTN):
            self.tap_button("scene/Canvas/UI/mainMenu/menuBtn")
            self.wait_ms(600)
        for act in (lambda: self.tap_button(self.P_BATH_BTN),
                    lambda: self.press(self.P_BATH_BTN),
                    lambda: (self.tap_button("scene/Canvas/UI/mainMenu/menuBtn"),
                             self.wait_ms(600),
                             self.tap_button(self.P_BATH_BTN))):
            act()
            if self._wait_ui("Bath", 3):
                break
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.checkpoint(stop_check)
            if self.ui_active("Bath"):
                self.wait_ms(600)
                return True
            self.wait_ms(500)
        self.log("      没能进入入浴界面")
        return False

    def bath_slots(self):
        """可用的空槽：已解锁 + 没人在泡（锁着的槽别碰，点 SelectBtn 会进购买界面）"""
        return [s for s in (self.bath_state() or []) if s["unlocked"] and not s["soaking"]]

    def bath_select_injured(self):
        """
        在「选人」界面挑最惨的一个。
        血条是 bar.width / red.width（满血两者相等），返回 {xy, ratio} 或 None。
        """
        data = self.js(r"""() => {
          const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
          const sel = ui.getChildByName('Select');
          if (!sel) return null;
          const sv = sel.getChildByName('scrollView');
          const content = sv && sv.getChildByName('view') && sv.getChildByName('view').getChildByName('content');
          if (!content) return null;
          const out = [];
          content.children.forEach((it, i) => {
            const btn = it.getChildByName('UIselectBtn');
            if (!btn || !btn.activeInHierarchy) return;
            // infoSpr2 亮着 = 这个角色正在泡（「入浴中」标记），不能再选
            const mark = btn.getChildByName('infoSpr2');
            if (mark && mark.activeInHierarchy) return;
            const hp = btn.getChildByName('hpBar');
            const red = hp && hp.getChildByName('red');
            const bar = hp && hp.getChildByName('bar');
            if (!red || !bar || !red.width) return;
            const pos = __gt.xyOfNode(btn);
            out.push({i: i, ratio: bar.width / red.width, xy: pos});
          });
          return out;
        }""")
        if not data:
            return None
        cand = [d for d in data if d.get("xy") and d["ratio"] < 0.95]
        if not cand:
            return None
        cand.sort(key=lambda d: d["ratio"])
        return cand[0]

    def bath_put_one(self, slot_path, stop_check=None):
        """往一个空槽里塞一个伤员；成功返回 True"""
        if not self.tap_button(slot_path + "/SelectBtn"):
            return False
        t0 = time.time()
        while time.time() - t0 < 8:
            self.checkpoint(stop_check)
            if self.ui_active("Select"):
                break
            self.wait_ms(400)
        if not self.ui_active("Select"):
            self.log("      点「选人」没打开列表")
            return False
        self.wait_ms(1200)      # 等列表把角色实例化出来
        # 排序面板要是开着，先关掉（该面板关掉后节点还在，但 gamen 全 off）
        if self.js("""() => {
              const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
              const op = ui.getChildByName('Option');
              const gm = op && op.getChildByName('gamen');
              return !!(gm && gm.activeInHierarchy);
            }"""):
            self.press("scene/Canvas/UI/Option/gamen/okBtn")
            self.wait_ms(1200)

        pick = self.bath_select_injured()
        if not pick:
            self.log("      列表里没有负伤的角色")
            self.press("scene/Canvas/UI/Select/ReturnBtn copy")
            self.wait_ms(800)
            return False

        self.log(f"      选了个伤得最重的（血量 {pick['ratio']*100:.0f}%）")
        if not self.tap_picker_item(pick["i"]):
            self.mouse_click(pick["xy"][0], pick["xy"][1])
        t0 = time.time()
        while time.time() - t0 < 10:
            self.checkpoint(stop_check)
            if self.ui_active("Bath"):
                self.wait_ms(600)
                return True
            self.wait_ms(500)
        self.log("      选完之后没回到入浴界面")
        return False
    def confirm_open(self) -> bool:
        """
        通用确认框是不是开着。
        注意：确认框挂在 Canvas/Confirm，**不在 Canvas/UI 下面**，
        所以 screens() 看不见它——以前就是因此把「弹了框」误判成「没反应」。
        """
        try:
            return bool(self.js(
                "() => { const c = __gt.byPath('scene/Canvas/Confirm');"
                " return !!(c && c.activeInHierarchy); }"))
        except Exception:
            return False

    def info_open(self) -> bool:
        """
        游戏那个信息提示框（Canvas/Info）是不是开着。

        负伤时那句「出陣の条件が整っていません 近江(負傷中)」挂在 Info/honbun 上，
        **不是** Canvas/Confirm，所以 confirm_open() 一直看不见它——
        1.9.4 之前所有「关提示框」的逻辑全都没落到这个框上。
        """
        try:
            return bool(self.js(
                "() => { const c = __gt.byPath('scene/Canvas/Info');"
                " return !!(c && c.activeInHierarchy); }"))
        except Exception:
            return False

    def close_info(self):
        """
        关掉 Canvas/Info 提示框。1.9.5 真机验证：InfoGamen.CloseBtn() 一次就关。

        这框开着的时候，游戏里各界面按钮的 handler 全被短路——TeamReturnBtn、
        ChapterBackBtn 都是「调得到、界面不动」，看着像退不出去，其实是它挡着。
        """
        if not self.info_open():
            return True
        self.log("      关 Info 提示框…")
        for how, act in (
            ("CloseBtn", lambda: self.call("InfoGamen", "CloseBtn")),
            ("Hide", lambda: self.call("InfoGamen", "Hide")),
            ("坐标", lambda: self.click("scene/Canvas/Info/cancelBtn", "关闭提示")),
            ("tap", lambda: self.tap_button("scene/Canvas/Info/cancelBtn")),
        ):
            try:
                act()
            except Exception:
                pass
            for _ in range(6):
                self.wait_ms(250)
                if not self.info_open():
                    self.log(f"      Info 提示框关掉了（{how}）")
                    return True
        self.log(f"      ⚠ Info 提示框关不掉，界面={self.screen_label()}")
        return False

    def _confirm_click(self, which="ok"):
        """点确认框的确定/取消；返回是否关掉了"""
        path = "scene/Canvas/Confirm/all/over/btns/%sBtn" % ("ok" if which == "ok" else "ng")
        # press() 调不动这个框（ConfirmOK 挂在好几个组件上，没一个真的执行），
        # 必须走按钮自己的触摸回调
        if not self.tap_button(path):
            self.press(path)
        for _ in range(10):
            self.wait_ms(400)
            if not self.confirm_open():
                return True
        return False

    def _slot_left(self, slot_path, state=None):
        for s in (state if state is not None else (self.bath_state() or [])):
            if s["path"] == slot_path:
                return s.get("left")
        return None

    def bath_accelerate(self, slot_path, stop_below_min=0, max_presses=3):
        """
        按加速：**用 1 个道具就把这个角色直接治好**（回满血、槽位立刻空出），
        不是把剩余时间一点点往下减，所以正常情况下按一次就结束。
        只有「剩余时间还高于 stop_below_min 分钟」时才按；max_presses 是防手滑的保险。
        先记下剩余时间，按完确认再比对——没生效就当失败，顺手取消确认框。
        """
        used = 0
        for _ in range(max(1, int(max_presses))):
            before = self._slot_left(slot_path)
            if not before:
                break
            if stop_below_min and before <= int(stop_below_min) * 60:
                break
            self.tap_button(slot_path + "/quickBtn")
            ok_open = False
            for _ in range(10):
                self.wait_ms(400)
                if self.confirm_open():
                    ok_open = True
                    break
            if not ok_open:
                self.log("      按加速没弹出确认框")
                break
            if not self._confirm_click("ok"):
                self._confirm_click("ng")
                self.log("      ⚠ 确认框脚本点不动，已取消（这槽继续自然泡）")
                break
            self.wait_ms(1200)
            after = self._slot_left(slot_path)
            if after is not None and after >= before - 60:
                self.log("      加速后剩余时间没明显变化，停止加速")
                break
            used += 1
            self.log(f"      加速成功，用了 {used} 个道具（角色已回满、槽已空出）")
            if after is None:
                break          # 角色已经治好，正常就该走到这里

        return used

    def bath_wait_free_slot(self, stop_check=None, timeout=6 * 3600,
                            accel_after_min=0, poll_s=0):
        """
        等一个空浴槽出来。返回 True = 现在能放人进去。

        为什么要这一步：四个槽全占着的时候，负伤角色连放都放不进去。
        以前直接停手记进度，得人自己回来看一眼再点开始；现在在这儿等着，
        哪个槽先空出来就返回，上层接着放人、加速、等恢复。

        等待期间只读节点、**不点任何按钮**。节奏跟 bath_wait_done 一致：
        入浴加速阈值 > 10 分钟就 10 分钟看一次，否则 1 分钟看一次
        （这个阈值管的是「按不按加速」，不是角色什么时候出来）。
        """
        step = float(poll_s) if poll_s else (600.0 if (accel_after_min or 0) > 10 else 60.0)
        t0 = time.time()
        last_log = 0.0
        while time.time() - t0 < timeout:
            self.checkpoint(stop_check)
            if not self.ui_active("Bath"):
                # 等的时间里游戏自己退了浴界面：重新进，别在别的界面上空读
                self.log("      等空槽时不在浴界面，重新进…")
                if not self.open_bath(stop_check=stop_check):
                    return False
                continue
            if self.bath_slots():
                return True
            if time.time() - last_log > 600:
                last_log = time.time()
                soaking = [s for s in (self.bath_state() or []) if s.get("soaking")]
                best = min([s.get("left") or 0 for s in soaking] or [0])
                self.log("      还在等空槽：%d 个在泡，最快还剩 %dh%dm"
                         % (len(soaking), best // 3600, best % 3600 // 60))
            try:
                self.wait_ms(int(step * 1000))
            except Exception:
                # 页面被关掉/连接断了：别在这空转，交回上层
                return False
        return False

    def bath_heal(self, accel_after_min=0, accel_max=1, stop_check=None):
        """
        把负伤角色放进浴槽。
        accel_after_min > 0 时，剩余时间超过这么多分钟才用加速（每次消耗 1 个道具）。
        返回：
          >0 = 放进去几个
          -1 = 连浴界面都没进去（多半卡在编队这类界面退不出来）
          -2 = 进了浴界面、有空槽，但人没放进去（选人那步失败）
           0 = 进了浴界面，但没有空槽（要么都在泡，要么没解锁）

        以前 -2 和 0 都返回 0，上层一律当成「四个槽都占着」去等空槽，
        可是槽明明是空的，等了个寂寞还反复重试（2026-12-14 真机撞到）。
        """
        if not self.open_bath(stop_check=stop_check):
            return -1
        put = 0
        for _ in range(4):
            free = self.bath_slots()
            if not free:
                self.log("      没有空槽了（要么都在泡，要么没解锁）")
                return put if put else 0
            slot = free[0]["path"]
            if not self.bath_put_one(slot, stop_check=stop_check):
                return put if put else -2
            put += 1
            # 刚放进去的这个槽，看剩余时间决定要不要加速
            left = self._slot_left(slot) or 0
            if accel_after_min > 0 and left > accel_after_min * 60:
                self.log(f"      剩余 {left//3600}h{left%3600//60}m，超过阈值，加速")
                self.bath_accelerate(slot, stop_below_min=accel_after_min,
                                     max_presses=accel_max)
        return put

    def bath_wait_done(self, stop_check=None, pause_check=None, timeout=6 * 3600,
                       accel_after_min=0):
        """
        等浴槽里的都泡完（负伤恢复）。每 1 分钟看一次，每 3 分钟报一行剩余时间。
        返回 True 表示没有在泡的了。
        """
        t0 = time.time()
        last_log = 0
        while time.time() - t0 < timeout:
            self.checkpoint(stop_check)
            if pause_check is not None and pause_check():
                if not pause_check():
                    pass
            st = self.bath_state() or []
            soaking = [s for s in st if s["soaking"]]
            if not soaking:
                return True
            if time.time() - last_log > 180:
                last_log = time.time()
                best = min((s["left"] or 0) for s in soaking)
                self.log(f"      还在泡：{len(soaking)} 个，最快还剩 "
                         f"{best//3600}h{best%3600//60}m{best%60}s")
            # 加速阈值超过 10 分钟时，没必要一分钟看一次（治愈本来就按小时算），
            # 改成 10 分钟一看，少折腾游戏界面
            step_s = 600 if (accel_after_min or 0) > 10 else 60
            self.wait_ms(step_s * 1000)
        return False
