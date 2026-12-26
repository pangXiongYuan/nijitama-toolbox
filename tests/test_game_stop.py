"""协作取消：游戏输入在模拟前、等待中可停，鼠标按下后必定释放。"""

import unittest

import run_control
from gamebot import Game


class FakeMouse:
    def __init__(self, page):
        self.page = page
        self.pressed = False

    def click(self, x, y, **kwargs):
        self.page.actions.append(("click", x, y))

    def move(self, x, y, **kwargs):
        self.page.actions.append(("move", x, y))

    def down(self, **kwargs):
        self.pressed = True
        self.page.actions.append(("down",))

    def up(self):
        self.pressed = False
        self.page.actions.append(("up",))


class FakeKeyboard:
    def __init__(self, page):
        self.page = page

    def press(self, key, **kwargs):
        self.page.actions.append(("key", key))

    def type(self, text, **kwargs):
        self.page.actions.append(("type", text))


class FakePage:
    def __init__(self, on_wait=None):
        self.actions = []
        self.waits = []
        self.on_wait = on_wait
        self.mouse = FakeMouse(self)
        self.keyboard = FakeKeyboard(self)

    def wait_for_timeout(self, ms):
        self.waits.append(ms)
        if self.on_wait is not None:
            self.on_wait(len(self.waits), ms)

    def evaluate(self, *args):
        self.actions.append(("evaluate",))

    def goto(self, url, **kwargs):
        self.actions.append(("goto", url))


class GameStopTests(unittest.TestCase):
    def make_game(self, page=None):
        game = Game(page or FakePage(), log=lambda *a, **k: None)
        return game

    def test_click_cancelled_before_dispatch(self):
        page = FakePage()
        game = self.make_game(page)
        game.cancel_check = lambda: True
        for call in (lambda: game.mouse_click(10, 20),
                     lambda: game.mouse_move(10, 20),
                     lambda: game.mouse_down(),
                     lambda: game.key_press("Enter"),
                     lambda: game.key_type("x"),
                     lambda: game.goto("https://example.invalid/"),
                     lambda: game.js("()=>1")):
            with self.subTest(call=call):
                with self.assertRaises(run_control.StopRequested):
                    call()
        self.assertEqual(page.actions, [])

    def test_click_stop_from_callback_before_dispatch(self):
        page = FakePage()
        game = self.make_game(page)
        for call in (lambda: game.mouse_click(10, 20),
                     lambda: game.key_press("Enter"),
                     lambda: game.goto("https://example.invalid/"),
                     lambda: game.js("()=>1"),
                     lambda: game.mouse_down()):
            called = []

            def stop():
                called.append(True)
                return True

            game.cancel_check = stop
            with self.subTest(call=call):
                with self.assertRaises(run_control.StopRequested):
                    call()
                self.assertEqual(called, [True])
        self.assertEqual(page.actions, [])

    def test_cancel_during_wait_uses_short_slices(self):
        stopped = {"value": False}

        def on_wait(count, ms):
            if count == 2:
                stopped["value"] = True

        page = FakePage(on_wait=on_wait)
        game = self.make_game(page)
        game.cancel_check = lambda: stopped["value"]
        with self.assertRaises(run_control.StopRequested):
            game.wait_ms(10000)
        # 取消沿 run_control.wait_ms 的 80ms 分片生效，不会把长等待睡完。
        self.assertEqual(page.waits, [80, 80])

    def test_wait_cancelled_before_first_slice(self):
        page = FakePage()
        game = self.make_game(page)
        game.cancel_check = lambda: True
        with self.assertRaises(run_control.StopRequested):
            game.wait_ms(1000)
        self.assertEqual(page.waits, [])

    def test_swipe_releases_mouse_when_cancelled_after_press(self):
        page = FakePage()
        game = self.make_game(page)
        game.sv_rect = lambda: (0, 0, 400, 600)
        # 按下后的等待首次检查即取消。
        page.mouse.down = self._down_then_cancel(page, game)
        with self.assertRaises(run_control.StopRequested):
            game.swipe_list(-240)
        self.assertFalse(page.mouse.pressed)
        self.assertEqual([a[0] for a in page.actions], ["move", "down", "up"])

    @staticmethod
    def _down_then_cancel(page, game):
        original_down = page.mouse.down

        def down(**kwargs):
            original_down(**kwargs)
            game.cancel_check = lambda: True

        return down

    def test_swipe_releases_mouse_when_cancelled_mid_drag(self):
        stopped = {"value": False}

        def on_wait(count, ms):
            # 第一次等待在按下前；第二次是拖拽分片，模拟等待中取消。
            if count == 2:
                stopped["value"] = True

        page = FakePage(on_wait=on_wait)
        game = self.make_game(page)
        game.cancel_check = lambda: stopped["value"]
        game.sv_rect = lambda: (0, 0, 400, 600)
        with self.assertRaises(run_control.StopRequested):
            game.swipe_list(-240)
        self.assertFalse(page.mouse.pressed)
        self.assertEqual([a[0] for a in page.actions], ["move", "down", "move", "up"])

    def test_without_callback_still_works(self):
        page = FakePage()
        game = self.make_game(page)
        self.assertIsNone(game._cancel_check())
        game.mouse_click(3, 4)
        game.wait_ms(120)
        self.assertEqual(page.actions, [("click", 3, 4)])
        self.assertEqual(page.waits, [120])


if __name__ == "__main__":
    unittest.main()
