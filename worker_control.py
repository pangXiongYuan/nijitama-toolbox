# -*- coding: utf-8 -*-
"""运行控制：停止/暂停状态与等待，不依赖 Qt 或 Playwright。"""
import threading
import time

from run_control import StopRequested, checkpoint


class RunControl:
    """停止优先于暂停；所有等待都可被停止立即唤醒。"""

    def __init__(self):
        self._stop = threading.Event()
        self._pause = threading.Event()

    def request_stop(self):
        self._stop.set()
        self._pause.clear()          # 停止优先，顺手把暂停解除

    def request_pause(self):
        if not self._stop.is_set():
            self._pause.set()

    def request_resume(self):
        self._pause.clear()

    def is_stopped(self) -> bool:
        return self._stop.is_set()

    def is_paused(self) -> bool:
        return self._pause.is_set() and not self._stop.is_set()

    def checkpoint(self):
        checkpoint(self._stop.is_set)

    def wait_if_paused(self, on_status=None, on_log=None):
        """暂停时挂起：不占 CPU，也不碰游戏；停止或继续都会立刻醒来。"""
        if not self.is_paused():
            return
        if on_status:
            on_status("已暂停（点「继续」接着刷）")
        if on_log:
            on_log(">>> 已暂停，脚本停手；点「继续」接着刷")
        while self._pause.is_set() and not self._stop.is_set():
            self._pause.wait(0.1)
        if not self._stop.is_set():
            if on_status:
                on_status("继续刷本")
            if on_log:
                on_log(">>> 已继续")

    def sleep_between(self, seconds: float, on_status=None, on_log=None):
        """轮间隔；中途暂停就挂起，点停止立刻返回。"""
        end = time.monotonic() + max(seconds, 0.0)
        while not self._stop.is_set() and time.monotonic() < end:
            if self._pause.is_set():
                self.wait_if_paused(on_status, on_log)
                return
            self._stop.wait(min(0.05, max(0.0, end - time.monotonic())))
