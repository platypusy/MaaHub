# -*- coding: utf-8 -*-
"""integrations.py 单元测试：JSONC、PI V2 元数据、版本比较、配置读取、报错截图与运行动态解析。"""
import json
import os
import tempfile
import time
import unittest

import integrations


def _write(base, rel, content):
    path = os.path.join(base, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    kwargs = {} if isinstance(content, bytes) else {"encoding": "utf-8"}
    with open(path, mode, **kwargs) as f:
        f.write(content)
    return path


class TestJsoncAndVersions(unittest.TestCase):
    def test_strip_jsonc_preserves_strings_and_removes_comments(self):
        raw = """{
            // 行注释
            "url": "https://github.com/MaaXYZ/MaaFramework", // 行尾注释
            /* 块注释 */
            "note": "keep /* not comment */ and // here",
            "escaped": "quote \\" // still string",
            "items": [1, 2, 3,],
        }"""
        parsed = json.loads(integrations._strip_jsonc(raw))
        self.assertEqual(parsed["url"], "https://github.com/MaaXYZ/MaaFramework")
        self.assertEqual(parsed["note"], "keep /* not comment */ and // here")
        self.assertEqual(parsed["escaped"], 'quote " // still string')
        self.assertEqual(parsed["items"], [1, 2, 3])

    def test_read_jsonc_and_cache(self):
        with tempfile.TemporaryDirectory() as td:
            p = _write(td, "a.json", '{ "a": 1, /* c */ }')
            self.assertEqual(integrations.read_jsonc(p), {"a": 1})
            # 无效 JSON 返回 None
            bad = _write(td, "bad.json", "{ invalid")
            self.assertIsNone(integrations.read_jsonc(bad))

    def test_is_newer_version(self):
        self.assertTrue(integrations.is_newer_version("v1.3.0", "v1.2.0"))
        self.assertTrue(integrations.is_newer_version("1.2.1", "v1.2.0"))
        self.assertFalse(integrations.is_newer_version("v1.2.0", "v1.2.0"))
        self.assertFalse(integrations.is_newer_version("v6.14.1.0", "v6.14.1"))
        self.assertFalse(integrations.is_newer_version("v6.14.1", "v6.14.1.0"))
        # 正式版高于同版本号预发布版
        self.assertTrue(integrations.is_newer_version("v1.2.0", "v1.2.0-beta.1"))
        self.assertFalse(integrations.is_newer_version("v1.2.0-beta.1", "v1.2.0"))
        self.assertTrue(integrations.is_newer_version("v1.2.0-beta.2", "v1.2.0-beta.1"))
        # 本地版本为空时视为可更新；远端版本为空时不可更新
        self.assertTrue(integrations.is_newer_version("v1.0.0", ""))
        self.assertFalse(integrations.is_newer_version("", "v1.0.0"))


class TestProjectInterfaceV2(unittest.TestCase):
    def test_pi_interface_recursive_import_and_meta(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "lang/zh_cn.json", json.dumps({
                "app.title": "测试小助手",
                "app.desc": "**自动清体力**，详见 [文档](https://example.com)\n第二行忽略",
                "task.daily": "每日任务",
                "task.extra": "附加任务",
            }, ensure_ascii=False))
            _write(td, "sub/tasks.json", json.dumps({
                "import": ["../interface.json"],  # 循环引用应被安全跳过
                "task": [{"name": "ExtraTask", "entry": "ExtraEntry", "label": "$task.extra"}],
            }))
            _write(td, "interface.json", json.dumps({
                "name": "DemoApp",
                "label": "$app.title",
                "description": "$app.desc",
                "version": "v2.5.0",
                "github": "https://github.com/ExampleOrg/DemoApp.git",
                "mirrorchyan_rid": "DemoRID",
                "languages": {"zh_cn": "lang/zh_cn.json"},
                "import": ["sub/tasks.json"],
                "task": [{"name": "Daily", "entry": "DailyEntry", "label": "$task.daily"}],
            }))

            meta = integrations.pi_meta(td)
            self.assertEqual(meta["name"], "DemoApp")
            self.assertEqual(meta["label"], "测试小助手")
            self.assertEqual(meta["description"], "自动清体力，详见 文档")
            self.assertEqual(meta["github"], "https://github.com/ExampleOrg/DemoApp")
            self.assertEqual(meta["github_repo"], "ExampleOrg/DemoApp")
            self.assertEqual(meta["mirrorchyan_rid"], "DemoRID")

            by_name, by_entry = integrations.pi_task_labels(td)
            self.assertEqual(by_name["Daily"], "每日任务")
            self.assertEqual(by_name["ExtraTask"], "附加任务")
            self.assertEqual(by_entry["DailyEntry"], "每日任务")
            self.assertEqual(by_entry["ExtraEntry"], "附加任务")


class TestConfigsAndScreenshots(unittest.TestCase):
    def test_maa_configs(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "config/gui.new.json", json.dumps({
                "Current": "Default",
                "Configurations": {
                    "Default": {
                        "TaskQueue": [
                            {"Name": "开始唤醒", "TaskType": "StartUp", "IsEnable": True},
                            {"TaskType": "Fight", "IsEnable": False, "StagePlan": ["Annihilation"]},
                        ]
                    }
                },
            }))
            res = integrations.configs({"folder": td, "kind": "maa_wpf"})
            self.assertEqual(len(res), 1)
            self.assertTrue(res[0]["current"])
            tasks = res[0]["groups"][0]["tasks"]
            self.assertEqual(tasks[0]["name"], "开始唤醒")
            self.assertTrue(tasks[0]["enabled"])
            self.assertEqual(tasks[1]["name"], "理智作战")
            self.assertEqual(tasks[1]["detail"], "关卡 剿灭")

    def test_mfa_instances_and_legacy_configs(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "appsettings.json", json.dumps({
                "Instances.Order": "inst2,inst1",
                "Instances.LastActive": "inst1",
            }))
            _write(td, "config/instances/inst1.json", json.dumps({
                "InstanceName": "官服",
                "CurrentControllerName": "MuMu",
                "TaskItems": [{"name": "签到", "entry": "Sign", "default_check": True}],
            }))
            _write(td, "config/instances/inst2.json", json.dumps({
                "InstanceName": "B服",
                "TaskItems": [{"name": "刷本", "entry": "Farm", "default_check": False, "repeatable": True, "repeat_count": 3}],
            }))
            self.assertTrue(integrations.has_mfa_instances(td))
            res = integrations.configs({"folder": td, "kind": "mfa"})
            self.assertEqual([c["value"] for c in res], ["inst2", "inst1"])
            self.assertEqual(res[0]["label"], "B服")
            self.assertEqual(res[0]["groups"][0]["tasks"][0]["detail"], "×3")
            self.assertTrue(res[1]["current"])

        # 旧版单配置回退
        with tempfile.TemporaryDirectory() as td:
            _write(td, "config/config.json", json.dumps({
                "TaskItems": [{"name": "旧任务", "entry": "Old", "default_check": True}]
            }))
            self.assertFalse(integrations.has_mfa_instances(td))
            res = integrations.configs({"folder": td, "kind": "mfa"})
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["value"], "Default")

    def test_mxu_configs(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "interface.json", json.dumps({
                "task": [{"name": "AutoBattle", "label": "自动战斗"}]
            }))
            _write(td, "config/mxu-main.json", json.dumps({
                "lastActiveInstanceId": "id1",
                "instances": [{
                    "id": "id1", "name": "主号", "controllerName": "Win32", "resourceName": "官服",
                    "preActions": [{"customName": "启动游戏", "enabled": True}],
                    "tasks": [{"taskName": "AutoBattle", "enabled": True}],
                }],
            }))
            res = integrations.configs({"folder": td, "kind": "mxu"})
            self.assertEqual(len(res), 1)
            self.assertTrue(res[0]["current"])
            tasks = res[0]["groups"][0]["tasks"]
            self.assertEqual([t["name"] for t in tasks], ["启动游戏", "自动战斗"])

    def test_error_screenshots_order_and_limit(self):
        with tempfile.TemporaryDirectory() as td:
            p1 = _write(td, "debug/on_error/a.png", b"png1")
            p2 = _write(td, "debug/error/b.jpg", b"jpg2")
            p3 = _write(td, "debug/dumps/c.webp", b"webp3")
            os.utime(p1, (1000, 1000))
            os.utime(p2, (3000, 3000))
            os.utime(p3, (2000, 2000))
            shots = integrations.error_screenshots({"folder": td}, limit=2)
            self.assertEqual([s["name"] for s in shots], ["b.jpg", "c.webp"])


class TestActivityParsing(unittest.TestCase):
    def test_maafw_activity_boot_boundary_and_current(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "interface.json", json.dumps({
                "task": [
                    {"name": "Daily", "entry": "DailyEntry", "label": "日常"},
                    {"name": "Fight", "entry": "FightEntry", "label": "战斗"},
                ]
            }))
            log_text = "\n".join([
                '[2026-12-01 08:00:00.000][INF][Px1] Version v4.0.0',
                '[2026-12-01 08:00:01.000][INF][Px1] task start: [cb_detail={"entry":"OldEntry"}]',
                '[2026-12-02 09:00:00.000][INF][Px2] Version v4.1.0',
                '[2026-12-02 09:00:05.000][INF][Px2] task start: [cb_detail={"entry":"DailyEntry"}]',
                '[2026-12-02 09:01:00.000][INF][Px2] task end: [cb_detail={"entry":"DailyEntry"}] [ret=true]',
                '[2026-12-02 09:01:10.000][INF][Px2] task start: [cb_detail={"entry":"FightEntry"}]',
            ])
            _write(td, "debug/maafw.log", log_text)
            app = {"id": "test-fw", "folder": td, "kind": "mfa"}
            act = integrations._activity(app, since=0)
            # 应只保留最近一次 Version 启动头之后的事件
            self.assertEqual(act["events"][0]["kind"], "boot")
            self.assertIn("v4.1.0", act["events"][0]["text"])
            self.assertEqual(act["current"], "战斗")
            self.assertEqual(act["events"][1]["text"], "开始 日常")
            self.assertEqual(act["events"][2]["kind"], "done")

    def test_maa_wpf_activity(self):
        with tempfile.TemporaryDirectory() as td:
            log_text = "\n".join([
                '[2026-12-02 10:00:00.000][INF] MaaCore Process Start',
                '[2026-12-02 10:00:02.000][INF] append_callback | TaskChainStart {"taskchain":"Recruit"}',
                '[2026-12-02 10:00:30.000][INF] append_callback | TaskChainError {"taskchain":"Recruit"}',
                '[2026-12-02 10:00:31.000][INF] append_callback | AllTasksCompleted {}',
            ])
            _write(td, "debug/asst.log", log_text)
            app = {"id": "test-maa", "folder": td, "kind": "maa_wpf"}
            act = integrations._activity(app, since=0)
            self.assertEqual([e["kind"] for e in act["events"]], ["boot", "start", "fail", "all"])
            self.assertEqual(act["events"][1]["text"], "开始 自动公招")
            self.assertIsNone(act["current"])


if __name__ == "__main__":
    unittest.main()
