# -*- coding: utf-8 -*-
"""浏览器连接与资源归属：谁创建、谁保留、谁关闭都在这里决定。

Playwright 同步 API 仍然只在调用它的工作线程里创建和使用；本模块不碰界面，
也不启动线程。任务被停止时一律保留浏览器，只有正常按 after=close 结束才关闭。
"""
import socket
import time

from playwright.sync_api import sync_playwright

from gamebot import attach, spawn_chrome
from run_control import checkpoint


_KEEP_BROWSERS = []  # 保活容器：keep / 被停止时把整组引用留在这里，防止被回收


class BrowserConnectError(RuntimeError):
    """连不上或启动不了浏览器；消息可以直接展示给用户。"""


class SetupAbort(Exception):
    """连接失败已向用户提示，任务边界安静收尾即可。"""


def cdp_alive(port=9222) -> bool:
    s = socket.socket()
    s.settimeout(0.6)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def stop_playwright(pw):
    if pw is None:
        return
    try:
        pw.stop()
    except Exception:
        pass


class BrowserSession:
    """一次任务用到的 Playwright / 浏览器 / 页面引用。

    open() 只负责连接（或一条龙启动并连接）；dispose(keep=True) 保留浏览器，
    dispose(keep=False) 只停掉 Playwright，不擅自关闭用户的浏览器。
    """

    def __init__(self, cfg: dict, log=None, status=None):
        self.cfg = dict(cfg or {})
        self.log = log or (lambda _msg: None)
        self.status = status or (lambda _msg: None)
        self.pw = None
        self.browser = None
        self.ctx = None
        self.page = None
        self._retained = False

    @property
    def port(self) -> int:
        return int(self.cfg.get("cdp_port", 9222))

    def open(self, mode="attach", stop_check=None):
        checkpoint(stop_check)
        port = self.port
        if mode == "attach":
            self.status("连接已打开的游戏窗口…")
            if not cdp_alive(port):
                raise BrowserConnectError(
                    f"连不上游戏窗口（端口 {port}）。请先点【启动游戏】，"
                    f"等画面出来后点【开始刷本】")
            self.pw = sync_playwright().start()
            checkpoint(stop_check)
            self.browser, self.ctx, self.page = attach(self.pw, port)
        else:
            # 一条龙：浏览器由本程序独立启动，再用 CDP 接管。
            if cdp_alive(port):
                self.log("检测到已有游戏窗口，直接连接")
                self.pw = sync_playwright().start()
                checkpoint(stop_check)
                self.browser, self.ctx, self.page = attach(self.pw, port)
            else:
                cfg = self.cfg
                self.status("启动浏览器…")
                self.pw = sync_playwright().start()
                checkpoint(stop_check)
                headless = bool(cfg.get("headless", False))
                mute = headless or not bool(cfg.get("sound", True))
                spawn_chrome(
                    profile_dir=None, port=port,
                    browser=str(cfg.get("browser") or "edge"),
                    custom_path=str(cfg.get("browser_path") or ""),
                    width=int(cfg.get("width", 1024)),
                    height=int(cfg.get("height", 600)),
                    maximized=bool(cfg.get("maximized", False)),
                    headless=headless, mute=mute,
                    gpu_mode=str(cfg.get("gpu_mode", "auto")))
                if not self._wait_port(port, 45, stop_check):
                    raise BrowserConnectError("浏览器启动超时（调试端口未就绪）")
                self.log("浏览器已启动（独立进程）")
                checkpoint(stop_check)
                self.browser, self.ctx, self.page = attach(self.pw, port)
        checkpoint(stop_check)
        self.page.set_default_timeout(20000)
        return self.page

    def _wait_port(self, port, timeout, stop_check=None) -> bool:
        """等调试端口并且每小段都可取消；停止时由 checkpoint 抛出。"""
        deadline = time.monotonic() + max(float(timeout), 0.0)
        while True:
            checkpoint(stop_check)
            if cdp_alive(port):
                return True
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            time.sleep(min(0.25, left))

    def close_browser(self):
        """正常结束且 after=close 时关闭；关闭出错只记日志，不盖住任务结果。"""
        try:
            if self.browser is not None:
                self.browser.close()
            elif self.ctx is not None:
                self.ctx.close()
        except Exception as e:
            self.log(f"关闭浏览器时出错：{e}")

    def retain(self):
        if self._retained:
            return
        refs = (self.pw, self.browser, self.ctx)
        if any(x is not None for x in refs):
            _KEEP_BROWSERS.append(refs)
            self._retained = True

    def dispose(self, keep=False):
        """任务收尾：保留整组引用，或只停 Playwright。重复调用安全。"""
        if keep:
            self.retain()
        else:
            stop_playwright(self.pw)
            self.pw = None
