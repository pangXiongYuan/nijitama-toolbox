# -*- coding: utf-8 -*-
"""界面共用的小工具与显示预设（供各 ui_* 模块复用）。"""
import socket
from qfluentwidgets import PrimaryPushButton, PushButton
import paths
from uiwidgets import CDP_PORT
from gamebot import CHAPTERED, ENTRIES


def game_day(offset_hours: int = 0) -> str:
    from datetime import datetime, timedelta
    return (datetime.now() + timedelta(hours=offset_hours)).strftime("%Y-%m-%d")


def cdp_alive(port=CDP_PORT) -> bool:
    try:
        import json as _json
        import urllib.request as _ur
        with _ur.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=0.8) as r:
            data = _json.loads(r.read().decode("utf-8", "ignore"))
            return bool(data.get("webSocketDebuggerUrl"))
    except Exception:
        return False

WINDOW_PRESETS = [
    ("small", "小窗口（960 × 540）", 960, 540, False),
    ("max", "全屏（最大化）", 0, 0, True),
]

THEME_NAMES = [("dark", "深色"), ("glass", "半透明"), ("light", "亮色")]


def _button(text: str, primary: bool = False):
    """Fluent 按钮不接受构造时传文字，这里统一建好再 setText。"""
    b = PrimaryPushButton() if primary else PushButton()
    b.setText(text)
    return b


def load_doc(name: str) -> str:
    """读取说明文档：程序目录 → docs → 打包内置资源。"""
    cands = [paths.HERE / f"{name}.md", paths.HERE / f"{name}.txt",
             paths.HERE / "docs" / f"{name}.md", paths.HERE / "docs" / f"{name}.txt"]
    res = paths.resource_dir()
    if res != paths.HERE:
        cands += [res / "docs" / f"{name}.md", res / "docs" / f"{name}.txt",
                  res / f"{name}.md", res / f"{name}.txt"]
    for q in cands:
        if q.exists():
            try:
                return q.read_text(encoding="utf-8")
            except Exception:
                pass
    return f"（找不到说明文件：{name}）\n\n你可以自己新建一个 {name}.txt 放在程序旁边。"
