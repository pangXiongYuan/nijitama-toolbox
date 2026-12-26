# -*- coding: utf-8 -*-
"""模拟测试：停止在任务边界收尾、保留浏览器，不进入重试或正常关窗。"""
import unittest
from types import SimpleNamespace
from unittest import mock

import farmcore
import run_control
from run_control import StopRequested
from worker_tasks import BattleTasks
import worker_tasks
import worker_browser
from worker_browser import BrowserSession, _KEEP_BROWSERS


def _page_wait(page, ms):
    page.waits.append(ms)
    page.on_wait()


class FakePage:
    def __init__(self, on_wait=None):
        self.waits = []
        self.on_wait = on_wait or (lambda: None)
        self.wait_for_timeout = lambda ms: _page_wait(self, ms)


class Sig:
    def __init__(self):
        self.items = []

    def emit(self, *args):
        self.items.append(args)


class FakeHost:
    def __init__(self, g, stop_flag, cfg):
        self.g = g
        self._state = stop_flag
        self.cfg = cfg
        self._start_done = 0
        self._mode = "attach"
        self._reloaded = False
        self.sig_log = Sig()
        self.sig_status = Sig()
        self.sig_done = Sig()
        self.sig_progress = Sig()
        self.finished = []
        self.closed = 0

    def _stopped(self):
        return self._state["stop"]

    def _connect(self):
        return SimpleNamespace(url="https://example.test/home")

    def _set_game(self, g):
        # 构造后、其它任何调用之前就必须已经挂上取消回调。
        self.asserted = g.cancel_check is not None
        self.g = g

    def _wait_if_paused(self):
        pass

    def _sleep_between(self, seconds):
        pass

    def _close_browser(self):
        self.closed += 1

    def _finish(self, keep):
        self.finished.append(keep)

    def is_paused(self):
        return False


class FakeGame:
    def __init__(self, page, log=None):
        self.page = page
        self.log = log
        self.cancel_check = None
        self.release_calls = 0
        self.run_battle_calls = 0
        self.start_battle_calls = 0
        self.choose_calls = 0
        self.settle_calls = 0

    def release_mouse(self):
        self.release_calls += 1

    def screen_label(self, snap=None):
        return "stage"

    def boot(self, reuse=False):
        return True

    def ensure_stage_select(self, **kwargs):
        return True

    def to_battle_list(self, **kwargs):
        return True

    def click_card_smart(self, *args):
        return True

    def start_battle(self):
        self.start_battle_calls += 1
        return "ok"

    def run_battle(self, **kwargs):
        self.run_battle_calls += 1
        return "stage"

    def choose_stay(self):
        self.choose_calls += 1
        return True


class TaskStopTests(unittest.TestCase):
    def _run(self, cfg, g_maker, stop_flag):
        host = FakeHost(None, stop_flag, cfg)
        with mock.patch("worker_tasks.Game", side_effect=g_maker), \
                mock.patch("worker_tasks.gamebot.on_login_page", return_value=False):
            tasks = BattleTasks(host)
            tasks.execute()
        return host

    def test_cancel_check_assigned_before_any_action_and_stop_releases_game_only(self):
        state = {"stop": False}
        made = []

        def make_g(page, log=None):
            g = FakeGame(page, log)
            g.cancel_check = None
            # 回调已经赋好；这里只记录随后 release_mouse 触发停止。
            def release():
                g.release_calls += 1
                state["stop"] = True
            g.release_mouse = release
            made.append(g)
            return g

        host = self._run({"runs": 1, "stages": [{"title": "A"}]}, make_g, state)
        self.assertTrue(host.asserted)
        g = made[0]
        self.assertIs(g.cancel_check.__self__, host)
        self.assertEqual(host.sig_done.items, [("已停止", 0)])
        self.assertEqual(host.finished, [True])
        self.assertEqual(host.closed, 0)
        self.assertEqual(g.run_battle_calls, 0)
        self.assertEqual(g.start_battle_calls, 0)

    def test_real_run_once_stop_propagates_and_no_retry_or_settle(self):
        state = {"stop": False}
        made = []
        cfg = {"runs": 3, "interval": 0, "after": "close", "entry": "junreki",
               "chapter": {"title": "c"}, "stages": [{"title": "A"}]}

        def make_g(page, log=None):
            g = FakeGame(page, log)

            def start():
                g.start_battle_calls += 1
                state["stop"] = True   # 模拟点击后、出阵前被停止
                return "ok"
            g.start_battle = start
            made.append(g)
            return g

        host = FakeHost(None, state, cfg)
        with mock.patch("worker_tasks.Game", side_effect=make_g), \
                mock.patch("worker_tasks.gamebot.on_login_page", return_value=False), \
                mock.patch.object(farmcore, "ensure_battle_list", return_value=True):
            BattleTasks(host).execute()
        g = made[0]
        self.assertEqual(g.start_battle_calls, 1)
        self.assertEqual(g.run_battle_calls, 0)
        self.assertEqual(g.settle_calls, 0)
        self.assertEqual(g.choose_calls, 0)
        self.assertEqual(host.sig_done.items, [("已停止", 0)])
        self.assertEqual(host.finished, [True])
        self.assertEqual(host.closed, 0)

    def test_stop_during_interval_skips_normal_close(self):
        state = {"stop": False}
        cfg = {"runs": 2, "interval": 5, "after": "close", "entry": "junreki",
               "chapter": {"title": "c"}, "stages": [{"title": "A"}]}
        made = []

        def make_g(page, log=None):
            g = FakeGame(page, log)
            made.append(g)
            return g

        with mock.patch.object(farmcore, "ensure_battle_list", return_value=True), \
                mock.patch.object(worker_tasks.farmcore, "run_once", return_value="ok"), \
                mock.patch.object(worker_tasks, "weekdaylog", create=True):
            host = FakeHost(None, state, cfg)
            host._sleep_between = lambda seconds: state.__setitem__("stop", True)
            with mock.patch("worker_tasks.Game", side_effect=make_g), \
                    mock.patch("worker_tasks.gamebot.on_login_page", return_value=False):
                BattleTasks(host).execute()
        self.assertEqual(host.sig_done.items, [("已停止", 1)])
        self.assertEqual(host.finished, [True])
        self.assertEqual(host.closed, 0)
        self.assertEqual(made[0].settle_calls, 0)

    def test_normal_completion_after_close_still_closes(self):
        state = {"stop": False}
        cfg = {"runs": 1, "interval": 0, "after": "close", "entry": "junreki",
               "chapter": {"title": "c"}, "stages": [{"title": "A"}]}
        with mock.patch.object(farmcore, "ensure_battle_list", return_value=True), \
                mock.patch.object(worker_tasks.farmcore, "run_once", return_value="ok"):
            host = self._run(cfg, lambda page, log=None: FakeGame(page, log), state)
        self.assertEqual(host.sig_done.items, [("完成 1 轮", 1)])
        self.assertEqual(host.closed, 1)
        self.assertEqual(host.finished, [False])


class FarmcoreStopTests(unittest.TestCase):
    def test_ensure_battle_list_stopped_before_snapshot_no_auto_action(self):
        g = mock.Mock()
        with self.assertRaises(StopRequested):
            farmcore.ensure_battle_list(g, mock.Mock(), stop_check=lambda: True)
        g.snapshot.assert_not_called()

    def test_ensure_weekday_stop_during_probe_does_not_open(self):
        g = mock.Mock()
        state = {"stop": False}
        g.snapshot.return_value = {"screen": "stage", "layer": "weekday"}

        def ready():
            state["stop"] = True
            return False
        g.weekday_ready.side_effect = ready
        with self.assertRaises(StopRequested):
            farmcore.ensure_battle_list(g, mock.Mock(), entry="weekday",
                                        stop_check=lambda: state["stop"])
        g.open_weekday.assert_not_called()

    def test_run_once_stop_after_click_raises_without_entering_battle(self):
        state = {"stop": False}
        g = mock.Mock()
        g.click_card_smart.return_value = True
        g.start_battle.return_value = "ok"

        def start():
            state["stop"] = True
            return "ok"
        g.start_battle.side_effect = start
        with self.assertRaises(StopRequested):
            farmcore.run_once(g, 1, {"title": "A"}, mock.Mock(),
                              stop_check=lambda: state["stop"])
        g.run_battle.assert_not_called()
        g.shot.assert_not_called()

    def test_shortage_wait_uses_cancellable_wait_and_raises(self):
        state = {"stop": False}
        g = mock.Mock()
        g.click_card_smart.return_value = None
        g.shortage_text.return_value = "不足"
        g.find_by_handler.return_value = [1]
        page = FakePage()

        def on_wait():
            if len(page.waits) >= 2:
                state["stop"] = True
        page.on_wait = on_wait
        g.page = page
        with self.assertRaises(StopRequested):
            farmcore.run_once(g, 1, {"title": "A"}, mock.Mock(),
                              stop_check=lambda: state["stop"])
        self.assertEqual(page.waits, [80, 80])
        g.shot.assert_not_called()


class BrowserResourceTests(unittest.TestCase):
    def test_open_stopped_before_connect_does_not_start_playwright(self):
        session = BrowserSession({})
        start = mock.patch("worker_browser.sync_playwright").start()
        try:
            with self.assertRaises(StopRequested):
                session.open(mode="auto", stop_check=lambda: True)
            start.start.assert_not_called()
        finally:
            mock.patch.stopall()

    def test_stop_while_waiting_for_port_then_keep_retains_playwright(self):
        state = {"stop": False}
        session = BrowserSession({}, log=lambda m: None)
        pw = mock.Mock()
        pw.stop = mock.Mock()
        fake_sp = mock.Mock()
        fake_sp.start.return_value = pw
        before = len(_KEEP_BROWSERS)
        try:
            with mock.patch("worker_browser.sync_playwright", return_value=fake_sp), \
                    mock.patch("worker_browser.cdp_alive", return_value=False), \
                    mock.patch("worker_browser.spawn_chrome") as spawned:
                def sleep(_):
                    state["stop"] = True
                with mock.patch("worker_browser.time.sleep", side_effect=sleep):
                    with self.assertRaises(StopRequested):
                        session.open(mode="auto", stop_check=lambda: state["stop"])
                spawned.assert_called_once()
            session.dispose(keep=True)
            pw.stop.assert_not_called()
            self.assertEqual(len(_KEEP_BROWSERS), before + 1)
        finally:
            del _KEEP_BROWSERS[before:]

    def test_dispose_without_keep_stops_playwright_but_does_not_close_browser(self):
        session = BrowserSession({})
        session.pw = mock.Mock()
        pw = session.pw
        session.browser = mock.Mock()
        session.dispose(keep=False)
        pw.stop.assert_called_once()
        session.browser.close.assert_not_called()
        session.dispose(keep=False)
        pw.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
