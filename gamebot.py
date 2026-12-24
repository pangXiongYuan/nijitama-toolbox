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


class Game:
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
    def js(self, expr, arg=None):
        if arg is None:
            return self.page.evaluate(expr)
        return self.page.evaluate(expr, arg)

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
            return stop_check is not None and stop_check()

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
                    self.page.wait_for_timeout(3000)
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
            self.page.wait_for_timeout(1500)
            if scr in ("loading", "unknown") and self.ui_active("StageSelect"):
                return True

        if stopped():
            return False
        say("  退不出来，走回主页兜底")
        return bool(self.to_home(stop_check=stop_check)
                    and self.to_stage_select(stop_check=stop_check))

    def buttons(self):
        try:
            return self.js("__gt.activeButtons()")
        except Exception:
            return []

    # ---------- 输入自检 ----------
    def release_mouse(self):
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

    def frame_alive(self, seconds=1.0):
        """
        游戏帧数还在涨吗？
        True=在跑 / False=画面停了（窗口最小化、被完全遮挡）/ None=读不到。
        输入卡死时帧数照涨但点不动，靠这条把「冻住」和「点不动」分开。
        """
        try:
            f1 = self.js("()=>cc.director.getTotalFrames()")
            self.page.wait_for_timeout(int(seconds * 1000))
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
        self.page.mouse.click(pos[0], pos[1])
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
                self.page.mouse.click(x, y)
                return
        except Exception:
            pass
        self.page.mouse.click(505, 560)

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
            self.page.wait_for_timeout(600)
        for act in (lambda: self.tap_button(self.P_BATH_BTN),
                    lambda: self.press(self.P_BATH_BTN),
                    lambda: (self.tap_button("scene/Canvas/UI/mainMenu/menuBtn"),
                             self.page.wait_for_timeout(600),
                             self.tap_button(self.P_BATH_BTN))):
            act()
            if self._wait_ui("Bath", 3):
                break
        t0 = time.time()
        while time.time() - t0 < timeout:
            if stop_check is not None and stop_check():
                return False
            if self.ui_active("Bath"):
                self.page.wait_for_timeout(600)
                return True
            self.page.wait_for_timeout(500)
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
            if stop_check is not None and stop_check():
                return False
            if self.ui_active("Select"):
                break
            self.page.wait_for_timeout(400)
        if not self.ui_active("Select"):
            self.log("      点「选人」没打开列表")
            return False
        self.page.wait_for_timeout(1200)      # 等列表把角色实例化出来
        # 排序面板要是开着，先关掉（该面板关掉后节点还在，但 gamen 全 off）
        if self.js("""() => {
              const ui = cc.director.getScene().getChildByName('Canvas').getChildByName('UI');
              const op = ui.getChildByName('Option');
              const gm = op && op.getChildByName('gamen');
              return !!(gm && gm.activeInHierarchy);
            }"""):
            self.press("scene/Canvas/UI/Option/gamen/okBtn")
            self.page.wait_for_timeout(1200)

        pick = self.bath_select_injured()
        if not pick:
            self.log("      列表里没有负伤的角色")
            self.press("scene/Canvas/UI/Select/ReturnBtn copy")
            self.page.wait_for_timeout(800)
            return False

        self.log(f"      选了个伤得最重的（血量 {pick['ratio']*100:.0f}%）")
        if not self.tap_picker_item(pick["i"]):
            self.page.mouse.click(pick["xy"][0], pick["xy"][1])
        t0 = time.time()
        while time.time() - t0 < 10:
            if stop_check is not None and stop_check():
                return False
            if self.ui_active("Bath"):
                self.page.wait_for_timeout(600)
                return True
            self.page.wait_for_timeout(500)
        self.log("      选完之后没回到入浴界面")
        return False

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
                self.page.wait_for_timeout(hold_ms)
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
            if stop_check is not None and stop_check():
                return False
            if self.ui_active(name):
                self.page.wait_for_timeout(500)
                return True
            self.page.wait_for_timeout(400)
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
        self.page.wait_for_timeout(600)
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
            self.page.wait_for_timeout(1500)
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
            self.page.wait_for_timeout(1200)
            if self.confirm_open() and not self._confirm_click("ok"):
                self.log("      ⚠ 魂守确认框没点掉")
                break
            done += 1
            left[choice["i"]] = max(0, left.get(choice["i"], 0) - 1)
        self.log(f"      逐个装了 {done} 个妖怪")
        self._wait_ui("Team", 3)
        return done > 0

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
                self.page.wait_for_timeout(250)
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
            self.page.wait_for_timeout(400)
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
                self.page.wait_for_timeout(400)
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
            self.page.wait_for_timeout(1200)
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
            if stop_check is not None and stop_check():
                return False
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
                self.page.wait_for_timeout(int(step * 1000))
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
            if stop_check is not None and stop_check():
                return False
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
            self.page.wait_for_timeout(step_s * 1000)
        return False

    def boot(self, timeout=240, reuse=False):
        """
        等引擎 + 穿门到 Top。
        reuse=True 时，如果当前页面已经在游戏里就不重新导航（普通模式用，
        避免把用户已经打开的页面刷掉）。
        """
        self._battle_list_of = None      # 页面一旦重来，之前的战场列表结论就作废
        self._chapter_list_of = None
        if not (reuse and "tamacolle" in (self.page.url or "")):
            self.page.goto(SWITCH, wait_until="domcontentloaded", timeout=90000)
        for _ in range(120):
            try:
                if self.js("!!(window.cc && cc.director && cc.director.getScene())"):
                    break
            except Exception:
                pass
            self.page.wait_for_timeout(1000)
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
                    self.page.wait_for_timeout(1000)
                    sc = self.screens() or []
                    if any(not str(s).lower().startswith("news") for s in sc):
                        self.log(f"    界面已就绪({sc})，跳过标题等待")
                        return True
                # 再宽限 5 秒：整场景刚建好、层还没激活的时候急着重载反而更慢
                for _ in range(5):
                    self.page.wait_for_timeout(1000)
                    _s = self.snapshot()
                    if _s.get("screen") not in ("unknown", "loading"):
                        self.log("    界面终于出来了（%s），跳过标题等待" % self.screen_label(_s))
                        return True
                self.log(f"    当前没有可用界面{sc}（{self.screen_label()}），重新加载游戏")
                self.page.goto(SWITCH, wait_until="domcontentloaded", timeout=90000)
                for _ in range(120):
                    try:
                        if self.js("!!(window.cc && cc.director && cc.director.getScene())"):
                            break
                    except Exception:
                        pass
                    self.page.wait_for_timeout(1000)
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
                        self.page.mouse.click(hit["xy"][0], hit["xy"][1])
                        self.page.wait_for_timeout(1500)
                        closed = True
                except Exception:
                    pass
                if not closed:
                    self.tap_center()
                last = time.time()
            self.page.wait_for_timeout(1000)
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
            return stop_check is not None and stop_check()

        if self.ui_active("Home"):
            return True

        # 先看一眼现在停在哪。认不出来就先退一层，别直接转去等「開始」按钮——
        # 停在商店 / 远征 / 公告这类没登记的界面上，那一步会白等 80 秒（坑 #34）。
        snap = self.snapshot()
        if snap.get("screen") in ("unknown", "loading"):
            if not snap.get("raw"):
                self.page.wait_for_timeout(1500)
            snap = self.snapshot()
            if snap.get("screen") in ("unknown", "loading"):
                self.log("    界面认不出来（%s），先按一次返回" % self.screen_label(snap))
                self.press("scene/Canvas/UI/DownBack/BackBtn")
                self.page.wait_for_timeout(1500)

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
                    self.page.wait_for_timeout(5000)

            if self.js("()=>__gt.reportReady()"):
                self.log("    停在任务报告书，先点承認")
                self.press_approval()
                self.page.wait_for_timeout(3000)
            if self.ui_active("chapterEnd"):
                self.log("    停在章末界面，选择继续")
                self.choose_stay()
                self.page.wait_for_timeout(2000)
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
                    self.page.wait_for_timeout(500)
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
                self.page.wait_for_timeout(500)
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
                        self.page.wait_for_timeout(700)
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
                self.page.wait_for_timeout(500)
            if not ready:
                # 编队/入浴这类界面本来就没有「開始」，再转下去纯属空转
                self.log(f"    開始按钮一直不可点（第 {round_no} 轮），"
                         f"界面={self.screen_label()}")
                continue

            self.click(P_START, f"StartBtn#{round_no}")
            self.page.wait_for_timeout(600)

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
                    self.page.wait_for_timeout(600)
                    continue
                # 轮流催开场链
                meth = CHAIN[i % len(CHAIN)]
                self.call("HomeGamen", meth)
                i += 1
                self.page.wait_for_timeout(600)

            self.log(f"    第 {round_no} 轮未进 Home，界面={self.screen_label()}")

        return self.ui_active("Home")

    def reload_and_home(self, stop_check=None):
        """页面卡死时：重载 -> 等引擎 -> 回主页"""
        self.log("      重载页面…")
        try:
            self.page.goto(SWITCH, wait_until="domcontentloaded", timeout=90000)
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
            self.page.wait_for_timeout(300)
            if stop_check is not None and stop_check():
                return False
            if self.ui_active("StageSelect"):
                return True
        return self.ui_active("StageSelect")

    def _frame_delta(self, seconds=1.5):
        """1.5 秒里游戏跑了多少帧；读不到返回 None"""
        try:
            f1 = self.js("()=>cc.director.getTotalFrames()")
            self.page.wait_for_timeout(int(seconds * 1000))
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
            if stop_check is not None and stop_check():
                return False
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

        if allow_reload and not (stop_check is not None and stop_check()):
            self.log("      出陣一直无响应（疑似游戏卡死），自动重载恢复")
            if self.reload_and_home():
                return self.to_stage_select(tries=2, allow_reload=False,
                                            stop_check=stop_check)
        return False

    # ---------- 副本列表 ----------
    def _wait_card(self, keywords, timeout=15, stop_check=None):
        """等某张卡片出现；stop_check 为真时立刻放弃"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            if stop_check is not None and stop_check():
                return None
            card = self.js("(k)=>__gt.findCardXY(k)", list(keywords))
            if card:
                return card
            self.page.wait_for_timeout(1000)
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
            if stop_check is not None and stop_check():
                return False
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
                self.page.wait_for_timeout(300)
                if stop_check is not None and stop_check():
                    return False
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
            if stop_check is not None and stop_check():
                return False
            if self._has_cards() and not self._at_entry_menu():
                self.page.wait_for_timeout(900)      # 等列表把卡片实例化齐
                return True
            self.page.wait_for_timeout(1000)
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
            self.page.wait_for_timeout(500)
            if stop_check is not None and stop_check():
                return False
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
            if stop_check is not None and stop_check():
                return False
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
                        self.page.mouse.click(xy[0], xy[1])
                        ok = self._wait_chapter_list(timeout=12, stop_check=stop_check)
                        if not ok:
                            xy2 = self.js("(p)=>__gt.clickXY(p)", self.entry_btn_path(entry))
                            if xy2:      # 再点一次（第一次可能只是把界面唤醒）
                                self.page.mouse.click(xy2[0], xy2[1])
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
            if stop_check is not None and stop_check():
                return out
            out = self._clean_cards(self.collect_all_cards(require_sub=False))
            if out:
                break
            self.page.wait_for_timeout(1200)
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

        self.page.mouse.click(xy[0], xy[1])
        self.page.wait_for_timeout(2500)

        tg = self.js("__gt.toggles()") or {}
        if tg.get("battle"):
            self.click(P_BATTLE_TAB, "戦闘")
        else:
            r = self.call("Buttons", "ChapterBattleBtn")
            self.log(f"      戦闘切换未出现，调用 ChapterBattleBtn {r}")

        t0 = time.time()
        while time.time() - t0 < 25:
            if stop_check is not None and stop_check():
                return False
            st = self.js("__gt.stageState()") or {}
            if st.get("type") == 2:
                self.page.wait_for_timeout(900)
                self._battle_list_of = (entry, chapter_title, chapter_sub)
                return True
            self.page.wait_for_timeout(1000)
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
            if stop_check is not None and stop_check():
                return False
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
        self.page.wait_for_timeout(120)
        while time.time() - t0 < timeout:
            cur = self.list_offset()
            if cur is None:
                return
            if last is not None and abs(cur - last) < 0.5:
                return
            last = cur
            self.page.wait_for_timeout(120)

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
        self.page.mouse.move(cx, start_y)
        self.page.wait_for_timeout(60)
        self.page.mouse.down()
        for i in range(1, steps + 1):
            self.page.mouse.move(cx, start_y + dy * i / steps)
            self.page.wait_for_timeout(30)
        self.page.mouse.up()
        self.page.wait_for_timeout(250)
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
        self.page.wait_for_timeout(600)

        for _ in range(max_steps):
            xy = self.card_xy(title, sub)
            if xy:
                return xy
            if self.is_list_at_bottom():
                break
            self.swipe_list(-220, rect)
            self.page.wait_for_timeout(400)

        # 到底了还没有：说明在更上面，回顶再扫一遍
        if not self.scroll_list_top():
            # 1.9.1：刚切到战场列表时 scrollView 可能还没就绪，JS 回顶会直接失败；
            # 这时只靠 swipe_list 一路往下滚，永远回不到顶部那几张卡。
            # 真机（2026-12-10）就是卡在「列表里明明有这张卡，却一直说没找到」。
            self.log("      JS 回顶没成功，改用手势拉回顶部")
            for _ in range(6):
                self.swipe_list(260, rect)
                self.page.wait_for_timeout(350)
                self.wait_scroll_idle()
        self.page.wait_for_timeout(600)
        for _ in range(max_steps):
            xy = self.card_xy(title, sub)
            if xy:
                return xy
            if self.is_list_at_bottom():
                break
            self.swipe_list(-220, rect)
            self.page.wait_for_timeout(400)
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
            self.page.wait_for_timeout(300)

        for i in range(8):
            self.wait_scroll_idle()          # 惯性没停就别算坐标
            rect = self.sv_rect()
            xy = self.card_xy(title, sub)
            if not rect or not xy:
                self.page.wait_for_timeout(400)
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
            self.page.wait_for_timeout(120)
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
        self.page.wait_for_timeout(600)
        harvest()

        for step in range(max_steps):
            if self.is_list_at_bottom():
                self.log(f"      列表已到底（滚动 {step} 次）")
                break
            before = len(seen)
            self.swipe_list(-220, rect0)
            self.page.wait_for_timeout(500)
            harvest()
            if len(seen) == before and self.is_list_at_bottom():
                break

        self.scroll_list_top()
        self.page.wait_for_timeout(500)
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
            self.page.wait_for_timeout(300)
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
        self.page.wait_for_timeout(1500)
        if stop_check is not None and stop_check():
            return False

        if self.weekday_ready():
            return True

        top = "scene/Canvas/UI/StageSelect/topBtns/weekdayBtn"

        # 1) 先直接调按钮处理函数（不依赖坐标，最稳）
        r = self.press(top)
        self.log(f"      点曜日任務（press）: {r}")
        for _ in range(8):
            self.page.wait_for_timeout(1000)
            if stop_check is not None and stop_check():
                return False
            if self.weekday_ready():
                self.log("      已进入曜日任務列表（press）")
                return True

        # 2) 再试坐标点击
        self.log("      press 无效，改用坐标点击")
        self.click(top, "曜日任務")
        for _ in range(8):
            self.page.wait_for_timeout(1000)
            if stop_check is not None and stop_check():
                return False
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
                self.page.mouse.click(xy[0], xy[1])
                for _ in range(10):
                    self.page.wait_for_timeout(1000)
                    if stop_check is not None and stop_check():
                        return False
                    if self.weekday_ready():
                        self.log("      已进入曜日任務列表（入口卡片）")
                        return True

        # 4) 最后的兜底：直接找界面上带「曜」字的标签点它
        try:
            hit = self.js("(t)=>__gt.findLabelContains(t)", "曜")
            if hit and hit.get("xy"):
                self.log(f"      按文字兜底点击: 「{hit.get('text')}」")
                self.page.mouse.click(hit["xy"][0], hit["xy"][1])
                for _ in range(10):
                    self.page.wait_for_timeout(1000)
                    if stop_check is not None and stop_check():
                        return False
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
                self.page.mouse.click(xy[0], xy[1])
                self.page.wait_for_timeout(4000)
                if self.ui_active("Team"):
                    return True
                # 没进编队，而且已经离开了选关界面 → 点到别的东西了
                sc = self.screens() or []
                if "StageSelect" not in sc:
                    self.log(f"      点歪了（当前界面 {sc}），退回选关")
                    self.page.mouse.click(
                        (self.sv_rect() or [0, 0, 1024, 600])[0] + 40, 300)
                    self.page.wait_for_timeout(800)
                    r = self.press("scene/Canvas/UI/StageSelect/backBtn")
                    self.page.wait_for_timeout(2000)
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
                self.page.wait_for_timeout(800)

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
        self.page.mouse.click(xy[0], xy[1])

        # 正常 1~2 秒就进编队；以前 1 秒一次、最多等 10 秒，白等太久。
        for _ in range(10):
            if self.ui_active("Team"):
                return True
            self.page.wait_for_timeout(500)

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
                self.page.wait_for_timeout(1500)
            return "shortage"

        self.log(f"      未进编队，当前按钮: {[b['handlers'] for b in self.button_handlers()][:8]}")
        return False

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
                self.page.wait_for_timeout(300)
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
                self.page.wait_for_timeout(2000)
                continue

            # handler + 真实点击
            self.press(P_TEAM_START)
            self.click(P_TEAM_START, f"出阵#{attempt}")
            # 负伤提示可能一闪而过（点了出阵才弹、弹完自己关），所以连查几秒
            block = ""
            for _ in range(8):
                self.page.wait_for_timeout(400)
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
                self.page.wait_for_timeout(2500)

            for _ in range(6):
                if self.battle_started():
                    return True
                self.page.wait_for_timeout(2000)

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
                self.page.mouse.click(vr[0] + (vr[2] - vr[0]) * 0.86,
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
            if stop_check is not None and stop_check():
                return "stopped"
            bs = self.battle_state() or {}
            if bs.get("Battle") or bs.get("Result") or bs.get("chapterEnd"):
                return True
            if self.progress():
                return True
            self.page.wait_for_timeout(1000)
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
        if started == "stopped":
            return "stopped"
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
            # 用户点了「停止」：立刻中断，不再等战斗
            if stop_check is not None and stop_check():
                self.log("      收到停止请求，中断战斗等待")
                return "stopped"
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
                self.page.wait_for_timeout(1500)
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
                        self.page.wait_for_timeout(3000)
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
            self.page.wait_for_timeout(2000)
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
            self.page.wait_for_timeout(1000)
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
                        self.page.mouse.click((r[0] + r[2]) / 2,
                                              r[1] + (r[3] - r[1]) * 0.71)
                        self.page.wait_for_timeout(1200)
            except Exception:
                pass

            # 1) 「続けて任務へ」= chapterEnd/dicision/stage，直接点节点的屏幕坐标
            try:
                xy = self.js("()=>__gt.clickXY('scene/Canvas/UI/chapterEnd/dicision/stage')")
                if xy:
                    self.log(f"      点「続けて任務へ」@({xy[0]:.0f},{xy[1]:.0f})")
                    self.page.mouse.click(xy[0], xy[1])
                    self.page.wait_for_timeout(3500)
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
                    self.page.wait_for_timeout(3500)
                    if self.ui_active("StageSelect"):
                        return True
                    break

            if self.ui_active("StageSelect"):
                return True

            # 2) 退回 handler 方式 —— 只用鼠标点击，不调用该界面的组件函数
            paths = self.find_by_handler("ChapterEndStageBtn")
            if paths:
                self.click(paths[0], f"ChapterEndStageBtn(#{attempt})")
                self.page.wait_for_timeout(3000)
                continue

            # 3) 兜底：点对话框里任意按钮
            btns = self.chapterend_buttons()
            if btns:
                self.log(f"      按文字没找到，点对话框按钮: {[b['handlers'] for b in btns]}")
                self.click(btns[0]["path"], "chapterEnd任意")
                self.page.wait_for_timeout(3000)
                continue

            self.page.wait_for_timeout(1500)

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
            if stop_check is not None and stop_check():
                return False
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
