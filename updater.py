# -*- coding: utf-8 -*-
"""
updater.py —— 检查更新 + 一键更新

只对打包版（PyInstaller onedir）生效；源码版直接跳过，免得把 pythonw 换掉。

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

EXE = 'nijitama-toolbox.exe'
# 独立进程等旧版退出。仅移动三个程序项；未完成恢复时保留备份。
APPLY = r"""
$ErrorActionPreference = 'Stop'
$base = (Get-Location).Path
$jobDir = Join-Path $base $env:NIJI_JOB
$old = Join-Path $jobDir 'old'
$new = Join-Path $jobDir 'new'
$exe = Join-Path $base 'nijitama-toolbox.exe'
$parentApp = Get-Process -Id $env:NIJI_PARENT -ErrorAction SilentlyContinue
function Notify-Update($message) {
    try { Add-Content -LiteralPath (Join-Path $base 'update-error.log') -Value $message -Encoding UTF8 } catch {}
    try { [void](New-Object -ComObject WScript.Shell).Popup($message, 20, '工具箱更新', 48) } catch {}
}
if ($parentApp -and !$parentApp.WaitForExit(120000)) {
    Notify-Update '旧版仍在运行，尚未替换文件。请完全退出工具箱后重试。'
    exit 2
}
$child = $null
$restore = @()
$installed = @()
try {
    foreach ($item in @('nijitama-toolbox.exe','_internal','docs')) {
        $dest = Join-Path $base $item
        if (Test-Path -LiteralPath $dest) {
            Move-Item -LiteralPath $dest -Destination $old
            $restore += $item
        }
        Move-Item -LiteralPath (Join-Path $new $item) -Destination $base
        $installed += $item
    }
    $child = Start-Process -FilePath $exe -WorkingDirectory $base -PassThru
    for ($i=0; $i -lt 240; $i++) {
        if (Test-Path -LiteralPath (Join-Path $jobDir 'ready')) {break}
        if ($child.WaitForExit(250)) {throw 'Startup failed'}
    }
    $ready = Join-Path $jobDir 'ready'
    if (!(Test-Path -LiteralPath $ready)) {
        Notify-Update "新版启动超过一分钟。若一直无响应，请关闭新版，退出后会尝试恢复旧版。旧版备份：$old"
        while (!(Test-Path -LiteralPath $ready)) {
            if ($child.WaitForExit(1000)) {break}
        }
        if (!(Test-Path -LiteralPath $ready)) {throw '新版未完成启动就退出了。'}
    }
} catch {
    $reason = $_.Exception.Message
    if ($child -and !$child.HasExited) {
        Notify-Update "新版仍在运行，已保留备份：$old。请先退出工具箱再手动恢复。$reason"
        exit 3
    }
    try {
        foreach ($item in $installed) {Move-Item -LiteralPath (Join-Path $base $item) -Destination $new}
        foreach ($item in $restore) {Move-Item -LiteralPath (Join-Path $old $item) -Destination $base}
    } catch {
        Notify-Update "恢复未完成。请关闭工具箱，保留现有文件，并从 $old 恢复剩余备份。$reason $_"
        exit 4
    }
    $env:NIJI_JOB = $null
    Notify-Update "更新失败，已恢复旧版。$reason"
    Start-Process -FilePath $exe -WorkingDirectory $base
    exit 1
}
Remove-Item -LiteralPath $jobDir -Recurse -Force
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
       "update_url": ..., "size": ...}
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
        'size': 0,
    }
    if not re.fullmatch(r'[0-9]+[.][0-9]+[.][0-9]+', tag):
        return None
    for suffix in ('', '-full', '-update'):
        for a in data.get('assets') or []:
            if a.get('name') == f'nijitama-toolbox-v{tag}{suffix}.zip' and a.get('browser_download_url'):
                info.update(update_url=a['browser_download_url'], size=int(a.get('size') or 0), digest=a.get('digest'))
                return info
    return info


def download(url, dst, timeout=60, progress=None, status=None, info=None, cancel=None):
    """
    下载到 dst，直连失败自动走镜像。返回 (ok, msg)。

    progress(got, total)：已经下载多少字节、总大小（拿不到总大小就是 0）。
    status(msg)：当前在干什么（连服务器 / 正在试备用源），给界面显示用。
    """
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    last = ""
    import hashlib
    info = info or {}
    digest = info.get('digest')
    urls = (url,)
    if digest and digest.startswith('sha256:'):
        urls += tuple(m + url for m in MIRRORS)
    for idx, u in enumerate(urls):
        if cancel and cancel.is_set():
            return False, '已取消'
        if status is not None:
            try:
                status("正在连接更新服务器…" if idx == 0
                       else "直连失败，正在尝试备用下载源 %d/%d…" % (idx, len(urls) - 1))
            except Exception:
                pass
        if cancel and cancel.is_set():
            return False, '已取消'
        tmp = None
        try:
            import requests
            with requests.get(u, stream=True, timeout=(6, 30)) as r:
                if r.status_code != 200:
                    last = "HTTP %s" % r.status_code
                    continue
                import tempfile
                with tempfile.NamedTemporaryFile(dir=dst.parent, suffix=".part", delete=False) as part:
                    tmp = Path(part.name)
                total = 0
                try:
                    total = int(r.headers.get("content-length") or 0)
                except Exception:
                    total = 0
                total = info.get('size') or total
                checksum = hashlib.sha256()
                got = 0
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(65536):
                        if chunk:
                            if cancel and cancel.is_set():
                                return False, '已取消'
                            checksum.update(chunk)
                            f.write(chunk)
                            got += len(chunk)
                            if progress is not None:
                                try:
                                    progress(got, total)
                                except Exception:
                                    pass
                if cancel and cancel.is_set():
                    return False, '已取消'
                size = tmp.stat().st_size
                if (total and size != total) or (digest and digest != 'sha256:' + checksum.hexdigest()):
                    last = '更新包校验失败'
                    continue
                if size < 1024:
                    tmp.unlink(missing_ok=True)
                    last = "下载内容太小（%d 字节）" % size
                    continue
                if cancel and cancel.is_set():
                    return False, '已取消'
                tmp.replace(dst)
                return True, ""
        except Exception as e:
            last = str(e)
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
    return False, last or "下载失败"


def unpack(package, target, version):
    with zipfile.ZipFile(package) as z:
        prefix = '' if EXE in z.namelist() else 'nijitama-toolbox/'
        if z.read(prefix + 'docs/release-version.txt').decode().strip() != version:
            raise ValueError('更新包版本不匹配')
        for entry in z.infolist():
            name = entry.filename.removeprefix(prefix)
            if not entry.filename.startswith(prefix) or entry.is_dir():
                continue
            if name != EXE and not name.startswith(('_internal/', 'docs/')):
                raise ValueError('包内包含非程序文件')
            if any(not part or os.path.isreserved(part) or part in ('.', '..') or chr(92) in part for part in name.split('/')):
                raise ValueError('无效路径')
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(entry) as src, path.open('xb') as dst:
                shutil.copyfileobj(src, dst)
    for name in (EXE, 'docs/使用说明.txt', 'docs/功能说明.md', 'docs/CHANGELOG.md'):
        if not (target / name).stat().st_size:
            raise ValueError('程序文件为空')
    if not any((target / '_internal').glob('python3*.dll')):
        raise ValueError('缺少运行库')


def install_update(zip_path, info):
    import tempfile
    if not is_frozen():
        return False, '源码版不自动更新'
    base = Path(sys.executable).resolve().parent
    job = Path(tempfile.mkdtemp(prefix='_upgrade_', dir=base))
    try:
        (job / 'old').mkdir()
        unpack(zip_path, job / 'new', info['version'])
        (job / 'new/docs/release-notes.txt').write_text(info['notes'], encoding='utf8')
        shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        subprocess.Popen([str(shell), '-NoProfile', '-NonInteractive', '-Command', APPLY], cwd=base,
                         env=dict(os.environ, NIJI_JOB=job.name, NIJI_PARENT=str(os.getpid()),
                                  PYINSTALLER_RESET_ENVIRONMENT='1'), creationflags=_NO_WINDOW)
        return True, ''
    except Exception as e:
        shutil.rmtree(job, ignore_errors=True)
        return False, '准备更新失败：' + str(e)


def format_notes(notes, history, version, updated=False):
    headers = list(re.finditer(r'(?m)^##[ \t]+[vV]?(\d+\.\d+\.\d+)(?=\s|$).*$', history))
    current = notes.strip()
    older = []
    for i, header in enumerate(headers):
        end = headers[i + 1].start() if i + 1 < len(headers) else len(history)
        body = history[header.end():end].strip().removesuffix('---').strip()
        if header[1] == version:
            current = current or body
        elif not updated:
            older.append(header[0][3:] + '\n' + body)
    return '\n\n'.join([current or '暂无更新说明', *older])


def confirm_start():
    job = os.environ.pop('NIJI_JOB', '')
    if is_frozen() and re.fullmatch('_upgrade_[a-z0-9_]+', job):
        marker = Path(sys.executable).resolve().parent / job / 'ready'
        if marker.parent.is_dir():
            marker.touch()
            return True
    return False


def cleanup_leftovers():
    """启动时清掉上次更新留下的 _update 目录和 .bak"""
    try:
        if not is_frozen():
            return
        base = Path(sys.executable).resolve().parent
        shutil.rmtree(base / "_update", ignore_errors=True)
        # 旧版覆盖升级留下的备份可能是唯一的恢复副本。
    except Exception:
        pass
