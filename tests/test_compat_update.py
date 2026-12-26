# -*- coding: utf-8 -*-
"""离线兼容性审查：只用临时假配置、假账号、假压缩包和假的 HTTP 响应。"""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

import account
import config
import updater


def _legacy_junreki(**overrides):
    data = {
        "stage_type": "junreki",
        "stage_title": "武蔵国　江戸　火事",
        "stage_sub": "戦場　其の四",
        "stage_idx": 3,
        "stage_keywords": ["江戸", "火事"],
        "junreki_stages": [{"title": "江戸　火事", "sub": "其の一"}],
        "weekday_stages": [],
        "weekday_day": "",
        "weekday_remind_day": "2026-11-16",
        "lang_mode": "ja",
        "runs": 9,
        "interval": 1.25,
        "mode": "oneclick",
        "after": "close",
        "window_mode": "max",
    }
    data.update(overrides)
    return data


class ConfigCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "config.json"
        self._patcher = patch.multiple(config, DATA=self.dir, CFG_FILE=self.path)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    def _write(self, data):
        self.path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_fresh_install_uses_new_defaults_without_creating_file(self):
        cfg = config.load()
        self.assertEqual(cfg["config_version"], config.CONFIG_VERSION)
        self.assertEqual(cfg["browser"], "edge")
        self.assertEqual(cfg["entry"], "junreki")
        self.assertFalse(self.path.exists())

    def test_legacy_junreki_is_migrated_saved_and_stable(self):
        legacy = _legacy_junreki()
        self._write(legacy)

        cfg = config.load()
        saved_after_load = json.loads(self.path.read_text(encoding="utf-8"))
        # 下面的 entry_* 访问器只补内存结构，不应要求它们也写盘。
        self.assertEqual(saved_after_load, cfg)

        self.assertEqual(cfg["config_version"], config.CONFIG_VERSION)
        self.assertEqual(cfg["entry"], "junreki")
        self.assertEqual(config.entry_stages(cfg, "junreki"), legacy["junreki_stages"])
        self.assertEqual(config.entry_selected(cfg, "junreki"), [{
            "title": legacy["stage_title"], "sub": legacy["stage_sub"],
        }])
        for key in ("stage_type", "stage_title", "stage_sub", "stage_idx",
                    "stage_keywords", "junreki_stages", "weekday_stages", "weekday_day"):
            self.assertNotIn(key, cfg)
        for key in ("lang_mode", "runs", "interval", "mode", "after",
                    "window_mode", "weekday_remind_day"):
            self.assertEqual(cfg[key], legacy[key], key)
        # 老配置没有 browser，升级后仍沿用原先 Chrome 的习惯，而不是新装默认的 Edge。
        self.assertEqual(cfg["browser"], "chrome")
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), saved_after_load)

        again = config.load()
        self.assertEqual(again, saved_after_load)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), saved_after_load)

    def test_legacy_weekday_is_migrated_and_saved(self):
        stages = [{"title": "月曜　修練", "sub": "初級"}]
        legacy = {
            "stage_type": "weekday",
            "stage_title": "月曜　修練",
            "stage_sub": "初級",
            "stage_idx": 0,
            "stage_keywords": ["修練"],
            "junreki_stages": [],
            "weekday_stages": stages,
            "weekday_day": "2026-11-16",
            "weekday_remind_day": "2026-11-16",
            "runs": 4,
        }
        self._write(legacy)

        cfg = config.load()
        saved_after_load = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved_after_load, cfg)

        self.assertEqual(cfg["entry"], "weekday")
        self.assertEqual(config.entry_stages(cfg, "weekday"), stages)
        self.assertEqual(config.entry_selected(cfg, "weekday"), [{
            "title": "月曜　修練", "sub": "初級",
        }])
        weekday = cfg["entries"]["weekday"]
        self.assertEqual(weekday["day"], "2026-11-16")
        self.assertEqual(cfg["runs"], 4)
        self.assertEqual(cfg["weekday_remind_day"], "2026-11-16")
        self.assertEqual(cfg["browser"], "chrome")
        self.assertEqual(cfg["config_version"], config.CONFIG_VERSION)
        for key in ("stage_type", "stage_title", "stage_sub", "stage_idx",
                    "stage_keywords", "junreki_stages", "weekday_stages", "weekday_day"):
            self.assertNotIn(key, cfg)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), saved_after_load)

    def test_versioned_config_without_browser_upgrades_and_preserves_values(self):
        self._write({
            "config_version": 2,
            "ui_theme": "light",
            "runs": 8,
            "entry": "summer",
            "entries": {"summer": {"chapters": [{"title": "夏"}]}},
        })

        cfg = config.load()

        self.assertEqual(cfg["config_version"], config.CONFIG_VERSION)
        self.assertEqual(cfg["browser"], "chrome")
        self.assertEqual(cfg["ui_theme"], "light")
        self.assertEqual(cfg["runs"], 8)
        self.assertEqual(cfg["entry"], "summer")
        self.assertEqual(cfg["entries"]["summer"]["chapters"], [{"title": "夏"}])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["browser"], "chrome")

    def test_legacy_weekday_migration_keeps_cached_junreki_stages(self):
        cached = [{"title": "永久保存的巡历关", "sub": "其の二"}]
        self._write({
            "stage_type": "weekday",
            "stage_title": "月曜　修練",
            "stage_sub": "初級",
            "weekday_stages": [{"title": "月曜　修練", "sub": "初級"}],
            "weekday_day": "2026-11-16",
            "junreki_stages": cached,
        })

        cfg = config.load()

        self.assertEqual(config.entry_stages(cfg, "junreki"), cached)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["entries"]
                         .get("junreki", {}).get("stage_lists", {}).get(config.ckey({})), cached)

    def test_legacy_junreki_migration_keeps_cached_weekday_stages(self):
        cached = [{"title": "当天已缓存的曜日关", "sub": "中級"}]
        self._write(_legacy_junreki(weekday_stages=cached, weekday_day="2026-11-16"))

        cfg = config.load()

        self.assertEqual(config.entry_stages(cfg, "weekday"), cached)
        self.assertEqual(config.get_entry(cfg, "weekday")["day"], "2026-11-16")

    def test_legacy_gpu_switch_maps_to_gpu_mode(self):
        for old_gpu, expected in ((False, "swiftshader"), (True, "force")):
            with self.subTest(gpu=old_gpu):
                self.path.unlink(missing_ok=True)
                self._write(_legacy_junreki(gpu=old_gpu))
                cfg = config.load()
                self.assertEqual(cfg["gpu_mode"], expected)
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                self.assertEqual(saved["gpu_mode"], expected)

    def test_explicit_gpu_mode_is_not_overridden_by_legacy_flag(self):
        cases = ((False, "auto"), (True, "swiftshader"), (False, "force"))
        for old_gpu, mode in cases:
            with self.subTest(gpu=old_gpu, mode=mode):
                self._write({
                    "config_version": config.CONFIG_VERSION,
                    "gpu": old_gpu,
                    "gpu_mode": mode,
                    "runs": 6,
                })
                cfg = config.load()
                self.assertEqual(cfg["gpu_mode"], mode)
                self.assertEqual(cfg["runs"], 6)


def _fake_protect(data):
    return b"FakeCipher:" + bytes(b ^ 0xA5 for b in data)


def _fake_unprotect(blob):
    prefix = b"FakeCipher:"
    if not blob.startswith(prefix):
        raise OSError("cannot decrypt fake blob")
    return bytes(b ^ 0xA5 for b in blob[len(prefix):])


class AccountOfflineTests(unittest.TestCase):
    def test_account_is_encrypted_and_email_only_edit_keeps_password(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "account.json"
            with patch.object(account, "FILE", path), \
                    patch.object(account, "_protect", side_effect=_fake_protect), \
                    patch.object(account, "_unprotect", side_effect=_fake_unprotect):
                self.assertEqual(account.load(), ("", ""))
                self.assertFalse(account.has_account())

                account.save("old@example.invalid", "dummy-pass-1")
                raw = path.read_text(encoding="utf-8")
                self.assertEqual(json.loads(raw)["v"], 1)
                self.assertNotIn("old@example.invalid", raw)
                self.assertNotIn("dummy-pass-1", raw)
                self.assertEqual(account.load(), ("old@example.invalid", "dummy-pass-1"))
                self.assertTrue(account.has_account())

                account.save("new@example.invalid", "")
                self.assertEqual(account.load(), ("new@example.invalid", "dummy-pass-1"))

                account.save("", "dummy-pass-2")
                self.assertEqual(account.load(), ("new@example.invalid", "dummy-pass-2"))

                account.clear()
                self.assertFalse(path.exists())
                self.assertEqual(account.load(), ("", ""))
                self.assertFalse(account.has_account())

                account.save("", "")
                self.assertFalse(path.exists())

    def test_bad_or_undecryptable_account_file_reads_as_signed_out(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "account.json"
            with patch.object(account, "FILE", path), \
                    patch.object(account, "_unprotect", side_effect=OSError("cannot decrypt")):
                path.write_text("{broken", encoding="utf-8")
                self.assertEqual(account.load(), ("", ""))
                path.write_text('{"v": 1, "blob": "not-base64!!!"}', encoding="utf-8")
                self.assertEqual(account.load(), ("", ""))
                path.write_text('{"v": 1, "blob": "Z2FyYmFnZQ=="}', encoding="utf-8")
                self.assertEqual(account.load(), ("", ""))
                path.write_text("[]", encoding="utf-8")
                self.assertEqual(account.load(), ("", ""))


class UpdateNotesTests(unittest.TestCase):
    HISTORY = (
        "# 更新日志\n\n"
        "## v1.14.0 — 2026-12-24\n\n新版正文。\n\n---\n\n\n"
        "## 1.13.3 — 2026-12-21\n\n### 修复\n- 修复甲。\n\n---\n\n"
        "## 1.13.2 — 2026-12-21\n\n旧正文二。\n\n---\n"
    )

    def test_announcement_prefers_release_notes_then_lists_older_versions(self):
        text = updater.format_notes("  API 公告正文\n", self.HISTORY, "1.14.0")
        self.assertEqual(text, (
            "API 公告正文\n\n"
            "1.13.3 — 2026-12-21\n### 修复\n- 修复甲。\n\n"
            "1.13.2 — 2026-12-21\n旧正文二。"
        ))

    def test_announcement_falls_back_to_local_changelog_body(self):
        text = updater.format_notes("  \n", self.HISTORY, "1.14.0")
        self.assertEqual(text, (
            "新版正文。\n\n"
            "1.13.3 — 2026-12-21\n### 修复\n- 修复甲。\n\n"
            "1.13.2 — 2026-12-21\n旧正文二。"
        ))

    def test_updated_notice_shows_only_current_version(self):
        self.assertEqual(updater.format_notes("", self.HISTORY, "1.14.0", updated=True),
                         "新版正文。")
        self.assertEqual(updater.format_notes("已更新说明\n", self.HISTORY, "1.14.0", updated=True),
                         "已更新说明")

    def test_missing_notes_everywhere_has_placeholder(self):
        self.assertEqual(updater.format_notes("", "# 更新日志\n", "9.9.9", updated=True),
                         "暂无更新说明")
        self.assertEqual(updater.format_notes("", "# 更新日志\n", "9.9.9"),
                         "暂无更新说明")


class _FakeResponse:
    def __init__(self, chunks, total=None, status=200):
        self.status_code = status
        self.headers = {"content-length": str(sum(len(c) for c in chunks) if total is None else total)}
        self._chunks = chunks

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, size):
        for chunk in self._chunks:
            yield chunk


class BadPackageTests(unittest.TestCase):
    VERSION = "2.0.0"

    def _entries(self):
        return {
            updater.EXE: b"MZ fake exe for test only",
            "_internal/python313.dll": b"fake runtime for test only",
            "docs/release-version.txt": self.VERSION.encode("ascii"),
            "docs/使用说明.txt": "假说明".encode("utf-8"),
            "docs/功能说明.md": "# 假功能说明\n".encode("utf-8"),
            "docs/CHANGELOG.md": "## 1.0.0\n假日志\n".encode("utf-8"),
        }

    def _write_zip(self, directory, entries):
        package = Path(directory) / "update.zip"
        with zipfile.ZipFile(package, "w", zipfile.ZIP_STORED) as z:
            for name, data in entries.items():
                z.writestr(name, data)
        return package

    def test_valid_fixture_is_accepted(self):
        with tempfile.TemporaryDirectory() as d:
            package = self._write_zip(d, self._entries())
            target = Path(d) / "new"
            self.assertIsNone(updater.unpack(package, target, self.VERSION))
            self.assertEqual((target / updater.EXE).read_bytes(),
                             b"MZ fake exe for test only")
            self.assertEqual((target / "_internal/python313.dll").read_bytes(),
                             b"fake runtime for test only")
            self.assertEqual((target / "docs/release-version.txt").read_text(encoding="ascii"),
                             self.VERSION)

    def test_version_mismatch_is_rejected_before_extracting(self):
        with tempfile.TemporaryDirectory() as d:
            entries = self._entries()
            entries["docs/release-version.txt"] = b"2.0.1"
            package = self._write_zip(d, entries)
            target = Path(d) / "new"
            with self.assertRaisesRegex(ValueError, "版本不匹配"):
                updater.unpack(package, target, self.VERSION)
            self.assertFalse(target.exists())

    def test_unexpected_program_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            entries = self._entries()
            entries["data/config.json"] = b"{}"
            package = self._write_zip(d, entries)
            target = Path(d) / "new"
            with self.assertRaisesRegex(ValueError, "非程序文件"):
                updater.unpack(package, target, self.VERSION)
            self.assertFalse((target / "data/config.json").exists())

    def test_path_traversal_is_rejected_without_writing_outside_target(self):
        with tempfile.TemporaryDirectory() as d:
            entries = self._entries()
            entries["_internal/../../escaped.txt"] = b"must not be written"
            package = self._write_zip(d, entries)
            target = Path(d) / "new"
            with self.assertRaisesRegex(ValueError, "无效路径"):
                updater.unpack(package, target, self.VERSION)
            self.assertFalse((Path(d) / "escaped.txt").exists())
            self.assertFalse((Path(d).parent / "escaped.txt").exists())

    def test_empty_required_program_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            entries = self._entries()
            entries[updater.EXE] = b""
            package = self._write_zip(d, entries)
            with self.assertRaisesRegex(ValueError, "程序文件为空"):
                updater.unpack(package, Path(d) / "new", self.VERSION)

    def test_package_without_python_runtime_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            entries = self._entries()
            del entries["_internal/python313.dll"]
            entries["_internal/readme.txt"] = b"not a runtime"
            package = self._write_zip(d, entries)
            with self.assertRaisesRegex(ValueError, "缺少运行库"):
                updater.unpack(package, Path(d) / "new", self.VERSION)

    def test_installer_rejects_bad_package_and_leaves_no_staging_dir(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            entries = self._entries()
            entries["docs/release-version.txt"] = b"0.0.0-bad"
            package = self._write_zip(d, entries)
            with patch.object(updater, "is_frozen", return_value=True), \
                    patch.object(updater.sys, "executable", str(base / updater.EXE)), \
                    patch.object(updater.subprocess, "Popen") as popen:
                ok, message = updater.install_update(package, {"version": self.VERSION,
                                                               "notes": "fake"})
            self.assertFalse(ok)
            self.assertIn("版本不匹配", message)
            popen.assert_not_called()
            self.assertEqual(list(base.iterdir()), [package])


class DownloadCancelTests(unittest.TestCase):
    URL = "https://example.invalid/update.zip"
    WRONG_DIGEST = "sha256:" + "0" * 64

    def test_cancel_before_start_does_not_touch_network_or_existing_file(self):
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "update.zip"
            dst.write_bytes(b"already trusted package")
            cancel = Event()
            cancel.set()
            with patch("requests.get") as get:
                ok, message = updater.download(self.URL, dst, cancel=cancel,
                                               info={"digest": self.WRONG_DIGEST})
            self.assertFalse(ok)
            self.assertEqual(message, "已取消")
            get.assert_not_called()
            self.assertEqual(dst.read_bytes(), b"already trusted package")
            self.assertEqual(list(Path(d).iterdir()), [dst])

    def test_cancel_midstream_keeps_old_file_and_removes_partial_download(self):
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "update.zip"
            dst.write_bytes(b"already trusted package")
            cancel = Event()
            progress = []
            response = _FakeResponse([b"a" * 1024, b"b" * 1024])

            def on_progress(got, total):
                progress.append((got, total))
                cancel.set()

            with patch("requests.get", return_value=response) as get:
                ok, message = updater.download(self.URL, dst, progress=on_progress,
                                               cancel=cancel, info={"digest": self.WRONG_DIGEST})
            self.assertFalse(ok)
            self.assertEqual(message, "已取消")
            self.assertEqual(progress, [(1024, 2048)])
            # 即使带了校验值、有备用镜像，取消后也不能再试下一个源。
            self.assertEqual(get.call_count, 1)
            self.assertEqual(dst.read_bytes(), b"already trusted package")
            self.assertEqual(list(Path(d).iterdir()), [dst])

    def test_cancel_reported_while_connecting_prevents_request(self):
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "update.zip"
            dst.write_bytes(b"already trusted package")
            cancel = Event()
            statuses = []

            def on_status(message):
                statuses.append(message)
                cancel.set()

            response = _FakeResponse([b"a" * 2048])
            with patch("requests.get", return_value=response) as get:
                ok, message = updater.download(self.URL, dst, status=on_status, cancel=cancel)
            self.assertFalse(ok)
            self.assertEqual(message, "已取消")
            # 取消可以发生在提示前或提示后，只要求绝不再发出请求。
            self.assertLessEqual(len(statuses), 1)
            self.assertEqual(get.call_count, 0)
            self.assertEqual(dst.read_bytes(), b"already trusted package")
            self.assertEqual(list(Path(d).iterdir()), [dst])

    def test_cancel_while_switching_to_mirror_prevents_mirror_request(self):
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "update.zip"
            dst.write_bytes(b"already trusted package")
            cancel = Event()
            statuses = []

            def on_status(message):
                statuses.append(message)
                if "备用下载源" in message:
                    cancel.set()

            bad_checksum = _FakeResponse([b"a" * 2048], total=2048)
            mirror = _FakeResponse([b"b" * 2048], total=2048)
            with patch("requests.get", side_effect=[bad_checksum, mirror]) as get:
                ok, message = updater.download(self.URL, dst, status=on_status, cancel=cancel,
                                               info={"digest": self.WRONG_DIGEST})
            self.assertFalse(ok)
            self.assertEqual(message, "已取消")
            # 不限定提示次数：无论在哪一步发现取消，都只能试过直连那一次。
            self.assertLessEqual(len(statuses), 2)
            self.assertEqual(get.call_count, 1)
            self.assertEqual(dst.read_bytes(), b"already trusted package")
            self.assertEqual(list(Path(d).iterdir()), [dst])


if __name__ == "__main__":
    unittest.main()
