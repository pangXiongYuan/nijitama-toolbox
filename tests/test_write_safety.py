import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from threading import Event
import config
import updater


class WriteSafety(unittest.TestCase):
    def test_download_cancel_at_last_progress(self):
        with tempfile.TemporaryDirectory() as d, patch("requests.get") as get:
            dst = Path(d) / "update.zip"
            dst.write_bytes(b"original")
            event = Event()
            r = get.return_value.__enter__.return_value
            r.status_code = 200
            r.headers = {}
            r.iter_content.return_value = [b"x" * 2048]
            ok, reason = updater.download("https://example.invalid/", dst, cancel=event,
                                          progress=lambda *_: event.set())
            self.assertFalse(ok)
            self.assertIn("取消", reason)
            self.assertEqual(dst.read_bytes(), b"original")
            self.assertEqual(list(Path(d).iterdir()), [dst])

    def test_invalid_input_and_failed_save_leave_previous_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            with patch.multiple(config, DATA=Path(d), CFG_FILE=path):
                path.write_text("[]")
                self.assertIsInstance(config.load(), dict)
                self.assertEqual(path.read_text(), "[]")
                config.save({"browser": "edge"})
                config.save({"invalid": object()})
                self.assertEqual(config.load()["browser"], "edge")
                self.assertEqual(list(Path(d).iterdir()), [path])
