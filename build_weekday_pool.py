# -*- coding: utf-8 -*-
"""
build_weekday_pool.py —— 从游戏主数据表重新生成曜日候选池

游戏加了新关卡之后，assets/weekday_pool.json 要跟着更新，否则
weekdaylog 里「逐字一致」的统计会一直偏低，也认不出新关卡。

用法（项目根目录）：
    python build_weekday_pool.py [master.csv 路径]

默认读 ../地魂汉化/原始数据/master0265.csv。
"""
import csv
import io
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CSV = HERE.parent / "地魂汉化" / "原始数据" / "master0265.csv"
DEFAULT_CN = HERE.parent / "地魂汉化" / "产出" / "master_jp_to_cn.json"
DST = HERE / "assets" / "weekday_pool.json"
DAY_NAMES = {2: "月", 3: "火", 4: "水", 5: "木", 6: "金", 7: "土", 8: "日"}


def load_rows(path):
    for enc in ("utf-8-sig", "utf-8", "cp932"):
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                return list(csv.reader(f))
        except UnicodeDecodeError:
            continue
    raise SystemExit("读不出来：编码都不对（试过 utf-8 / cp932）")


def load_cn(path):
    """汉化表按表名分了组（Chapter / Enemy / EventControl…），拍平成 日文→中文"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return {}
    flat = {}
    for group in (raw or {}).values():
        if isinstance(group, dict):
            flat.update(group)
    return flat


def build(csv_path, cn_path=None):
    rows = load_rows(csv_path)
    cn = load_cn(cn_path) if (cn_path and Path(cn_path).exists()) else {}
    days, events = {}, []
    for r in rows:
        if len(r) < 5:
            continue
        c0 = (r[0] or "").strip()
        c1 = (r[1] or "").strip()
        c3 = (r[3] or "").strip()
        c4 = (r[4] or "").strip()
        if not c1.isdigit() or not (2 <= int(c1) <= 8):
            continue
        if "曜" not in c3:
            continue
        item = {"id": c0, "name": c3, "field": c4}
        # 游戏里装了汉化就显示中文，池子跟着带一份，运行时按 lang_mode 挑
        if cn.get(c3):
            item["name_cn"] = cn[c3]
        if cn.get(c4):
            item["field_cn"] = cn[c4]
        if "夏祭" in c3:
            events.append({"day": int(c1), **item})
        else:
            days.setdefault(int(c1), []).append(item)

    return {
        "meta": {
            "source": str(Path(csv_path).name),
            "cn_source": Path(cn_path).name if cn else "",
            "source_version": "master 数据表 Chapter 段",
            "built": time.strftime("%Y-%m-%d"),
            "rules": "col1=曜日号（2=月 3=火 4=水 5=木 6=金 7=土 8=日）、col3=任务名、col4=战场名",
            "note": "游戏更新关卡后重新跑 build_weekday_pool.py；界面文字被汉化改写时，匹配会退回按战场名/关键词对",
        },
        "days": {str(k): {"name": DAY_NAMES[k], "stages": v} for k, v in sorted(days.items())},
        "events": events,
        "total": sum(len(v) for v in days.values()) + len(events),
    }


def main():
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CSV
    cn_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_CN
    if not csv_path.exists():
        raise SystemExit("找不到 CSV：%s" % csv_path)
    pool = build(csv_path, cn_path)
    DST.parent.mkdir(parents=True, exist_ok=True)
    with io.open(DST, "w", encoding="utf-8") as f:
        json.dump(pool, f, ensure_ascii=False, indent=1)
    print("写入 %s：%d 条（常规 %d + 夏祭り %d），覆盖 %d 天"
          % (DST, pool["total"], pool["total"] - len(pool["events"]),
             len(pool["events"]), len(pool["days"])))


if __name__ == "__main__":
    main()
