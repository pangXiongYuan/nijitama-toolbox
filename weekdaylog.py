# -*- coding: utf-8 -*-
"""
weekdaylog.py —— 曜日任務的关卡留档

曜日任務每天换一批关卡，config 里那份跨天就清（1.8.11 加的），
事后想查「12 月 10 号那天有哪几关」查不到。这里两条腿走路：

1. assets/weekday_pool.json：从游戏主数据表 Chapter 段抽出来的候选池，
   星期几 → 关卡池。静态兜底，也能反过来判断「这批关卡属于哪一天」。
2. data/weekday_history.json：每次读到曜日关卡就按游戏日归档，
   跨天不清；同一天重复读取只更新 last_seen，列表变了会留一份 previous。

任何异常都吞掉——留档坏了不能影响刷本。
"""
import json
import time

from paths import ASSETS_DIR, DATA_DIR

POOL_PATH = ASSETS_DIR / "weekday_pool.json"
HIST_PATH = DATA_DIR / "weekday_history.json"
KEEP_DAYS = 120          # 历史最多留多少天

DAY_CN = {2: "周一", 3: "周二", 4: "周三", 5: "周四", 6: "周五", 7: "周六", 8: "周日"}
DAY_JP = {2: "月曜日", 3: "火曜日", 4: "水曜日", 5: "木曜日",
          6: "金曜日", 7: "土曜日", 8: "日曜日"}


def _norm(s):
    """去掉所有空白再比——游戏里同名卡片的空格数量不一定一样"""
    return "".join(str(s or "").split())


_pool = None


def load_pool():
    global _pool
    if _pool is None:
        try:
            with POOL_PATH.open("r", encoding="utf-8") as f:
                _pool = json.load(f)
        except Exception:
            _pool = {}
    return _pool


def game_day():
    """游戏日：按自然日算，0 点换天（和 app.game_day 同一套算法）"""
    return time.strftime("%Y-%m-%d")


def day_no_now():
    """今天对应池子里的曜日号：周一=2 … 周日=8（和主数据表一致）。
    同样按 23:00 重置算，别直接拿本地时间。"""
    return time.localtime().tm_wday + 2


def day_name(day=None):
    """曜日号翻成人话：6 → 周五"""
    return DAY_CN.get(int(day or day_no_now()), "")


def day_jp(day=None):
    """曜日号翻成游戏里的叫法：6 → 金曜日"""
    return DAY_JP.get(int(day or day_no_now()), "")


def _pick(item, key, lang):
    """按显示语言挑字段：ja 用原文，zh 用译文，auto 有译文就用译文"""
    raw = item.get(key) or ""
    if lang == "ja":
        return raw
    return item.get(key + "_cn") or raw


def pool_stages(day=None, lang="auto"):
    """
    取池子里当天的关卡，直接能塞进 config 的 stages。

    字段顺序跟游戏卡片一致：title = 战场名、sub = 任务名。
    （游戏卡片的 texts[0] 是战场名，weekday_cards() 用 sub 匹配「X曜」，
    所以这里不能接反。）

    lang：游戏里装了汉化就传 "zh"/"auto" 拿中文，纯日文环境传 "ja"。
    池子里同时存了原文和译文（name/name_cn、field/field_cn），没译文的条目回退原文。
    """
    try:
        no = int(day or day_no_now())
        info = (load_pool().get("days") or {}).get(str(no)) or {}
        out = []
        for i, st in enumerate(info.get("stages") or []):
            title = _pick(st, "field", lang) or _pick(st, "name", lang)
            sub = _pick(st, "name", lang)
            if title:
                out.append({"title": title, "sub": sub, "idx": i})
        return out
    except Exception:
        return []


def match(card):
    """
    拿一张卡去池子里找，返回 (曜日号, 池子条目, 是否逐字对上)。

    游戏卡片是 [标题, 副标题]：副标题是「金曜出張任務　初級」这种任务名，
    标题是战场名；config 里存成 title/sub，所以两边都比一遍。

    第三个值 exact 表示「任务名和战场名都和池子里某一条一模一样」。
    只按任务名对上（比如汉化把战场名改了）时 exact 是 False——
    这种能认出是哪天，但说不出是池子里的哪一关。
    """
    a = _norm(card.get("title"))
    b = _norm(card.get("sub"))
    if not (a or b):
        return None, None, False
    pool = load_pool()

    def probe(key, item):
        # 原文和译文都比一遍：游戏里装没装汉化都能对上
        for n_raw, f_raw in ((item.get("name"), item.get("field")),
                             (item.get("name_cn"), item.get("field_cn"))):
            n, f = _norm(n_raw), _norm(f_raw)
            if not (n or f):
                continue
            hit = (b and b == n) or (a and a == f) or (b and b == f) or (a and a == n)
            if hit:
                exact = (bool((b and b == n) and (a and a == f))
                         or bool((b and b == f) and (a and a == n)))
                return (key, item, exact)
        return None

    # 精确命中优先：同一任务名在池子里有多条（初級/中級、甲乙……），
    # 只按任务名先撞上的那条可能不是它，所以整圈扫完再决定。
    loose = None
    for key, info in (pool.get("days") or {}).items():
        for st in info.get("stages") or []:
            got = probe(int(key), st)
            if not got:
                continue
            if got[2]:
                return got
            if loose is None:
                loose = got
    for ev in pool.get("events") or []:
        got = probe(int(ev.get("day") or 0), ev)
        if not got:
            continue
        if got[2]:
            return got
        if loose is None:
            loose = got
    return loose or (None, None, False)


def guess_day(stages):
    """
    从一批卡片反推属于星期几（票数最多的那个）。
    返回 (曜日号或 None, 命中数, 总数)。
    23:00 重置前后本地时间可能判错，这个比时间靠谱。
    """
    votes = {}
    hit = 0
    total = 0
    for c in stages or []:
        total += 1
        d, _item, _exact = match(c)
        if d is None:
            continue
        hit += 1
        votes[d] = votes.get(d, 0) + 1
    if not votes:
        return None, 0, total
    best = max(votes.items(), key=lambda kv: kv[1])[0]
    return best, hit, total


def _sig(stages):
    return [str(s.get("title") or "") + "|" + str(s.get("sub") or "") for s in stages or []]


def record(stages, day=None):
    """
    把这次读到的曜日关卡记进 data/weekday_history.json。

    返回摘要 dict：{"day": "2026-12-11", "count": 6, "pool_day": 6,
                   "matched": 5, "unmatched": 1, "changed": True}
    出错返回 None。
    """
    try:
        stages = [{"title": str(c.get("title") or ""), "sub": str(c.get("sub") or "")}
                  for c in (stages or [])]
        if not stages:
            return None
        day = day or game_day()
        try:
            with HIST_PATH.open("r", encoding="utf-8") as f:
                hist = json.load(f) or {}
        except Exception:
            hist = {}

        pool_day, matched, total = guess_day(stages)
        exact = sum(1 for c in stages if match(c)[2])
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        old = hist.get(day) or {}
        old_stages = old.get("stages") or []
        # 第一次记下这一天不算「和上次记录不同」——以前拿空列表去比，
        # 每天头一次留档都会误报一句和上次不同。
        first = not old_stages
        changed = (not first) and (_sig(old_stages) != _sig(stages))

        entry = {
            "first_seen": old.get("first_seen") or now,
            "last_seen": now,
            "count": len(stages),
            "pool_day": pool_day,
            "pool_day_cn": DAY_CN.get(pool_day or 0, ""),
            "matched": matched,
            "exact": exact,
            "unmatched": total - exact,
            "reads": int(old.get("reads") or 0) + 1,
            "changed_at": now if (first or changed) else old.get("changed_at"),
            "stages": stages,
        }
        # 同一天列表变过（活动切换 / 热更）：旧的那份留个痕，最多留 5 份
        if changed and old.get("stages"):
            prev = list(old.get("previous") or [])
            prev.append({"at": now, "count": len(old.get("stages") or []),
                         "stages": old.get("stages")})
            entry["previous"] = prev[-5:]
        else:
            entry["previous"] = list(old.get("previous") or [])
        hist[day] = entry

        if len(hist) > KEEP_DAYS:
            for k in sorted(hist)[:-KEEP_DAYS]:
                hist.pop(k, None)

        HIST_PATH.parent.mkdir(parents=True, exist_ok=True)
        with HIST_PATH.open("w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, indent=1)
        return {"day": day, "count": len(stages), "pool_day": pool_day,
                "matched": matched, "exact": exact,
                "unmatched": total - exact, "changed": changed}
    except Exception:
        return None


def describe(rec):
    """把 record() 的返回值翻成一行给人看的话"""
    if not rec:
        return ""
    parts = ["%s 记下 %d 关" % (rec.get("day", ""), rec.get("count", 0))]
    cn = DAY_CN.get(rec.get("pool_day") or 0)
    if cn:
        parts.append("对得上%s的池子 %d 关，其中 %d 关逐字一致"
                     % (cn, rec.get("matched", 0), rec.get("exact", 0)))
    if rec.get("unmatched"):
        parts.append("%d 关池子里查不到（新关卡，或者汉化改了名字）" % rec["unmatched"])
    if rec.get("changed"):
        parts.append("和上次记录不同")
    return "，".join(parts)
