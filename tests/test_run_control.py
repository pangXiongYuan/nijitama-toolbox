import unittest
from types import SimpleNamespace
from threading import Event
from run_control import StopRequested, wait_ms, checkpoint


class CancelFlow(unittest.TestCase):
    def test_stop_during_wait_skips_retry_and_followup(self):
        stop = Event()
        actions = []

        def wait(ms):
            actions.append(ms)
            stop.set()

        with self.assertRaises(StopRequested):
            try:
                wait_ms(SimpleNamespace(wait_for_timeout=wait), 3000, stop.is_set)
                actions.append("click")
            except Exception:
                actions.append("retry")
            finally:
                actions.append("release")
        self.assertEqual(len(actions), 2)
        self.assertLessEqual(actions[0], 100)
        self.assertEqual(actions[-1], "release")

    def test_independent_restart(self):
        old, new = Event(), Event()
        old.set()
        with self.assertRaises(StopRequested):
            checkpoint(old.is_set)
        waits = []
        wait_ms(SimpleNamespace(wait_for_timeout=waits.append), 321, new.is_set)
        self.assertEqual(sum(waits), 321)
