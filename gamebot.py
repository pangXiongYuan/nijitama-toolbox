# -*- coding: utf-8 -*-
"""
gamebot.py —— にじたま 自动化驱动封装

已验证的流程：
  启动 -> Top -> StartBtn -> (新闻/登录奖励/教程 补齐) -> Home
       -> 出陣 DepartureBtn -> StageSelect
       -> 净化巡历 junrekiBtn
       -> 点章节卡片(はじまりの旅) -> 出现 物語/戦闘
       -> 点戦闘 battleBtn -> 戦場列表
       -> 点目标关卡卡片 -> Team 编队界面
       -> 点 ChapterStartBtn/startBtn 出阵 -> 战斗
"""
import os
import re
import shutil
import time
from pathlib import Path


import paths

HERE = paths.HERE
PROFILE = paths.PROFILE_DIR

# 浏览器偏好。自动 = Edge 优先（Windows 自带，基本不会缺席），其次 Chrome。
# 用户目录按浏览器分开，免得换浏览器把已经登录好的 profile 搅乱：
#   Chrome -> profile/        （老目录，登录态和篡改猴扩展都在这，所以沿用）
#   Edge   -> profile-edge/
#   自定义 -> profile-other/
BROWSERS = (
    ("auto", "自动（Edge 优先）"),
    ("edge", "Microsoft Edge"),
    ("chrome", "Google Chrome"),
    ("custom", "自定义（Chromium 内核）"),
)
PROFILE_EDGE = paths.HERE / "profile-edge"
PROFILE_OTHER = paths.HERE / "profile-other"


def profile_for(browser="auto") -> str:
    """按浏览器挑用户目录。Chrome 沿用老目录，老用户不用重新登录。"""
    b = (browser or "auto").lower()
    if b == "edge":
        return str(PROFILE_EDGE)
    if b in ("custom", "other"):
        return str(PROFILE_OTHER)
    if b == "auto":
        # 和 find_chrome 的顺序保持一致：Edge 在就用 Edge 的目录
        try:
            if find_chrome("edge"):
                return str(PROFILE_EDGE)
        except Exception:
            pass
    return str(PROFILE)


def profile_has_game_login(profile_dir):
    """
    只看这个用户目录里有没有存过游戏（nijitama）的登录 cookie。
    返回 True / False；cookie 文件读不了返回 None，调用方就别乱判断。
    """
    p = Path(str(profile_dir))
    for rel in ("Default/Network/Cookies", "Default/Cookies"):
        f = p / rel
        if not f.is_file():
            continue
        try:
            data = f.read_bytes().lower()
        except OSError:
            return None
        if b"nijitama" in data:
            return True
    return False
SHOTS = paths.SHOTS_DIR

SWITCH = "https://nijitama.app/switchSession/tamacolle"

# ============ 汉化容忍：关卡卡片匹配 ============
# 装了汉化插件后，关卡标题/副标题会变中文（地魂男児の生活 → 地魂男儿的生活，
# 戦場 其の四 → 战场 其之四）。所以不能直接比字符串，要提取特征再比。
_NUM_MAP = {
    "一": "1", "二": "2", "三": "3", "四": "4", "五": "5",
    "六": "6", "七": "7", "八": "8", "九": "9", "十": "10",
}


def _norm_text(s: str) -> str:
    """去掉空格和虚词，方便中日对照"""
    s = (s or "").replace("\u3000", "").replace(" ", "").replace("　", "")
    for ch in ("の", "之", "・", "－", "-", "the"):
        s = s.replace(ch, "")
    return s.lower()


def _sub_features(sub: str) -> tuple:
    """
    从副标题里抽关键信息：(数字, 类型集合)
    戦場 其の四 → ("4", {"battle"})
    战场 其之四  → ("4", {"battle"})
    高難度戦場 其の一 → ("1", {"battle", "hard"})
    """
    s = _norm_text(sub)
    num = None
    m = re.search(r"([一二三四五六七八九十]|\d+)", s)
    if m:
        num = _NUM_MAP.get(m.group(1), m.group(1))
    kind = set()
    if re.search(r"戦場|战场|戰場", s):
        kind.add("battle")
    if re.search(r"高難度|高难度|高難", s):
        kind.add("hard")
    if re.search(r"素材", s):
        kind.add("material")
    if re.search(r"クリア|通关|通關", s):
        kind.add("story")
    return num, kind


def card_match_score(want_title: str, want_sub: str, texts: list) -> int:
    """
    给「期望的关卡」和「实际卡片文字」打分，越高越像。
    同名关卡（武蔵国 江戸 有素材关和戦場关）靠副标题特征区分。
    """
    title = str(texts[0]) if texts else ""
    sub = str(texts[1]) if len(texts) > 1 else ""
    score = 0

    wt, at = _norm_text(want_title), _norm_text(title)
    if wt and at:
        if wt == at:
            score += 100
        elif wt in at or at in wt:
            score += 60

    if want_sub:
        if sub and _norm_text(sub) == _norm_text(want_sub):
            score += 50
        else:
            n1, k1 = _sub_features(want_sub)
            n2, k2 = _sub_features(sub)
            if n1 and n1 == n2:
                score += 25
            if k1 and k2:
                if k1 == k2:
                    score += 20
                elif k1 & k2:
                    score += 10
    return score


P_START = "scene/Canvas/UI/Top/StartBtn"
P_NEWS = "scene/Canvas/UI/newsParentHome/news/returnBtn"
P_DEPART = "scene/Canvas/UI/Home/DepartureBtn"
P_JUNREKI = "scene/Canvas/UI/StageSelect/topBtns/junrekiBtn"
P_BATTLE_TAB = "scene/Canvas/UI/StageSelect/scrollView/battleBtn"
P_STORY_TAB = "scene/Canvas/UI/StageSelect/scrollView/storyBtn"
P_CONTENT = "scene/Canvas/UI/StageSelect/scrollView/view/content"
P_TEAM_START = "scene/Canvas/UI/Team/ChapterStartBtn/startBtn"

# 选关界面顶部的副本入口：显示名 / 内部键 / topBtns 下的节点名
# 加新入口只要在这里加一行，读取和导航都会自动支持
ENTRIES = [
    ("净化巡历", "junreki", "junrekiBtn"),      # 浄化巡歴，分话
    ("四方山绘卷", "ayakashi", "ayakashiBtn"),  # あやかし討伐，进去标题是「四方山绘卷」
    ("夏日祭典", "summer", "specialBtn1"),      # 期間限定1，里面是夏日祭典的历年活动
    ("曜日任務", "weekday", "weekdayBtn"),      # 每天轮换，没有「话」这一层
]
ENTRY_NAME = {k: n for n, k, _ in ENTRIES}
ENTRY_NODE = {k: node for _, k, node in ENTRIES}
# 需要先选「话」再选关卡的入口；曜日任務入口点进去就是关卡列表
CHAPTERED = tuple(k for _, k, _ in ENTRIES if k != "weekday")

JS_LIB = r"""
window.__gt = {
  root() { return cc.director.getScene(); },
  gm() { return this.root().getChildByName('Managers').getChildByName('GameManager'); },
  bm() { return this.root().getChildByName('Managers').getChildByName('BattleManager'); },
  // 组件可能挂在 GameManager 或 BattleManager 上，两个都找
  comp(n) {
    const g = this.gm();
    if (g) { const c = g.getComponent(n); if (c) return c; }
    const b = this.bm();
    if (b) { const c = b.getComponent(n); if (c) return c; }
    return null;
  },
  byPath(path) {
    const parts = path.split('/').slice(1);
    let n = this.root();
    for (const p of parts) { if (!n) return null; n = n.getChildByName(p); }
    return n;
  },
  pathOf(node) {
    const parts = []; let n = node;
    while (n && n.parent) { parts.unshift(n.name || '?'); n = n.parent; }
    return 'scene/' + parts.join('/');
  },
  screens() {
    const ui = this.root().getChildByName('Canvas').getChildByName('UI');
    const out = [];
    for (const c of ui.children) if (c.activeInHierarchy) out.push(c.name);
    return out;
  },
  uiActive(name) {
    const ui = this.root().getChildByName('Canvas').getChildByName('UI');
    const n = ui.getChildByName(name);
    return !!(n && n.activeInHierarchy);
  },
  // 一次调用把「现在停在哪个界面」拍全，别在判定里东一句西一句地问。
  // 只读 activeInHierarchy，不滚动、不收集卡片（PROGRESS 第四节第 3、4 条的教训）。
  snap(wd) {
    const ui = this.root().getChildByName('Canvas').getChildByName('UI');
    const names = [];
    for (const c of ui.children) if (c.activeInHierarchy) names.push(c.name);
    const has = (n) => names.indexOf(n) >= 0;
    const act = (p) => { const n = this.byPath(p); return !!(n && n.activeInHierarchy); };
    const out = {
      ui: names,
      confirm: act('scene/Canvas/Confirm'),
      info: act('scene/Canvas/Info'),
      top: has('Top'), home: has('Home'), stage: has('StageSelect'),
      team: has('Team'), select: has('Select'), bath: has('Bath'),
      battle: has('Battle'), chapterEnd: has('chapterEnd'),
      result: has('Result') || has('ResultGamen'),
      stageType: null, stageCards: -1, stageEntry: false,
    };
    out.report = out.battle
      ? (() => { try { return !!this.reportReady(); } catch (e) { return false; } })()
      : out.result;
    if (out.stage) {
      try { const st = this.stageState() || {}; out.stageType = st.type; } catch (e) {}
      try { out.stageCards = (this.cards() || []).length; } catch (e) {}
      try { out.stageEntry = act('scene/Canvas/UI/StageSelect/topBtns') && out.stageCards === 0; }
      catch (e) {}
      // 曜日任務的关卡副标题是「X曜…」，一次带出去，省得 Python 端再问一遍
      try { out.weekday = !!(wd && this.hasCardSub(wd)); } catch (e) { out.weekday = false; }
    }
    return out;
  },
  isActive(p) { const n = this.byPath(p); return !!(n && n.activeInHierarchy); },
  activeButtons() {
    const out = [];
    const walk = (n) => {
      if (!n) return;
      if (n.getComponent && n.getComponent(cc.Button) && n.activeInHierarchy) out.push(this.pathOf(n));
      if (n.children) for (const c of n.children) walk(c);
    };
    walk(this.root());
    return out;
  },
  xyOfNode(n) {
    // 节点世界坐标 -> 画布像素
    const bb = n.getBoundingBoxToWorld();
    const vs = cc.view.getVisibleSize(), vp = cc.view.getViewportRect();
    const cx = vp.x + (bb.x + bb.width / 2) * cc.view.getScaleX();
    const cy = vp.y + (vs.height - (bb.y + bb.height / 2)) * cc.view.getScaleY();
    // 画布像素 -> 页面坐标（窗口放大/全屏时画布会被 CSS 缩放，必须换算）
    const cv = cc.game && cc.game.canvas;
    if (cv && cv.getBoundingClientRect) {
      const r = cv.getBoundingClientRect();
      const sx = cv.width ? r.width / cv.width : 1;
      const sy = cv.height ? r.height / cv.height : 1;
      return [r.left + cx * sx, r.top + cy * sy];
    }
    return [cx, cy];
  },
  // 页面可视尺寸（用于判断坐标是否在屏幕内）
  pageSize() { return [window.innerWidth, window.innerHeight]; },
  clickXY(path) { const n = this.byPath(path); return n ? this.xyOfNode(n) : null; },
  call(comp, method, args) {
    const c = this.comp(comp);
    if (!c) return { ok: false, why: 'no comp ' + comp };
    if (typeof c[method] !== 'function') return { ok: false, why: 'no method ' + method };
    try { const r = c[method].apply(c, args || []); return { ok: true, ret: (r && typeof r === 'object' ? '<obj>' : String(r)) }; }
    catch (e) { return { ok: false, why: 'throw: ' + e.message }; }
  },
  // 调用按钮的所有 handler（含 emit click）
  press(path) {
    const n = this.byPath(path);
    if (!n) return { ok: false, why: 'no node' };
    const btn = n.getComponent(cc.Button);
    const called = [];
    if (btn) {
      for (const ev of (btn.clickEvents || [])) {
        const tgt = ev.target || n;
        for (const c of (tgt.getComponents ? tgt.getComponents(cc.Component) : [])) {
          if (typeof c[ev.handler] === 'function') {
            let cn = '?'; try { cn = cc.js.getClassName(c); } catch (e) {}
            try { c[ev.handler].call(c, btn, {}); called.push(ev.handler + '@' + cn); }
            catch (e) { called.push('ERR@' + cn); }
          }
        }
      }
    }
    try { n.emit('click', btn); called.push('emit'); } catch (e) {}
    return { ok: true, called };
  },
  // 卡片算不算「这个页面上看得见」：游戏把选关的几页横着排在同一个 StageSelect 里，
  // 退回入口菜单后，曜日列表那一页只是被挪到屏幕右边（位置 x≈2000），节点仍然
  // activeInHierarchy，旧判断会把屏幕外的缓存卡片当成当前界面。
  // 屏幕坐标落在游戏可见矩形内横向范围，才算当前页的卡片；纵向不管，
  // 列表上下没露出来的卡片还要靠滚动收集。
  onScreenX(c) {
    if (!c || !c.activeInHierarchy) return false;
    try {
      const xy = this.xyOfNode(c), vr = this.viewportRect();
      return xy[0] >= vr[0] - 2 && xy[0] <= vr[2] + 2;
    } catch (e) { return false; }
  },
  cards() {
    const base = this.byPath('scene/Canvas/UI/StageSelect/scrollView/view/content');
    if (!base) return [];
    const out = [];
    for (const c of base.children) {
      if (!this.onScreenX(c)) continue;
      const texts = [];
      const walk = (n) => {
        try { const l = n.getComponent(cc.Label); if (l && l.string) texts.push(l.string); } catch (e) {}
        if (n.children) for (const x of n.children) walk(x);
      };
      walk(c);
      out.push(texts);
    }
    return out;
  },
  // 按标题精确匹配卡片（忽略空白差异）
  // 按 Label 文字找可点节点（含 Button 或带 Touch handler）
  findByLabel(text) {
    const out = [];
    const walk = (n, d) => {
      if (!n || d > 12) return;
      let lab = '';
      try { const l = n.getComponent(cc.Label); if (l) lab = l.string || ''; } catch (e) {}
      if (lab && lab.indexOf(text) >= 0 && n.activeInHierarchy) {
        let hasBtn = false, handlers = [];
        try {
          const b = n.getComponent(cc.Button);
          if (b) { hasBtn = true; handlers = (b.clickEvents || []).map(e => e.handler); }
        } catch (e) {}
        // 往上找最近的可点祖先
        let target = n;
        let guard = 0;
        while (target && !hasBtn && guard++ < 5) {
          target = target.parent;
          if (target) {
            try {
              const b2 = target.getComponent(cc.Button);
              if (b2) { hasBtn = true; handlers = (b2.clickEvents || []).map(e => e.handler); }
            } catch (e) {}
          }
        }
        if (hasBtn) out.push({ path: this.pathOf(target), label: lab, handlers });
      }
      if (n.children) for (const c of n.children) walk(c, d + 1);
    };
    walk(this.root(), 0);
    return out;
  },
  // 纯文字检测：任意激活 Label 包含该文字即返回 true（不要求按钮）
  hasLabelText(text) {
    let found = false;
    const walk = (n, d) => {
      if (!n || d > 12 || found) return;
      try {
        const l = n.getComponent(cc.Label);
        if (l && l.string && n.activeInHierarchy && l.string.indexOf(text) >= 0) {
          found = true;
          return;
        }
      } catch (e) {}
      if (n.children) for (const c of n.children) walk(c, d + 1);
    };
    walk(this.root(), 0);
    return found;
  },
  // 严格版：祖先按钮必须真的绑定了 clickEvents，避免点到容器上的别的按钮
  findByLabelStrict(text) {
    const out = [];
    const walk = (n, d) => {
      if (!n || d > 12) return;
      let lab = '';
      try { const l = n.getComponent(cc.Label); if (l) lab = l.string || ''; } catch (e) {}
      if (lab && lab.indexOf(text) >= 0 && n.activeInHierarchy) {
        let target = n, guard = 0, handlers = [], ok = false;
        while (target && guard++ < 6) {
          try {
            const b = target.getComponent(cc.Button);
            if (b) {
              handlers = (b.clickEvents || []).map(e => e.handler);
              if (handlers.length > 0) { ok = true; break; }
            }
          } catch (e) {}
          target = target.parent;
        }
        if (ok) out.push({ path: this.pathOf(target), label: lab, handlers });
      }
      if (n.children) for (const c of n.children) walk(c, d + 1);
    };
    walk(this.root(), 0);
    return out;
  },
  // 当前列表里的所有卡片（文字 + 屏幕坐标）
  // 先找标准容器；找不到就扫整个 StageSelect（跳过顶部菜单按钮区）
  cardList() {
    const std = 'scene/Canvas/UI/StageSelect/scrollView/view/content';
    const b = this.byPath(std);
    let cards = this._cardsUnder(b);
    if (cards.length) return cards;
    const ss = this.byPath('scene/Canvas/UI/StageSelect');
    if (!ss) return [];
    let best = [];
    const walk = (n, d, p) => {
      if (!n || d > 7) return;
      const path = p + '/' + (n.name || '?');
      if (path.indexOf('topBtns') >= 0) return;      // 顶部菜单不是关卡
      const cs = this._cardsUnder(n);
      if (cs.length > best.length) best = cs;
      if (n.children) for (const c of n.children) walk(c, d + 1, path);
    };
    walk(ss, 0, 'scene');
    return best;
  },
  // 诊断：列出 StageSelect 里所有“有多个子节点”的容器
  containers() {
    const ss = this.byPath('scene/Canvas/UI/StageSelect');
    if (!ss) return [];
    const out = [];
    const walk = (n, d, p) => {
      if (!n || d > 7) return;
      const path = p + '/' + n.name;
      if (n.children && n.children.length >= 3) {
        let act = 0;
        for (const c of n.children) if (c.activeInHierarchy) act++;
        out.push({ path, total: n.children.length, active: act });
      }
      if (n.children) for (const c of n.children) walk(c, d + 1, path);
    };
    walk(ss, 0, 'scene');
    return out.slice(0, 30);
  },
  _cardsUnder(base) {
    if (!base || !base.children) return [];
    const out = [];
    for (const c of base.children) {
      if (!this.onScreenX(c)) continue;
      const texts = [];
      const walk = (n) => {
        try { const l = n.getComponent(cc.Label); if (l && l.string) texts.push(l.string); } catch (e) {}
        if (n.children) for (const x of n.children) walk(x);
      };
      walk(c);
      // 关卡卡片至少有两行字（标题 + 条件），单个按钮不算
      if (texts.length >= 2) out.push({ texts, xy: this.xyOfNode(c) });
    }
    return out;
  },
  // 把指定标题的卡片滚到可视区（曜日任務关卡可能超出一屏）
  scrollToCardByTitle(title) {
    const norm = (s) => (s || '').replace(/[\s\u3000]+/g, '');
    const want = norm(title);
    const base = this.byPath('scene/Canvas/UI/StageSelect/scrollView/view/content');
    if (!base) return false;
    for (const c of base.children) {
      if (!c.activeInHierarchy) continue;
      const texts = [];
      const walk = (n) => {
        try { const l = n.getComponent(cc.Label); if (l && l.string) texts.push(l.string); } catch (e) {}
        if (n.children) for (const x of n.children) walk(x);
      };
      walk(c);
      if (!texts.length || norm(texts[0]) !== want) continue;
      let p = c.parent, sv = null;
      while (p) { try { sv = p.getComponent(cc.ScrollView); } catch (e) {} if (sv) break; p = p.parent; }
      if (sv && sv.scrollToNode) { sv.scrollToNode(c, 0.2); return true; }
      return false;
    }
    return false;
  },
  // 游戏画面在页面里的真实可见矩形（画布，不含黑边）
  viewportRect() {
    const cv = cc.game.canvas, r = cv.getBoundingClientRect();
    const sx = r.width / cv.width, sy = r.height / cv.height;
    const vp = cc.view.getViewportRect();
    return [r.left + vp.x * sx, r.top + vp.y * sy,
            r.left + (vp.x + vp.width) * sx, r.top + (vp.y + vp.height) * sy];
  },
  // 滚动列表所在的可视矩形（页面坐标）
  svRect() {
    return this.viewportRect();
  },
  // 某标题卡片中心的页面坐标（可加副标题进一步区分同名关卡）
  cardXY(title, sub) {
    const norm = (s) => (s || '').replace(/[\s\u3000]+/g, '');
    const want = norm(title);
    const subWant = norm(sub || '');
    const base = this.byPath('scene/Canvas/UI/StageSelect/scrollView/view/content');
    if (!base) return null;
    let fallback = null;
    for (const c of base.children) {
      if (!this.onScreenX(c)) continue;
      const texts = [];
      const w = (n) => {
        try { const l = n.getComponent(cc.Label); if (l && l.string) texts.push(l.string); } catch (e) {}
        if (n.children) for (const x of n.children) w(x);
      };
      w(c);
      if (!texts.length || norm(texts[0]) !== want) continue;
      const joined = norm(texts.slice(0, 3).join(''));
      if (subWant && joined.indexOf(subWant) >= 0) return this.xyOfNode(c);
      if (!fallback) fallback = this.xyOfNode(c);
    }
    return fallback;
  },
  // 找“关闭类”按钮的坐标（用来关掉挡住界面的弹窗/面板）
  findLabelXY(texts) {
    const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
    const want = Array.isArray(texts) ? texts : [texts];
    let hit = null;
    const walk = (n, d) => {
      if (!n || d > 9 || hit) return;
      if (n.activeInHierarchy) {
        try {
          const l = n.getComponent(cc.Label);
          if (l && l.string && want.indexOf(l.string) >= 0) {
            hit = { text: l.string, xy: this.xyOfNode(n) };
            return;
          }
        } catch (e) {}
      }
      if (n.children) for (const c of n.children) walk(c, d + 1);
    };
    walk(ui, 0);
    return hit;
  },
  // 节点是否激活（按绝对路径）
  pathActive(p) {
    const n = this.byPath(p);
    return n ? !!n.activeInHierarchy : false;
  },
  // 任务报告书是否已经展开（Result/FinalResult 只有报告书出现时才激活）
  reportReady() {
    const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
    const r = ui.getChildByName('Result');
    if (!r || !r.activeInHierarchy) return false;
    const f = r.getChildByName('FinalResult');
    return f ? !!f.activeInHierarchy : false;
  },
  // 章节结束的按钮区（chapterEnd/dicision）
  chapterChoiceReady() {
    return this.pathActive('scene/Canvas/UI/chapterEnd/dicision');
  },
  // 扫描列表里所有「激活」的卡片，看有没有副标题匹配正则（不滚动，便宜）
  hasCardSub(pattern) {
    const re = new RegExp(pattern);
    const base = this.byPath('scene/Canvas/UI/StageSelect/scrollView/view/content');
    if (!base) return false;
    for (const c of base.children) {
      // 退回入口菜单后旧卡片还在（inactive，或者整页被挪到屏幕外），只认当前可见页里的
      if (!this.onScreenX(c)) continue;
      const texts = [];
      const w = (n) => {
        try { const l = n.getComponent(cc.Label); if (l && l.string) texts.push(l.string); } catch (e) {}
        if (n.children) for (const x of n.children) w(x);
      };
      w(c);
      for (let i = 1; i < Math.min(texts.length, 4); i++) {
        if (re.test(texts[i])) return true;
      }
    }
    return false;
  },
  // 找包含指定文字的标签，返回坐标（用于点菜单里带「曜」的入口卡片）
  findLabelContains(text) {
    const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
    let hit = null;
    const walk = (n, d) => {
      if (!n || d > 10 || hit) return;
      if (n.activeInHierarchy) {
        try {
          const l = n.getComponent(cc.Label);
          if (l && l.string && l.string.indexOf(text) >= 0) {
            hit = { text: l.string, xy: this.xyOfNode(n) };
            return;
          }
        } catch (e) {}
      }
      if (n.children) for (const c of n.children) walk(c, d + 1);
    };
    walk(ui, 0);
    return hit;
  },
  findCardByTitle(title) {
    const norm = (s) => (s || '').replace(/[\s\u3000]+/g, '');
    const want = norm(title);
    const base = this.byPath('scene/Canvas/UI/StageSelect/scrollView/view/content');
    if (!base) return null;
    for (const c of base.children) {
      if (!this.onScreenX(c)) continue;
      const texts = [];
      const walk = (n) => {
        try { const l = n.getComponent(cc.Label); if (l && l.string) texts.push(l.string); } catch (e) {}
        if (n.children) for (const x of n.children) walk(x);
      };
      walk(c);
      if (texts.length && norm(texts[0]) === want) {
        const btn = (c.children && c.children.length) ? c.children[0] : c;
        return { xy: this.xyOfNode(btn), texts };
      }
    }
    return null;
  },
  findCardXY(keywords) {
    const base = this.byPath('scene/Canvas/UI/StageSelect/scrollView/view/content');
    if (!base) return null;
    for (const c of base.children) {
      if (!this.onScreenX(c)) continue;
      const texts = [];
      const walk = (n) => {
        try { const l = n.getComponent(cc.Label); if (l && l.string) texts.push(l.string); } catch (e) {}
        if (n.children) for (const x of n.children) walk(x);
      };
      walk(c);
      if (keywords.every(k => texts.some(t => t.indexOf(k) >= 0))) {
        const btn = (c.children && c.children.length) ? c.children[0] : c;
        return { xy: this.xyOfNode(btn), texts };
      }
    }
    return null;
  },
  toggles() {
    return {
      story: this.isActive('scene/Canvas/UI/StageSelect/scrollView/storyBtn'),
      battle: this.isActive('scene/Canvas/UI/StageSelect/scrollView/battleBtn'),
    };
  },
  // 加载进度（形如 77.3%）
  progressText() {
    let out = '';
    const ui = this.root().getChildByName('Canvas');
    const walk = (n) => {
      if (!n || out) return;
      try {
        const l = n.getComponent(cc.Label);
        if (l && l.string && n.activeInHierarchy && l.string.indexOf('%') >= 0) out = l.string;
      } catch (e) {}
      if (n.children) for (const c of n.children) walk(c);
    };
    walk(ui);
    return out;
  },
  stageState() {
    const c = this.comp('StageSelectGamen');
    if (!c) return null;
    return { type: c.selectChapterType, battleChapter: c.battleChapter,
             syutsujin: c.syutsujin, isDetail: c.isDetail, group: c.selectedChapterGroupID };
  },
  // 按 handler 名找当前激活的按钮
  findByHandler(handler) {
    const out = [];
    const walk = (n) => {
      if (!n) return;
      const b = n.getComponent ? n.getComponent(cc.Button) : null;
      if (b && n.activeInHierarchy) {
        const hs = (b.clickEvents || []).map(e => e.handler);
        if (hs.indexOf(handler) >= 0) out.push(this.pathOf(n));
      }
      if (n.children) for (const c of n.children) walk(c);
    };
    walk(this.root());
    return out;
  },
  // 列出当前所有激活按钮及其 handler
  buttonHandlers() {
    const out = [];
    const walk = (n) => {
      if (!n) return;
      const b = n.getComponent ? n.getComponent(cc.Button) : null;
      if (b && n.activeInHierarchy) {
        out.push({ path: this.pathOf(n),
                   handlers: (b.clickEvents || []).map(e => e.handler) });
      }
      if (n.children) for (const c of n.children) walk(c);
    };
    walk(this.root());
    return out;
  },
};
"""


from game_core import CoreMixin
from game_nav import NavMixin
from game_bath import BathMixin
from game_battle import BattleMixin


class Game(CoreMixin, NavMixin, BathMixin, BattleMixin):
    """保留原入口：导航、入浴、出击结算按模块继承，外部调用保持不变。"""




def find_chrome(browser="auto", custom_path=""):
    """
    找浏览器可执行文件。

    browser：
      auto   自动：Edge 优先，没有再找 Chrome（Windows 一定带 Edge）
      edge   只用 Edge
      chrome 只用 Chrome
      custom 用 custom_path 指定的 exe（只支持 Chromium 内核，Firefox 不能用这个协议）
    """
    chrome = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    edge = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
    ]
    b = (browser or "auto").lower()
    if b == "custom":
        p = (custom_path or "").strip().strip('"')
        return p if p and os.path.exists(p) else None
    order = {"edge": edge, "chrome": chrome}.get(b, edge + chrome)
    for c in order:
        if os.path.exists(c):
            return c
    return None


def clean_session_restore(profile_dir):
    """
    启动工具箱专用的浏览器前，清掉上次会话留下的标签页记录。

    旧 profile 改名后，Edge/Chrome 会按里面的「继续上次打开的网页」把旧标签
    恢复出来，再加上命令行里的游戏地址，就会变成两个标签页。
    专用 profile 不需要恢复旧标签，清掉这些会话文件就行。
    """
    p = Path(str(profile_dir))
    for rel in ("Default/Sessions", "Sessions"):
        d = p / rel
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
    for base_dir in (p, p / "Default"):
        for name in ("Current Session", "Current Tabs", "Last Session", "Last Tabs"):
            try:
                f = base_dir / name
                if f.exists():
                    f.unlink()
            except OSError:
                pass


def find_profile_browsers(profile_dir):
    """列出正在使用这个用户目录的浏览器主进程：[(pid, 进程名, 命令行)]。

    只认 Edge / Chrome，只看主进程（--type= 的子进程跳过）。
    非 Windows 或查询失败时返回空列表，调用方当作「没找到」处理。
    """
    if os.name != "nt":
        return []
    import subprocess

    target = os.path.normcase(os.path.abspath(str(profile_dir))).rstrip("\\/")
    ps = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' OR Name='chrome.exe'\" "
        "| ForEach-Object { [string]$_.ProcessId + [char]9 + $_.Name + [char]9 + $_.CommandLine }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, timeout=10, creationflags=0x08000000,
        ).stdout.decode("utf-8", "replace")
    except Exception:
        return []
    found = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3 or not parts[0].strip().isdigit():
            continue
        pid, name, cmd = int(parts[0]), parts[1].strip(), parts[2]
        if not cmd or "--type=" in cmd:
            continue
        m = re.search(r'--user-data-dir=(?:"([^"]+)"|(\S+))', cmd)
        if not m:
            continue
        used = (m.group(1) or m.group(2) or "").strip('"')
        try:
            used = os.path.normcase(os.path.abspath(used)).rstrip("\\/")
        except Exception:
            continue
        if used == target:
            found.append((pid, name, cmd))
    return found


def close_stale_profile_browsers(profile_dir, port=9222):
    """启动前清掉占着本程序专用目录、却没开调试端口的旧浏览器进程。

    Edge / Chrome 是单实例的：同一个 --user-data-dir 已经有进程在跑时，
    再启动一次只会把网址交给旧进程，新命令里的 --remote-debugging-port 不生效。
    旧进程要是没带调试端口（例如被 Edge 自己留在后台的进程），游戏窗口照样能出来，
    但工具箱永远连不上。调试端口本来就不通时，把这个专用目录上的旧进程关掉再启动。

    返回被关掉的进程列表 [(pid, 进程名)]；端口有人在听就什么都不动。
    """
    import socket as _s
    import subprocess

    sk = _s.socket()
    sk.settimeout(0.3)
    try:
        if sk.connect_ex(("127.0.0.1", int(port))) == 0:
            return []
    except Exception:
        pass
    finally:
        sk.close()

    procs = find_profile_browsers(profile_dir)
    if not procs:
        return []
    closed = []
    for pid, name, _cmd in procs:
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=10,
                           creationflags=0x08000000)
            closed.append((pid, name))
        except Exception:
            pass
    # 等进程真的退掉、profile 目录的锁松开，再让调用方启动浏览器
    deadline = time.time() + 4
    while time.time() < deadline:
        alive = {pid for pid, _n, _c in find_profile_browsers(profile_dir)}
        if not any(pid in alive for pid, _n in closed):
            break
        time.sleep(0.3)
    return closed


def chrome_args(gpu_mode="auto", width=1024, height=600, maximized=False,
                headless=False, mute=False, profile=None, port=9222):
    """
    启动参数只在这里拼一份，spawn_chrome() 和界面上的「启动游戏」共用，
    免得改了一边忘了另一边（1.6.2 就漏过遮挡参数）。

    gpu_mode:
      auto        -> 不传 GPU 参数，交给 Chrome 自己判断（默认）
      force       -> 强制独显 D3D11，省 CPU
      swiftshader -> 纯软件渲染，应急用；部分 WebGL2 游戏会白屏
    """
    args = [
        "--no-sandbox",
        "--no-first-run",
        "--no-default-browser-check",
        # 别在启动时恢复上次会话的标签页（浏览器自己的设置优先时也由启动前清理兜底）
        "--disable-restore-session-state",
        "--hide-crash-restore-bubble",
        # 关掉端侧 AI 模型下载和组件更新，避免 profile 膨胀到几个 GB
        # 后两个 ms* 是 Edge 私有的省电功能（睡眠标签页、效率模式），
        # Chrome 不认识这些名字会直接忽略，留着不影响。
        "--disable-features=OptimizationGuideModelDownloading,OptimizationHints,"
        "CalculateNativeWinOcclusion,IntensiveWakeUpThrottling,"
        "msSleepingTabs,msEfficiencyMode",
        "--disable-component-update",
        # 窗口被别的窗口挡住时 Chrome 会把页面当成隐藏：rAF 停、定时器降频，
        # Cocos 的逻辑全挂在 rAF 上，游戏就冻住了。下面三行关掉这些节流。
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--disable-blink-features=AutomationControlled",
        "--disable-gpu-sandbox",
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={port}",
    ]
    if headless:
        args.append("--headless=new")
    elif maximized:
        args.append("--start-maximized")
    else:
        # 加 92px 是浏览器自身标题栏/地址栏的高度，保证内容区是 16:9
        args += [f"--window-size={width},{height + 92}", "--window-position=120,40"]
    if mute:
        args.append("--mute-audio")
    if gpu_mode == "force":
        args += ["--ignore-gpu-blocklist", "--enable-gpu", "--use-angle=d3d11"]
    elif gpu_mode == "swiftshader":
        args += ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    return args


def spawn_chrome(profile_dir=None, port=9222, width=1024, height=600,
                 maximized=False, headless=False, mute=False, gpu_mode="auto",
                 browser="auto", custom_path=""):
    """
    独立启动一个 Chrome（脱离当前进程树），并开启调试端口。
    返回 Popen 对象 —— 注意：之后用 attach() 通过 CDP 接管，
    这样即使本程序退出，浏览器也不会被关闭。
    """
    import subprocess

    exe = find_chrome(browser, custom_path)
    if not exe:
        raise RuntimeError("找不到浏览器：检查设置里的「浏览器」，或改回「自动」")

    profile_dir = str(profile_dir or profile_for(browser))
    # 同目录的旧浏览器进程没开调试端口的话，新启动会被它接管、端口永远起不来
    try:
        close_stale_profile_browsers(profile_dir, port)
        time.sleep(0.3)
    except Exception:
        pass
    clean_session_restore(profile_dir)
    args = [exe] + chrome_args(
        gpu_mode=gpu_mode, width=width, height=height, maximized=maximized,
        headless=headless, mute=mute, profile=profile_dir, port=port) + [SWITCH]

    # DETACHED_PROCESS(0x8) | CREATE_NEW_PROCESS_GROUP(0x200)
    return subprocess.Popen(args, creationflags=0x00000008 | 0x00000200,
                            close_fds=True)


# ---------- 登录 ----------
# 登录页是普通网页表单（https://nijitama.app/login），不是游戏画布：
#   <input id="email" type="email">、<input id="password" type="password">、
#   <input type="submit" value="ログイン">
# 所以直接赋值再点按钮就行，手动操作时那个「点一下才出输入区」的弹窗不用碰。
LOGIN_EMAIL_SEL = "#email"
LOGIN_PW_SEL = "#password"
LOGIN_SUBMIT_SEL = "input[type=submit]"


def on_login_page(page) -> bool:
    """当前是不是停在登录页"""
    try:
        return "/login" in (page.url or "").lower()
    except Exception:
        return False


def auto_login(page, email, password, log=print, stop_check=None) -> str:
    """
    自动填登录页并提交。
    返回 ok / no_cred（没存账号）/ no_form（找不到输入框）/ failed / stopped
    """
    if not email or not password:
        return "no_cred"
    if not on_login_page(page):
        return "ok"

    try:
        page.wait_for_selector(LOGIN_EMAIL_SEL, timeout=15000)
    except Exception:
        log("  ⚠ 登录页上没有找到输入框，跳过自动登录")
        return "no_form"

    log("  检测到登录页，用保存的账号自动登录…")
    try:
        page.fill(LOGIN_EMAIL_SEL, email)
        page.fill(LOGIN_PW_SEL, password)
    except Exception as e:
        log("  ⚠ 填账号失败：%s" % str(e)[:80])
        return "failed"

    try:
        page.click(LOGIN_SUBMIT_SEL)
    except Exception:
        try:
            page.keyboard.press("Enter")
        except Exception:
            return "failed"

    # 最多等 40 秒；提交后页面会跳走
    for _ in range(40):
        if stop_check is not None and stop_check():
            return "stopped"
        try:
            page.wait_for_timeout(1000)
        except Exception:
            return "failed"
        if not on_login_page(page):
            log("  ✓ 登录成功")
            return "ok"

    hint = ""
    try:
        hint = (page.inner_text("body") or "").strip().replace("\n", " ")[:120]
    except Exception:
        pass
    log("  ✗ 自动登录没成功（还停在登录页）" + ("｜页面提示：" + hint if hint else ""))
    return "failed"


def wait_port(port=9222, timeout=40) -> bool:
    """等调试端口就绪"""
    import socket as _s
    t0 = time.time()
    while time.time() - t0 < timeout:
        sk = _s.socket()
        sk.settimeout(0.5)
        try:
            if sk.connect_ex(("127.0.0.1", port)) == 0:
                return True
        finally:
            sk.close()
        time.sleep(0.5)
    return False


def attach(playwright, port=9222):
    """
    连接到一个「已经打开」的 Chrome（普通模式用）。
    要求该 Chrome 启动时带了 --remote-debugging-port=<port>。
    返回 (browser, context, page)
    """
    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    page = None
    for p_ in ctx.pages:
        u = (p_.url or "").lower()
        if "nijitama" in u or "tamacolle" in u:
            page = p_
            break
    if page is None:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
    return browser, ctx, page


def launch(playwright, headless_new=True, gpu=True, retries=4, wait=6,
           width=960, height=600, maximized=False):
    """
    启动浏览器。
      gpu=True      -> 硬件渲染（省 CPU，推荐）
      gpu=False     -> SwiftShader 软件渲染（兼容性最好，但很吃 CPU）
      maximized=True-> 全屏（窗口最大化，跟随真实窗口尺寸）
    杀掉旧进程后 profile 可能短暂被占用，带重试。
    """
    args = [
        "--no-sandbox", "--mute-audio",
        "--disable-blink-features=AutomationControlled",
    ]
    if gpu:
        args += [
            "--ignore-gpu-blocklist",
            "--enable-gpu",
            "--use-angle=d3d11",
            "--disable-gpu-sandbox",
        ]
    else:
        args += [
            "--use-angle=swiftshader",
            "--enable-unsafe-swiftshader",
            "--disable-gpu-sandbox",
        ]
    if headless_new:
        args.insert(0, "--headless=new")
    elif maximized:
        args.append("--start-maximized")
    else:
        # 小窗口：固定尺寸并放到左上角，避免被任务栏遮挡
        args += [f"--window-size={width},{height + 110}",
                 "--window-position=0,0"]

    last = None
    for i in range(1, retries + 1):
        try:
            kwargs = dict(headless=False, args=args)
            if headless_new or not maximized:
                kwargs["viewport"] = {"width": width, "height": height}
            else:
                kwargs["no_viewport"] = True     # 全屏时跟随真实窗口
            return playwright.chromium.launch_persistent_context(
                str(PROFILE), **kwargs)
        except Exception as e:
            last = e
            print(f"[launch] 第 {i} 次启动失败：{str(e)[:120]}，{wait}s 后重试", flush=True)
            time.sleep(wait)
    raise last
