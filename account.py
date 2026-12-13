# -*- coding: utf-8 -*-
"""
account.py —— 登录账号的本地加密存储（data/account.json）

为什么不用明文：账号密码落在硬盘上，谁都能打开看。
这里用 Windows 自带的 DPAPI 加密，**只有这台电脑的这个 Windows 账户**能解开；
文件拷到别的电脑、或者换成别的账户，都是一堆解不开的乱码。
不写日志、不进 config.json。
"""
import base64
import ctypes
import json
import os
from ctypes import wintypes

import paths

FILE = paths.DATA_DIR / "account.json"


class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _make_blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _protect(data: bytes) -> bytes:
    """DPAPI 加密（当前用户作用域）"""
    blobin, _keep = _make_blob(data)
    blobout = _BLOB()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(blobin), None, None, None, None, 0, ctypes.byref(blobout))
    if not ok:
        raise OSError("CryptProtectData 失败：%s" % ctypes.windll.kernel32.GetLastError())
    try:
        return ctypes.string_at(blobout.pbData, blobout.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blobout.pbData)


def _unprotect(data: bytes) -> bytes:
    """DPAPI 解密（换账户或换电脑会失败）"""
    blobin, _keep = _make_blob(data)
    blobout = _BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blobin), None, None, None, None, 0, ctypes.byref(blobout))
    if not ok:
        raise OSError("CryptUnprotectData 失败：%s" % ctypes.windll.kernel32.GetLastError())
    try:
        return ctypes.string_at(blobout.pbData, blobout.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blobout.pbData)


def save(email: str, password: str = "") -> None:
    """
    存账号（加密）。

    password 传空字符串表示「只改邮箱，密码保持原样」——
    以前这里是「没密码就整个不存」，结果只填邮箱的人什么都存不进去。
    """
    email = (email or "").strip()
    old_email, old_pw = load()
    pw = password or old_pw
    if not email and not pw:
        return
    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"email": email or old_email, "password": pw},
                         ensure_ascii=False).encode("utf-8")
    blob = _protect(payload)
    FILE.write_text(json.dumps({"v": 1, "blob": base64.b64encode(blob).decode("ascii")},
                               ensure_ascii=False), encoding="utf-8")


def load() -> tuple:
    """读账号密码，返回 (email, password)；没有或解不开就是 ("", "")"""
    try:
        if not FILE.exists():
            return "", ""
        raw = json.loads(FILE.read_text(encoding="utf-8"))
        blob = base64.b64decode(raw.get("blob") or "")
        data = json.loads(_unprotect(blob).decode("utf-8"))
        return str(data.get("email") or ""), str(data.get("password") or "")
    except Exception:
        return "", ""


def clear() -> None:
    try:
        if FILE.exists():
            FILE.unlink()
    except Exception:
        pass


def has_account() -> bool:
    return bool(load()[1])
