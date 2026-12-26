# -*- coding: utf-8 -*-
"""core.py 单元测试：应用识别、参数拼装、日志分析、进程防抖与顺序执行状态机。"""
import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

import core


def _touch(base, rel, content=""):
    path = os.path.join(base, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    kwargs = {} if isinstance(content, bytes) else {"encoding": "utf-8"}
    with open(path, mode, **kwargs) as f:
        f.write(content)
    return path


class TestDetectionAndArgs(unittest.TestCase):
    def test_detect_app_kinds(self):
        with tempfile.TemporaryDirectory() as td:
            _touch(td, "MAA.exe", b"mz")
            _touch(td, "MaaCore.dll", b"mz")
            self.assertEqual(core.detect_app(td), ("maa_wpf", "MAA.exe"))
            self.assertTrue(core.is_maa_family(td))

        with tempfile.TemporaryDirectory() as td:
            _touch(td, "MFAAvalonia.dll", b"mz")
            _touch(td, "m9a.exe", b"mz")
            _touch(td, "Updater.exe", b"mz")
            self.assertEqual(core.detect_app(td), ("mfa", "m9a.exe"))

        with tempfile.TemporaryDirectory() as td:
            _touch(td, "interface.json", json.dumps({"name": "MaaEnd"}))
            _touch(td, "MaaEnd.exe", b"x" * 200)
            _touch(td, "helper.exe", b"x" * 10)
            self.assertEqual(core.detect_app(td), ("mxu", "MaaEnd.exe"))

        with tempfile.TemporaryDirectory() as td:
            _touch(td, "mytool.exe", b"mz")
            self.assertEqual(core.detect_app(td), ("custom", "mytool.exe"))
            self.assertFalse(core.is_maa_family(td))

    def test_build_args_all_kinds(self):
        # MAA 官方
        self.assertEqual(
            core.build_args({"kind": "maa_wpf", "profile": "Default", "autorun": False, "extra_args": '--foo "bar baz"'}),
            ["--config", "Default", "--skip-startup-auto-run", "--foo", "bar baz"],
        )
        # MFAAvalonia 新版多实例 vs 旧版单配置
        with tempfile.TemporaryDirectory() as td:
            _touch(td, "config/instances/i1.json", "{}")
            self.assertEqual(
                core.build_args({"kind": "mfa", "folder": td, "profile": "i1", "autorun": True, "quit_after": True}),
                ["--autostart", "-i", "i1", "-q"],
            )
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(
                core.build_args({"kind": "mfa", "folder": td, "profile": "Default", "autorun": True, "quit_after": False}),
                ["--autostart", "-c", "Default"],
            )
        # MXU
        self.assertEqual(
            core.build_args({"kind": "mxu", "profile": "主号", "autorun": True, "quit_after": True}),
            ["--autostart", "-i", "主号", "-q"],
        )
        self.assertEqual(
            core.build_args({"kind": "mxu", "profile": "主号", "autorun": False, "quit_after": True}),
            [],
        )

    def test_line_level_and_tail_lines(self):
        self.assertEqual(core.line_level("[2026-12-01][ERR] boom"), "error")
        self.assertEqual(core.line_level("[WRN] careful"), "warn")
        self.assertEqual(core.line_level("[DBG] trace"), "debug")
        self.assertEqual(core.line_level("[INF] ok"), "info")

        with tempfile.TemporaryDirectory() as td:
            p = _touch(td, "test.log", "\n".join(f"[INF] line {i}" for i in range(20)))
            res = core.tail_lines(p, max_bytes=100_000, max_lines=5)
            self.assertTrue(res["truncated"])
            self.assertEqual(len(res["lines"]), 5)
            self.assertEqual(res["lines"][-1][1], "[INF] line 19")


class TestHubMonitorAndSequence(unittest.TestCase):
    def _make_hub(self, td):
        cfg = os.path.join(td, "maahub_apps.json")
        with mock.patch.object(core, "CONFIG_PATH", cfg), \
             mock.patch.object(core, "running_processes", return_value={}), \
             mock.patch.object(core.threading.Thread, "start"):
            hub = core.Hub()
        return hub, cfg

    def test_exit_grace_and_updater_grace(self):
        with tempfile.TemporaryDirectory() as td:
            exe = _touch(td, "app1/app1.exe", b"mz")
            updater = _touch(td, "app1/Updater.exe", b"mz")
            hub, cfg = self._make_hub(td)
            a = core.new_app("App1", os.path.join(td, "app1"), "custom", "app1.exe")
            hub.apps.append(a)

            t0 = 1000.0
            with mock.patch.object(core, "CONFIG_PATH", cfg), \
                 mock.patch.object(core, "process_start_time", return_value=t0), \
                 mock.patch.object(core, "can_terminate", return_value=True), \
                 mock.patch.object(core.time, "time", return_value=t0), \
                 mock.patch.object(core, "running_processes", return_value={core.norm(exe): [123]}):
                hub.refresh()
                self.assertEqual(hub.running[a["id"]], [123])

            # 进程消失但更新器存活，在 UPDATE_GRACE_SEC 内保持运行并标记 updating=True
            with mock.patch.object(core, "CONFIG_PATH", cfg), \
                 mock.patch.object(core.time, "time", return_value=t0 + 10), \
                 mock.patch.object(core, "running_processes", return_value={core.norm(updater): [456]}):
                hub.refresh()
                self.assertEqual(hub.running[a["id"]], [123])
                self.assertTrue(hub.updating.get(a["id"]))

            # 更新器消失且超过 EXIT_GRACE_SEC 后确认退出并记录历史
            with mock.patch.object(core, "CONFIG_PATH", cfg), \
                 mock.patch.object(core.time, "time", return_value=t0 + 20), \
                 mock.patch.object(core, "running_processes", return_value={}):
                hub.refresh()
                self.assertEqual(hub.running[a["id"]], [])
                self.assertEqual(len(a["history"]), 1)

    def test_sequence_transitions(self):
        with tempfile.TemporaryDirectory() as td:
            hub, cfg = self._make_hub(td)
            a1 = core.new_app("A1", os.path.join(td, "a1"), "custom", "a1.exe")
            a2 = core.new_app("A2", os.path.join(td, "a2"), "custom", "a2.exe")
            hub.apps.extend([a1, a2])

            launched = []
            with mock.patch.object(hub, "launch", side_effect=lambda aid: launched.append(aid)):
                hub.start_sequence()
                self.assertEqual(launched, [a1["id"]])
                self.assertEqual(hub.seq["steps"][0]["state"], "launching")

                # 检测到 A1 正在运行
                hub.running[a1["id"]] = [101]
                hub._seq_step()
                self.assertEqual(hub.seq["steps"][0]["state"], "running")

                # A1 退出 -> 完成 A1 并启动 A2
                hub.running[a1["id"]] = []
                hub._seq_step()
                self.assertEqual(hub.seq["steps"][0]["state"], "done")
                self.assertEqual(hub.seq["steps"][1]["state"], "launching")
                self.assertEqual(launched, [a1["id"], a2["id"]])

                # A2 运行并退出 -> 队列全部完成
                hub.running[a2["id"]] = [202]
                hub._seq_step()
                hub.running[a2["id"]] = []
                hub._seq_step()
                self.assertFalse(hub.seq["active"])
                self.assertEqual(hub.seq["steps"][1]["state"], "done")


class TestSchedules(unittest.TestCase):
    def _make_hub(self, td):
        cfg = os.path.join(td, "maahub_apps.json")
        with mock.patch.object(core, "CONFIG_PATH", cfg), \
             mock.patch.object(core, "running_processes", return_value={}), \
             mock.patch.object(core.threading.Thread, "start"):
            hub = core.Hub()
        return hub, cfg

    def test_normalize_time_and_next_run(self):
        self.assertEqual(core.normalize_schedule_time("4:05"), "04:05")
        with self.assertRaises(ValueError):
            core.normalize_schedule_time("25:00")
        with self.assertRaises(ValueError):
            core.normalize_schedule_time("bad")

        # 2026-12-26 是周六 (weekday=5)
        now_ts = datetime(2026, 12, 26, 10, 0, 0).timestamp()
        # 每天 12:00 -> 今天 12:00
        s1 = core.new_schedule("午间", "12:00", [0, 1, 2, 3, 4, 5, 6])
        self.assertEqual(
            datetime.fromtimestamp(core.next_schedule_run(s1, now_ts)),
            datetime(2026, 12, 26, 12, 0, 0),
        )
        # 仅工作日 04:05 -> 下周一 2026-12-28 04:05
        s2 = core.new_schedule("工作日", "04:05", [0, 1, 2, 3, 4])
        self.assertEqual(
            datetime.fromtimestamp(core.next_schedule_run(s2, now_ts)),
            datetime(2026, 12, 28, 4, 5, 0),
        )
        # 未启用 -> None
        s2["enabled"] = False
        self.assertIsNone(core.next_schedule_run(s2, now_ts))

    def test_schedule_trigger_dedup_and_oneshot(self):
        with tempfile.TemporaryDirectory() as td:
            hub, cfg = self._make_hub(td)
            a1 = core.new_app("A1", os.path.join(td, "a1"), "custom", "a1.exe")
            a2 = core.new_app("A2", os.path.join(td, "a2"), "custom", "a2.exe")
            hub.apps.extend([a1, a2])

            with mock.patch.object(core, "CONFIG_PATH", cfg):
                s = hub.save_schedule({
                    "name": "单次定时",
                    "time": "08:30",
                    "days": [],
                    "mode": "custom",
                    "app_ids": [a2["id"]],
                })

            launched = []
            fire_ts = datetime(2026, 12, 26, 8, 30, 15).timestamp()
            with mock.patch.object(core, "CONFIG_PATH", cfg), \
                 mock.patch.object(hub, "launch", side_effect=lambda aid: launched.append(aid)):
                # 未到时间不触发
                hub._sched_step(now=datetime(2026, 12, 26, 8, 29, 59).timestamp())
                self.assertEqual(launched, [])

                # 命中触发窗口
                hub._sched_step(now=fire_ts)
                self.assertEqual(launched, [a2["id"]])
                self.assertEqual(hub.seq["source"], "单次定时")
                # 单次计划触发后自动关闭
                sched = hub.get_schedule(s["id"])
                self.assertFalse(sched["enabled"])
                self.assertEqual(sched["last_status"], "ok")
                self.assertEqual(sched["last_date"], "2026-12-26")

                # 即使重新启用，同一天同一时间不会重复触发
                sched["enabled"] = True
                hub.seq["active"] = False
                hub._sched_step(now=fire_ts + 10)
                self.assertEqual(launched, [a2["id"]])

    def test_schedule_skips_when_sequence_active(self):
        with tempfile.TemporaryDirectory() as td:
            hub, cfg = self._make_hub(td)
            a1 = core.new_app("A1", os.path.join(td, "a1"), "custom", "a1.exe")
            hub.apps.append(a1)
            with mock.patch.object(core, "CONFIG_PATH", cfg):
                s = hub.save_schedule({"name": "每日", "time": "09:00", "days": [0, 1, 2, 3, 4, 5, 6]})
                hub.seq = {"active": True, "started": 1.0, "finished": None, "steps": []}
                hub._sched_step(now=datetime(2026, 12, 26, 9, 0, 5).timestamp())
                sched = hub.get_schedule(s["id"])
                self.assertEqual(sched["last_status"], "skipped")
                self.assertTrue(sched["enabled"])


if __name__ == "__main__":
    unittest.main()
