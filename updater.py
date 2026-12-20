# -*- coding: utf-8 -*-
"""
updater.py —— 检查更新 + 一键更新

只对打包版（PyInstaller onedir）生效；源码版直接跳过，免得把 pythonw 换掉。

流程：
  检查  GitHub releases/latest 拿 tag_name（requests 直连 → curl --resolve → 放弃）
  下载  update.zip（只含 exe + docs，约 3.5 MB；直连失败自动走镜像）
  替换  解压到 <安装目录>/_update，写 _apply_update.bat，启动它之后主程序退出
        bat 等进程退出 → 备份旧 exe → xcopy 覆盖 → 重启；失败就把 .bak 还原回去

说明文档（docs/使用说明.txt、功能说明.md）也打进 update.zip：app.load_doc()
的查找顺序是「程序目录 → 程序目录/docs → 内置资源」，所以覆盖到 exe 旁边的
docs/ 就会优先于 _internal 里的那份，不用碰 _internal。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = "pangXiongYuan/nijitama-toolbox"
RELEASES_PAGE = "https://github.com/%s/releases/latest" % REPO
API = "https://api.github.com/repos/%s/releases/latest" % REPO
API_IP = "140.82.112.6"            # 本机 DNS 被污染时用这个 IP 直连
MIRRORS = ("https://ghfast.top/", "https://gh-proxy.com/")   # release 下载镜像

_NO_WINDOW = 0x08000000            # CREATE_NO_WINDOW
_DETACHED = 0x00000008             # DETACHED_PROCESS
if os.name != "nt":
    _NO_WINDOW = _DETACHED = 0

BAT = r"""@echo off
chcp 65001 >nul
set "DEST=%~dp0"
set "SRC=%~dp0_update"
ping 127.0.0.1 -n 4 >nul
copy /y "%DEST%nijitama-toolbox.exe" "%DEST%nijitama-toolbox.exe.bak" >nul 2>&1
xcopy /s /e /i /y "%SRC%\*" "%DEST%" >nul
if errorlevel 1 goto fail
start "" "%DEST%nijitama-toolbox.exe"
rd /s /q "%SRC%" >nul 2>&1
del "%~f0" >nul 2>&1
exit /b 0
:fail
copy /y "%DEST%nijitama-toolbox.exe.bak" "%DEST%nijitama-toolbox.exe" >nul 2>&1
start "" "%DEST%nijitama-toolbox.exe"
exit /b 1
"""


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def current_version():
    try:
        from version import VERSION
        return VERSION
    except Exception:
        return "0.0.0"


def ver_tuple(s):
    """'1.9.10' → (1, 9, 10)；非数字一律当 0"""
    nums = re.findall(r"\d+", str(s or ""))
    return tuple(int(x) for x in nums[:3]) + (0,) * (3 - len(nums[:3]))


def _curl_json(url, resolve=None, timeout=12):
    curl = shutil.which("curl") or "curl"
    cmd = [curl, "-sS", "-L", "--max-time", str(timeout)]
    if resolve:
        cmd += ["--resolve", resolve]
    cmd.append(url)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 3,
                           encoding="utf-8", errors="replace",
                           creationflags=_NO_WINDOW)
        if p.returncode == 0 and (p.stdout or "").strip():
            return json.loads(p.stdout)
    except Exception:
        pass
    return None


def fetch_latest(timeout=5):
    """
    查最新版。返回 dict：
      {"version": "1.9.11", "notes": "...", "have_update": bool,
       "update_url": ..., "full_url": ...}
    连不上就返回 None（调用方静默跳过）。
    """
    data = None
    try:
        import requests
        r = requests.get(API, timeout=timeout,
                         headers={"Accept": "application/vnd.github+json"})
        if r.status_code == 200:
            data = r.json()
    except Exception:
        data = None
    if not data:
        data = _curl_json(API, resolve="api.github.com:443:%s" % API_IP)
    if not isinstance(data, dict):
        return None

    tag = str(data.get("tag_name") or "").lstrip("vV")
    if not tag:
        return None
    info = {
        "version": tag,
        "notes": str(data.get("body") or ""),
        "have_update": ver_tuple(tag) > ver_tuple(current_version()),
        "update_url": None,
        "full_url": None,
    }
    for a in data.get("assets") or []:
        name = str(a.get("name") or "").lower()
        url = a.get("browser_download_url")
        if not url:
            continue
        if name.endswith("update.zip"):
            info["update_url"] = url
        elif name.endswith("full.zip"):
            info["full_url"] = url
    return info


def download(url, dst, timeout=60, progress=None, status=None):
    """
    下载到 dst，直连失败自动走镜像。返回 (ok, msg)。

    progress(got, total)：已经下载多少字节、总大小（拿不到总大小就是 0）。
    status(msg)：当前在干什么（连服务器 / 正在试备用源），给界面显示用。
    """
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    last = ""
    urls = (url,) + tuple(m + url for m in MIRRORS)
    for idx, u in enumerate(urls):
        if status is not None:
            try:
                status("正在连接更新服务器…" if idx == 0
                       else "直连失败，正在尝试备用下载源 %d/%d…" % (idx, len(urls) - 1))
            except Exception:
                pass
        try:
            import requests
            with requests.get(u, stream=True, timeout=(6, 30)) as r:
                if r.status_code != 200:
                    last = "HTTP %s" % r.status_code
                    continue
                tmp = dst.with_name(dst.name + ".part")
                total = 0
                try:
                    total = int(r.headers.get("content-length") or 0)
                except Exception:
                    total = 0
                got = 0
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(65536):
                        if chunk:
                            f.write(chunk)
                            got += len(chunk)
                            if progress is not None:
                                try:
                                    progress(got, total)
                                except Exception:
                                    pass
                size = tmp.stat().st_size
                if size < 1024:
                    tmp.unlink(missing_ok=True)
                    last = "下载内容太小（%d 字节）" % size
                    continue
                tmp.replace(dst)
                return True, ""
        except Exception as e:
            last = str(e)
    return False, last or "下载失败"


def install_update(zip_path):
    """
    解压 + 写 bat + 启动 bat。调用方拿到 True 后要立刻退出主程序。
    返回 (ok, msg)
    """
    if not is_frozen():
        return False, "源码版不自动更新"
    base = Path(sys.executable).resolve().parent
    stage = base / "_update"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(stage)
    except Exception as e:
        shutil.rmtree(stage, ignore_errors=True)
        return False, "解压失败：%s" % e
    # exe 可能在压缩包根目录，也可能被套了一层文件夹（打 zip 时手滑点进目录）
    exes = sorted(stage.rglob("nijitama-toolbox.exe")) or sorted(stage.rglob("*.exe"))
    if not exes:
        shutil.rmtree(stage, ignore_errors=True)
        return False, "更新包里没有 exe"
    exe = exes[0]
    if exe.parent != stage:
        src_dir = exe.parent
        for p in list(src_dir.iterdir()):
            shutil.move(str(p), str(stage / p.name))
        shutil.rmtree(src_dir, ignore_errors=True)
    bat = base / "_apply_update.bat"
    try:
        bat.write_text(BAT, encoding="utf-8")
        subprocess.Popen(["cmd", "/c", str(bat)], cwd=str(base),
                         creationflags=_DETACHED | _NO_WINDOW, close_fds=True)
    except Exception as e:
        return False, "启动更新脚本失败：%s" % e
    return True, ""


def cleanup_leftovers():
    """启动时清掉上次更新留下的 _update 目录和 .bak"""
    try:
        if not is_frozen():
            return
        base = Path(sys.executable).resolve().parent
        shutil.rmtree(base / "_update", ignore_errors=True)
        for p in base.glob("nijitama-toolbox.exe.bak"):
            try:
                p.unlink()
            except Exception:
                pass
    except Exception:
        pass
