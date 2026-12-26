# -*- coding: utf-8 -*-
"""MaaHub 入口：用 pywebview 承载 web/ 下的界面，并把 core.Hub 暴露给前端。"""
import base64
import concurrent.futures
import ctypes
import io
import os
import subprocess
import sys
import threading
import time

import webview

import core
import integrations
import tray

APP_VERSION = "1.3.0"

if getattr(sys, "frozen", False):
    WEB_DIR = os.path.join(sys._MEIPASS, "web")
    ICON_PATH = os.path.join(sys._MEIPASS, "maahub.ico")
    if not os.path.isfile(ICON_PATH):
        ICON_PATH = os.path.join(core.BASE_DIR, "maahub.ico")
else:
    _HERE = os.path.dirname(os.path.abspath(__file__))
    WEB_DIR = os.path.join(_HERE, "web")
    ICON_PATH = os.path.join(_HERE, "maahub.ico")

EDITABLE = {"name", "subtitle", "profile", "autorun", "quit_after", "extra_args", "admin",
            "in_sequence", "color", "folder", "exe", "kind"}
SKIP_SCAN_DIRS = {
    "debug", "logs", "log", "resource", "resources", "config", "assets",
    "cache", "temp", "tmp", ".git", "node_modules", "__pycache__", ".venv", "venv",
}


class Api:
    def __init__(self, hub):
        self._hub = hub
        self._window = None
        self._tray = None
        self._exiting = False
        self._minimized_hint_shown = False

    # ---------- 视图数据
    def _view(self, a):
        icon, accent = core.app_icon(a)
        k = core.KINDS.get(a["kind"], core.KINDS["custom"])
        hist = a.get("history") or []
        last = hist[-1] if hist else None
        return {
            **{key: a.get(key) for key in EDITABLE | {"id"}},
            "icon": icon,
            "accent": a.get("color") or accent or "#6c7bff",
            "auto_accent": accent or "#6c7bff",
            "kind_label": k["label"],
            "kind_info": k,
            "configs": integrations.configs(a),
            "versions": integrations.versions(a),
            "repo": integrations.repo_info(a),
            "update": integrations.cached_update(a["id"]),
            "exe_path": self._hub.exe_path(a),
            "exists": os.path.isfile(self._hub.exe_path(a)),
            "command": subprocess.list2cmdline([a["exe"]] + core.build_args(a)),
            "last_run": last,
            "history": hist[-16:],
            "run_count": len(hist),
        }

    def _sched_view(self, s):
        ids = self._hub._schedule_targets(s)
        id_map = {a["id"]: a["name"] for a in self._hub.apps}
        return {
            **s,
            "next_run": core.next_schedule_run(s),
            "target_names": [id_map[i] for i in ids if i in id_map],
        }

    def bootstrap(self):
        h = self._hub
        with h.lock:
            settings = {"close_to_tray": True, "desktop_notify": True, **h.settings}
            return {
                "apps": [self._view(a) for a in h.apps],
                "schedules": [self._sched_view(s) for s in h.schedules],
                "kinds": core.KINDS,
                "settings": settings,
                "config_path": core.CONFIG_PATH,
                "version": APP_VERSION,
                "is_admin": core.is_admin(),
            }

    def state(self, since=0):
        h = self._hub
        with h.lock:
            snap = []
            for aid, p in h.running.items():
                if p:
                    try:
                        app_copy = dict(h.get(aid))
                    except KeyError:
                        continue
                    snap.append((aid, list(p), h.run_started.get(aid),
                                 h.locked.get(aid, False), h.updating.get(aid, False), app_copy))
            seq = h.seq
            schedules = [self._sched_view(s) for s in h.schedules]
            events = [e for e in h.events if e["t"] > since]
        # 在锁外解析日志中的当前任务，避免文件 IO 阻塞 Hub.lock
        running = {}
        for aid, pids, started, locked, updating, app_copy in snap:
            cur = None
            try:
                cur = integrations.activity(app_copy, started or 0)["current"]
            except Exception:
                pass
            running[aid] = {
                "pids": pids, "since": started,
                "locked": locked, "updating": updating, "current": cur,
            }
        if self._tray:
            n = len(running)
            self._tray.set_tooltip(f"MaaHub · {n} 个程序运行中" if n else "MaaHub")
        return {
            "running": running,
            "seq": seq,
            "schedules": schedules,
            "events": events,
            "now": time.time(),
        }

    def activity(self, aid):
        a = self._hub.get(aid)
        since = self._hub.run_started.get(aid, 0) if self._hub.running.get(aid) else 0
        return integrations.activity(a, since)

    # ---------- 更新检查（只读）
    def check_update(self, aid=None, force=True):
        h = self._hub
        if aid:
            with h.lock:
                a = dict(h.get(aid))
            return integrations.check_update(a, force=force)
        with h.lock:
            apps = [dict(a) for a in h.apps]
        if not apps:
            return {}
        results = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(apps))) as ex:
            futs = {ex.submit(integrations.check_update, a, force): a for a in apps}
            for fut, a in futs.items():
                try:
                    results[a["id"]] = fut.result()
                except Exception as e:
                    results[a["id"]] = {
                        "status": "error", "current": "", "latest": "",
                        "has_update": False, "source": "", "url": "", "note": "",
                        "checked_at": time.time(), "error": str(e),
                    }
        return results

    def restart_as_admin(self):
        """以管理员身份重新启动 MaaHub"""
        if getattr(sys, "frozen", False):
            exe, args = sys.executable, []
        else:
            exe, args = sys.executable.replace("python.exe", "pythonw.exe"), [os.path.abspath(__file__)]
        core.shell_runas(exe, args, core.BASE_DIR)
        self.quit_app()
        return True

    def quit_app(self):
        self._exiting = True
        if self._tray:
            self._tray.stop()
        if self._window:
            self._window.destroy()
        return True

    def show_window(self):
        if not self._window:
            return
        try:
            self._window.show()
            self._window.restore()
        except Exception:
            pass
        hwnd = tray.find_own_hwnd(self._window.title)
        if hwnd:
            tray.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            tray.user32.SetForegroundWindow(hwnd)

    def test_notification(self):
        if self._tray and self._tray.notify("MaaHub", "桌面通知已启用，后台运行完成或出错时会提醒你。", "info"):
            return True
        return False

    # ---------- 修改
    def update(self, aid, fields):
        h = self._hub
        with h.lock:
            a = h.get(aid)
            for k, v in (fields or {}).items():
                if k in EDITABLE:
                    a[k] = v
            h.save()
            return self._view(a)

    def save_app(self, data):
        h = self._hub
        with h.lock:
            if data.get("id"):
                a = h.get(data["id"])
                if data.get("kind") and data["kind"] != a["kind"]:
                    a["profile"] = ""
            else:
                a = core.new_app(data.get("name", ""), data.get("folder", ""),
                                 data.get("kind") or None, data.get("exe") or None)
                h.apps.append(a)
            for k, v in data.items():
                if k in EDITABLE:
                    a[k] = v
            h.save()
        h.refresh()
        return self._view(a)

    def delete(self, aid):
        h = self._hub
        with h.lock:
            h.apps.remove(h.get(aid))
            h.save()
        return True

    def reorder(self, ids):
        h = self._hub
        with h.lock:
            order = {i: n for n, i in enumerate(ids)}
            h.apps.sort(key=lambda a: order.get(a["id"], 1 << 30))
            h.save()
        return True

    def set_setting(self, key, value):
        h = self._hub
        with h.lock:
            h.settings[key] = value
            h.save()
        return True

    # ---------- 运行
    def launch(self, aid):
        return self._hub.launch(aid)

    def stop(self, aid):
        self._hub.stop(aid)
        return True

    def seq_start(self):
        self._hub.start_sequence()
        return True

    def seq_cancel(self):
        self._hub.cancel_sequence()
        return True

    # ---------- 定时计划
    def save_schedule(self, data):
        s = self._hub.save_schedule(data or {})
        with self._hub.lock:
            return self._sched_view(s)

    def delete_schedule(self, sid):
        self._hub.delete_schedule(sid)
        return True

    def toggle_schedule(self, sid, enabled):
        s = self._hub.toggle_schedule(sid, enabled)
        with self._hub.lock:
            return self._sched_view(s)

    def run_schedule(self, sid):
        self._hub.run_schedule_now(sid)
        return True

    # ---------- 文件、日志与报错截图
    def open_folder(self, aid):
        os.startfile(self._hub.get(aid)["folder"])
        return True

    def _check_app_file(self, path):
        p = core.norm(path)
        if not any(p.startswith(core.norm(a["folder"]) + os.sep) for a in self._hub.apps):
            raise PermissionError("只能访问已添加应用目录中的文件")
        return path

    def logs(self, aid):
        a = self._hub.get(aid)
        out = []
        for p in core.list_logs(a):
            try:
                st = os.stat(p)
            except OSError:
                continue
            out.append({"path": p, "name": os.path.relpath(p, a["folder"]),
                        "mtime": st.st_mtime, "size": st.st_size})
        return out

    def read_log(self, path):
        return core.tail_lines(self._check_app_file(path))

    def open_log_external(self, path):
        subprocess.Popen(["notepad.exe", self._check_app_file(path)])
        return True

    def reveal_file(self, path):
        p = os.path.normpath(self._check_app_file(path))
        subprocess.Popen(["explorer.exe", "/select,", p])
        return True

    def screenshots(self, aid):
        a = self._hub.get(aid)
        return integrations.error_screenshots(a, limit=8)

    def read_screenshot(self, path, thumb=False):
        p = self._check_app_file(path)
        if not os.path.isfile(p):
            raise FileNotFoundError("截图文件不存在")
        from PIL import Image
        im = Image.open(p)
        im.load()
        if thumb:
            im = im.convert("RGB")
            im.thumbnail((360, 240))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=82)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        if max(im.size) > 1920:
            im.thumbnail((1920, 1920))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    def pick_folder(self):
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return os.path.normpath(res[0]) if res else None

    def detect(self, folder):
        kind, exe = core.detect_app(folder)
        name, sub = core.suggest_name(folder, kind) if kind else ("", "")
        return {"kind": kind, "exe": exe, "exes": core.list_exes(folder) if os.path.isdir(folder) else [],
                "name": name, "subtitle": sub}

    def scan(self, root):
        """递归扫描最多 3 层子目录，自动找出尚未添加的 MAA 系程序"""
        known = {core.norm(a["folder"]) for a in self._hub.apps}
        found = []
        seen = set()

        def walk(d, depth):
            nd = core.norm(d)
            if nd in seen:
                return
            seen.add(nd)
            if core.is_maa_family(d):
                if nd not in known:
                    kind, exe = core.detect_app(d)
                    if kind:
                        name, sub = core.suggest_name(d, kind)
                        found.append({"name": name, "subtitle": sub, "folder": os.path.normpath(d),
                                      "kind": kind, "exe": exe, "kind_label": core.KINDS[kind]["label"]})
                return  # 命中程序根目录后不再向下钻取
            if depth >= 3:
                return
            try:
                entries = sorted(os.scandir(d), key=lambda e: e.name.lower())
            except OSError:
                return
            for entry in entries:
                if entry.is_dir(follow_symlinks=False) and entry.name.lower() not in SKIP_SCAN_DIRS:
                    walk(entry.path, depth + 1)

        if root and os.path.isdir(root):
            walk(root, 0)
        return found

    def add_many(self, items):
        for it in items:
            self.save_app({k: it.get(k, "") for k in ("name", "subtitle", "folder", "kind", "exe")})
        return True

    def open_url(self, url):
        if url.startswith(("https://", "http://")):
            os.startfile(url)
        return True

    def set_title_theme(self, dark):
        """按当前进程 PID 精确让 Windows 标题栏跟随深浅色"""
        try:
            tray.set_window_dark_title(bool(dark), self._window.title)
        except Exception:
            pass
        return True


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    hub = core.Hub()
    api = Api(hub)
    win = webview.create_window(
        "MaaHub", os.path.join(WEB_DIR, "index.html"), js_api=api,
        width=1320, height=860, min_size=(1040, 680), background_color="#0f1117",
    )
    api._window = win

    def get_status():
        with hub.lock:
            n = sum(1 for p in hub.running.values() if p)
        return f"正在运行 {n} 个程序" if n else "当前无运行中的程序"

    def tray_check_update():
        res = api.check_update(None, force=True)
        ups = [hub.get(aid)["name"] for aid, r in res.items() if r.get("has_update")]
        if ups:
            msg = f"发现更新：{'、'.join(ups)}"
            hub.notify("info", msg, desktop=True)
        else:
            hub.notify("info", "全部程序均已是最新版本", desktop=True)

    tray_icon = tray.TrayIcon(
        ICON_PATH,
        on_show=api.show_window,
        on_quit=api.quit_app,
        on_check_update=tray_check_update,
        get_status=get_status,
    )
    api._tray = tray_icon

    def on_desktop_notify(kind, text):
        if hub.settings.get("desktop_notify", True):
            tray_icon.notify("MaaHub", text, kind)

    hub.on_notify = on_desktop_notify

    def on_closing():
        if api._exiting or not hub.settings.get("close_to_tray", True):
            return True
        win.hide()
        if not api._minimized_hint_shown:
            api._minimized_hint_shown = True
            tray_icon.notify("MaaHub", "已最小化到系统托盘，单击图标恢复，右键可退出。", "info")
        return False

    win.events.closing += on_closing
    tray_icon.start()
    try:
        webview.start(debug=os.environ.get("MAAHUB_DEBUG") == "1")
    finally:
        tray_icon.stop()


if __name__ == "__main__":
    main()
