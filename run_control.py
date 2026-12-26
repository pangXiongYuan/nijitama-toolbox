"""刷本任务协作取消：停止不走普通错误重试。"""


class StopRequested(BaseException):
    """仅由任务最外层捕获；不允许页面异常恢复逻辑吞掉停止请求。"""


def checkpoint(stop_check):
    if stop_check is not None and stop_check():
        raise StopRequested()


def wait_ms(page, ms, stop_check):
    """等待时继续派发 Playwright 事件，每次最多等待 80 毫秒。"""
    checkpoint(stop_check)
    if stop_check is None:
        return page.wait_for_timeout(ms)
    remaining = ms
    while remaining > 0:
        step = min(remaining, 80)
        page.wait_for_timeout(step)
        checkpoint(stop_check)
        remaining -= step

