# -*- coding: utf-8 -*-
"""
与各自动化软件“贯通”的部分：
  · 真实版本：读 exe 文件版本、interface.json、软件自己的日志，而不是文件夹名
  · 配置与任务：读各软件自己的配置文件，列出每套配置/实例里的任务和勾选状态（只读）
  · 运行动态：从日志里解析任务开始/完成/失败事件与启动分界
  · 元数据与只读更新检查：解析 interface.json 的 github / mirrorchyan_rid，查询远端最新版本
  · 报错现场截图：扫描 debug/on_error 等目录中的错误截图（只读）

支持的格式：
  maa_wpf  MAA 官方界面   config/gui.new.json、resource/version.json、debug/asst.log
  mfa      MFAAvalonia    appsettings.json、config/instances/*.json、logs/log-*.log、debug/maafw.log
  mxu      MXU            config/mxu-*.json、debug/maafw.log、debug/日期.log
"""
import ctypes
import glob
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes

USER_AGENT = "MaaHub/1.2.0 (+https://github.com/platypusy/MaaHub)"


# ================================================================ 通用读取
def _strip_jsonc(text):
    """去掉 // 和 /* */ 注释以及尾随逗号（忽略字符串内部）"""
    out, i, n = [], 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
        elif c == '"':
            in_str = True
            out.append(c)
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


_json_cache = {}


def read_jsonc(path):
    """读取 JSON / JSONC，按修改时间缓存；失败返回 None"""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    hit = _json_cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    data = None
    for enc in ("utf-8-sig", "gbk"):
        try:
            with open(path, encoding=enc) as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):
            continue
        try:
            data = json.loads(text)
        except ValueError:
            try:
                data = json.loads(_strip_jsonc(text))
            except ValueError:
                data = None
        break
    _json_cache[path] = (mtime, data)
    return data


def file_version(path):
    """读取 exe/dll 的产品版本（去掉 +commit 后缀）；读不到返回空串"""
    ver = ctypes.WinDLL("version")
    size = ver.GetFileVersionInfoSizeW(path, None)
    if not size:
        return ""
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        return ""
    ptr, ln = ctypes.c_void_p(), wintypes.UINT()
    langs = []
    if ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
        arr = (wintypes.WORD * (ln.value // 2)).from_address(ptr.value)
        langs = ["%04x%04x" % (arr[i], arr[i + 1]) for i in range(0, len(arr), 2)]
    for lang in langs + ["040904b0", "000004b0"]:
        for key in ("ProductVersion", "FileVersion"):
            if ver.VerQueryValueW(buf, f"\\StringFileInfo\\{lang}\\{key}", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                s = ctypes.wstring_at(ptr.value, ln.value).strip("\x00 ").split("+")[0]
                if s:
                    return s
    return ""


def _norm_ver(v):
    v = str(v or "").strip()
    return v if not v or v[0] in "vV" else "v" + v


def _newest(pattern):
    files = [f for f in glob.glob(pattern) if os.path.isfile(f)]
    return max(files, key=os.path.getmtime) if files else None


def _grep_last(path, regex, max_bytes=4_000_000):
    """在文件末尾 max_bytes 内找最后一个匹配，返回 match 或 None"""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    last = None
    for m in re.finditer(regex, text):
        last = m
    return last


# ================================================================ MaaFramework 项目接口（interface.json）
def pi_interface(folder):
    """递归合并 interface.json 及其 import 文件，返回 (interface, tasks, zh 翻译表)"""
    root_path = os.path.join(folder, "interface.json")
    root = read_jsonc(root_path)
    if not isinstance(root, dict):
        return None, [], {}
    tasks = []
    visited = set()

    def collect(path, doc):
        norm_p = os.path.normcase(os.path.abspath(path))
        if norm_p in visited or not isinstance(doc, dict):
            return
        visited.add(norm_p)
        t_list = doc.get("task")
        if isinstance(t_list, list):
            tasks.extend(t_list)
        elif isinstance(t_list, dict):
            tasks.extend(v for v in t_list.values() if isinstance(v, dict))
        base = os.path.dirname(path)
        for rel in doc.get("import") or []:
            if not isinstance(rel, str):
                continue
            cand = os.path.join(folder, rel)
            if not os.path.isfile(cand):
                cand = os.path.join(base, rel)
            sub = read_jsonc(cand)
            if isinstance(sub, dict):
                collect(cand, sub)

    collect(root_path, root)

    zh = {}
    langs = root.get("languages") or {}
    for key in ("zh_cn", "zh-CN", "zh_CN", "zh-cn", "zh_hans"):
        if key in langs:
            zh = read_jsonc(os.path.join(folder, langs[key])) or {}
            break
    return root, tasks, zh


def tr(text, zh):
    """把 "$key" 形式的文本翻译成中文"""
    if isinstance(text, str) and text.startswith("$"):
        return zh.get(text[1:], text[1:])
    return text or ""


def pi_task_labels(folder):
    """返回 ({任务名: 中文名}, {入口节点: 中文名})"""
    _, tasks, zh = pi_interface(folder)
    by_name, by_entry = {}, {}
    for t in tasks:
        label = tr(t.get("label"), zh) or tr(t.get("display"), zh) or t.get("name") or ""
        if t.get("name"):
            by_name[t["name"]] = label
        if t.get("entry"):
            by_entry.setdefault(t["entry"], label)
    return by_name, by_entry


def _parse_github(raw):
    """将各种形式的 GitHub 地址规范化为 (url, owner/repo)"""
    s = str(raw or "").strip()
    if not s:
        return "", ""
    m = re.search(r"github\.com/([A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+)", s, re.I)
    if m:
        repo = m.group(1).removesuffix(".git")
        return f"https://github.com/{repo}", repo
    if re.fullmatch(r"[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+", s):
        return f"https://github.com/{s}", s
    return "", ""


def pi_meta(folder):
    """从 interface.json 提取项目元数据（自动翻译多语言字段）"""
    root, _, zh = pi_interface(folder)
    if not isinstance(root, dict):
        return {}
    gh_url, gh_repo = _parse_github(root.get("github") or root.get("url"))
    label = tr(root.get("label"), zh) or tr(root.get("title"), zh) or tr(root.get("display"), zh)
    desc = tr(root.get("description"), zh)
    # 去掉 markdown 标记与换行，保留简洁单行简介
    if desc:
        desc = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", desc)
        desc = re.sub(r"[#*`_>]+", "", desc).splitlines()[0].strip()
        if len(desc) > 48:
            desc = desc[:47] + "…"
    return {
        "name": str(root.get("name") or "").strip(),
        "label": str(label or "").strip(),
        "description": desc,
        "version": str(root.get("version") or "").strip(),
        "icon": str(root.get("icon") or "").strip(),
        "github": gh_url,
        "github_repo": gh_repo,
        "mirrorchyan_rid": str(root.get("mirrorchyan_rid") or "").strip(),
    }


def repo_info(app):
    """返回应用的仓库与更新源信息（优先 interface.json，MAA 官方内置默认源）"""
    meta = pi_meta(app.get("folder", ""))
    gh_url = meta.get("github", "")
    gh_repo = meta.get("github_repo", "")
    rid = meta.get("mirrorchyan_rid", "")
    if app.get("kind") == "maa_wpf":
        gh_url = gh_url or "https://github.com/MaaAssistantArknights/MaaAssistantArknights"
        gh_repo = gh_repo or "MaaAssistantArknights/MaaAssistantArknights"
        rid = rid or "MAA"
    return {"github": gh_url, "github_repo": gh_repo, "mirrorchyan_rid": rid}


# ================================================================ 真实版本
def versions(app):
    """返回 [{"label", "value", "note"}]，第一项是主版本"""
    folder, kind = app["folder"], app["kind"]
    exe = os.path.join(folder, app.get("exe", ""))
    out = []
    info = read_jsonc(os.path.join(folder, "interface.json")) or {}

    if kind == "maa_wpf":
        v = file_version(exe) if os.path.isfile(exe) else ""
        out.append({"label": "程序", "value": _norm_ver(v), "note": "MAA.exe 文件版本"})
        res = read_jsonc(os.path.join(folder, "resource", "version.json")) or {}
        if res.get("last_updated"):
            name = (res.get("activity") or {}).get("name", "")
            out.append({"label": "资源", "value": res["last_updated"][:10],
                        "note": f"resource/version.json · 当期活动「{name}」" if name else "resource/version.json"})
        return [x for x in out if x["value"]]

    if info.get("version"):
        out.append({"label": "本体", "value": _norm_ver(info["version"]),
                    "note": f"{info.get('name') or '资源'} 的版本（interface.json）"})

    if kind == "mfa":
        log = _newest(os.path.join(folder, "logs", "log-*.log"))
        m = _grep_last(log, r"程序版本[:：]\s*(v?[\w.\-]+)") if log else None
        if m:
            out.append({"label": "界面", "value": _norm_ver(m.group(1)), "note": "MFAAvalonia，取自最近一次启动日志"})
    elif kind == "mxu":
        v = file_version(exe) if os.path.isfile(exe) else ""
        if v:
            out.append({"label": "界面", "value": _norm_ver(v), "note": f"MXU（{app.get('exe')} 文件版本）"})
    elif kind == "custom" and os.path.isfile(exe):
        v = file_version(exe)
        if v:
            out.append({"label": "程序", "value": _norm_ver(v), "note": f"{app.get('exe')} 文件版本"})

    if kind in ("mfa", "mxu"):
        m = _grep_last(os.path.join(folder, "debug", "maafw.log"), r"\]\s*Version (v[\w.\-]+)")
        if m:
            out.append({"label": "框架", "value": m.group(1), "note": "MaaFramework，取自 maafw.log"})
    return out


# ================================================================ 只读版本更新检查
_update_cache = {}
UPDATE_CACHE_TTL = 600


def _ver_key(v):
    """将版本串转为可比较元组：(主数字列表, 是否正式版, 预发布文本)"""
    s = str(v or "").strip().lstrip("vV")
    if not s:
        return None
    main, _, pre = s.partition("-")
    nums = [int(x) for x in re.findall(r"\d+", main)]
    if not nums:
        return None
    # 去掉尾部多余的 0 便于比较（例如 6.14.1.0 == 6.14.1）
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    is_stable = 1 if not pre else 0
    return (nums, is_stable, pre.lower())


def is_newer_version(remote, local):
    rk, lk = _ver_key(remote), _ver_key(local)
    if not rk:
        return False
    if not lk:
        return True
    # 补齐长度比较数字部分
    rn, ln = list(rk[0]), list(lk[0])
    m = max(len(rn), len(ln))
    rn += [0] * (m - len(rn))
    ln += [0] * (m - len(ln))
    if rn != ln:
        return rn > ln
    if rk[1] != lk[1]:
        return rk[1] > lk[1]
    return rk[2] > lk[2]


def _http_json(url, timeout=8):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _clean_note(text, limit=260):
    if not text:
        return ""
    lines = [ln.strip() for ln in str(text).splitlines() if ln.strip()]
    joined = "\n".join(lines[:6])
    return joined[:limit] + ("…" if len(joined) > limit else "")


def cached_update(aid):
    return _update_cache.get(aid)


def check_update(app, force=False):
    """只读检查应用是否有新版本（优先 Mirror酱 公开版本查询，回退 GitHub Releases）"""
    aid = app["id"]
    now = time.time()
    hit = _update_cache.get(aid)
    if hit and not force and (now - hit.get("checked_at", 0) < UPDATE_CACHE_TTL):
        return hit

    vers = versions(app)
    local_ver = vers[0]["value"] if vers else ""
    repo = repo_info(app)
    rid = repo.get("mirrorchyan_rid")
    gh_repo = repo.get("github_repo")
    gh_url = repo.get("github")

    if not rid and not gh_repo:
        res = {
            "status": "unsupported", "current": local_ver, "latest": "",
            "has_update": False, "source": "", "url": "", "note": "",
            "checked_at": now, "error": "未配置更新源",
        }
        _update_cache[aid] = res
        return res

    errors = []
    # 1. Mirror酱公开接口（不带 CDK 亦可查询最新版本号与发布说明）
    if rid:
        try:
            q = urllib.parse.urlencode({
                "current_version": local_ver or "",
                "os": "win",
                "arch": "x64",
            })
            url = f"https://mirrorchyan.com/api/resources/{urllib.parse.quote(rid)}/latest?{q}"
            data = _http_json(url, timeout=8)
            payload = data.get("data") if isinstance(data, dict) else None
            latest = _norm_ver((payload or {}).get("version_name") or "")
            if latest:
                release_url = f"{gh_url}/releases/latest" if gh_url else f"https://mirrorchyan.com/zh/projects?rid={urllib.parse.quote(rid)}"
                res = {
                    "status": "ok",
                    "current": local_ver,
                    "latest": latest,
                    "has_update": is_newer_version(latest, local_ver),
                    "source": "Mirror酱",
                    "url": release_url,
                    "note": _clean_note((payload or {}).get("release_note") or ""),
                    "checked_at": now,
                    "error": "",
                }
                _update_cache[aid] = res
                return res
            errors.append(f"Mirror酱返回异常（code={data.get('code') if isinstance(data, dict) else '?'}）")
        except Exception as e:
            errors.append(f"Mirror酱：{e}")

    # 2. 回退 GitHub Releases API
    if gh_repo:
        try:
            data = _http_json(f"https://api.github.com/repos/{gh_repo}/releases/latest", timeout=8)
            latest = _norm_ver(data.get("tag_name") or data.get("name") or "")
            if latest:
                res = {
                    "status": "ok",
                    "current": local_ver,
                    "latest": latest,
                    "has_update": is_newer_version(latest, local_ver),
                    "source": "GitHub",
                    "url": data.get("html_url") or f"{gh_url}/releases/latest",
                    "note": _clean_note(data.get("body") or ""),
                    "checked_at": now,
                    "error": "",
                }
                _update_cache[aid] = res
                return res
            errors.append("GitHub 未返回版本号")
        except Exception as e:
            errors.append(f"GitHub：{e}")

    res = {
        "status": "error", "current": local_ver, "latest": "",
        "has_update": False, "source": "", "url": f"{gh_url}/releases/latest" if gh_url else "",
        "note": "", "checked_at": now, "error": "；".join(errors) or "检查失败",
    }
    _update_cache[aid] = res
    return res


# ================================================================ 配置与任务
MAA_TYPE_NAMES = {
    "StartUp": "开始唤醒", "Recruit": "自动公招", "Infrast": "基建换班", "Fight": "理智作战",
    "Mall": "信用收支", "Award": "领取奖励", "Roguelike": "自动肉鸽", "Reclamation": "生息演算",
    "CloseDown": "关闭游戏", "Copilot": "自动战斗", "Depot": "仓库识别", "OperBox": "干员识别",
    "Custom": "自定义任务", "SingleStep": "单步任务", "VideoRecognition": "视频识别",
}
MAA_STAGE_NAMES = {"Annihilation": "剿灭", "": "当前/上次", "CurrentOrLast": "当前/上次"}
MAA_INFRAST_MODE = {"Normal": "常规", "Rotation": "队列轮换", "Custom": "自定义"}


def _maa_detail(t):
    tt = t.get("TaskType", "")
    if tt == "Fight":
        plan = t.get("StagePlan") or ([t.get("Stage")] if t.get("Stage") is not None else [])
        names = [MAA_STAGE_NAMES.get(s, s) for s in plan]
        return "关卡 " + " → ".join(names) if names else ""
    if tt == "Infrast":
        return MAA_INFRAST_MODE.get(t.get("Mode", ""), t.get("Mode", ""))
    if tt == "Roguelike":
        return " · ".join(x for x in (t.get("Theme", ""), t.get("Mode", "")) if x)
    return ""


def _maa_configs(folder):
    path = os.path.join(folder, "config", "gui.new.json")
    data = read_jsonc(path)
    if not isinstance(data, dict):  # 旧版 MAA 只有 gui.json，且不含任务队列
        old = read_jsonc(os.path.join(folder, "config", "gui.json")) or {}
        return [{"value": k, "label": k, "current": k == old.get("Current"), "groups": []}
                for k in (old.get("Configurations") or {})]
    cur = data.get("Current")
    out = []
    for name, cfg in (data.get("Configurations") or {}).items():
        tasks = [{"name": t.get("Name") or MAA_TYPE_NAMES.get(t.get("TaskType"), t.get("TaskType", "?")),
                  "type": t.get("TaskType", ""), "enabled": bool(t.get("IsEnable")),
                  "detail": _maa_detail(t)} for t in cfg.get("TaskQueue") or []]
        out.append({"value": name, "label": name, "current": name == cur,
                    "groups": [{"title": "任务队列", "tasks": tasks}]})
    return out


def has_mfa_instances(folder):
    return bool(glob.glob(os.path.join(folder, "config", "instances", "*.json")))


def _mfa_configs(folder):
    """
    新版 MFAAvalonia 使用 config/instances/<id>.json 多实例模型，CLI 支持 -i <id|name> --autostart -q。
    若存在多实例目录，则直接把每个实例作为独立可选项；否则回退到旧版 config/*.json。
    """
    settings = read_jsonc(os.path.join(folder, "appsettings.json")) or {}
    inst_dir = os.path.join(folder, "config", "instances")
    disk_ids = [os.path.splitext(os.path.basename(p))[0] for p in sorted(glob.glob(os.path.join(inst_dir, "*.json")))]
    if disk_ids:
        ordered = [i.strip() for i in str(settings.get("Instances.Order") or settings.get("Instances.List") or "").split(",") if i.strip()]
        ids = [i for i in ordered if i in disk_ids] + [i for i in disk_ids if i not in ordered]
        last_active = str(settings.get("Instances.LastActive") or "").strip()
        out = []
        for idx, iid in enumerate(ids):
            inst = read_jsonc(os.path.join(inst_dir, iid + ".json"))
            if not isinstance(inst, dict):
                continue
            label = str(inst.get("InstanceName") or settings.get(f"Instance.{iid}.Name") or iid).strip()
            ctrl = str(inst.get("CurrentControllerName") or "").strip()
            tasks = [{
                "name": t.get("name", "?"),
                "type": t.get("entry", ""),
                "enabled": bool(t.get("default_check")),
                "detail": f"×{t['repeat_count']}" if t.get("repeatable") and t.get("repeat_count", 1) != 1 else "",
            } for t in inst.get("TaskItems") or []]
            title = f"任务列表（{ctrl}）" if ctrl else "任务列表"
            out.append({
                "value": iid,
                "label": label,
                "current": (iid == last_active) if last_active else (idx == 0),
                "groups": [{"title": title, "tasks": tasks}],
            })
        if out:
            return out

    # 兼容旧版 MFAAvalonia（单配置 config/*.json）
    configs = []
    for p in sorted(glob.glob(os.path.join(folder, "config", "*.json"))):
        d = read_jsonc(p)
        if isinstance(d, dict) and "TaskItems" in d:
            stem = os.path.splitext(os.path.basename(p))[0]
            name = "Default" if stem == "config" else stem
            tasks = [{"name": t.get("name", "?"), "type": t.get("entry", ""), "enabled": bool(t.get("default_check")),
                      "detail": ""} for t in d.get("TaskItems") or []]
            configs.append({"value": name, "label": name, "current": name == "Default",
                            "groups": [{"title": "任务列表", "tasks": tasks}]})
    return configs


def _mxu_configs(folder):
    by_name, _ = pi_task_labels(folder)
    out = []
    for p in glob.glob(os.path.join(folder, "config", "mxu-*.json")):
        d = read_jsonc(p) or {}
        last = d.get("lastActiveInstanceId")
        for inst in d.get("instances") or []:
            tasks = []
            for a in inst.get("preActions") or []:
                tasks.append({"name": a.get("customName") or "前置程序", "type": "pre",
                              "enabled": bool(a.get("enabled")), "detail": "前置程序"})
            for t in inst.get("tasks") or []:
                n = t.get("taskName", "?")
                tasks.append({"name": by_name.get(n, n), "type": n, "enabled": bool(t.get("enabled")), "detail": ""})
            detail = " · ".join(x for x in (inst.get("controllerName"), inst.get("resourceName")) if x)
            out.append({"value": inst.get("name", ""), "label": inst.get("name", ""), "current": inst.get("id") == last,
                        "groups": [{"title": f"任务列表（{detail}）" if detail else "任务列表", "tasks": tasks}]})
    return out


def configs(app):
    try:
        if app["kind"] == "maa_wpf":
            return _maa_configs(app["folder"])
        if app["kind"] == "mfa":
            return _mfa_configs(app["folder"])
        if app["kind"] == "mxu":
            return _mxu_configs(app["folder"])
    except Exception:
        pass
    return []


# ================================================================ 日志：主日志、运行动态与报错截图
def primary_logs(app):
    """按“对用户最有用”排序的日志文件"""
    f, kind = app["folder"], app["kind"]
    j = lambda *p: os.path.join(f, *p)
    pri = []
    if kind == "maa_wpf":
        pri = [j("debug", "asst.log"), j("debug", "gui.log")]
    elif kind == "mfa":
        pri = [_newest(j("logs", "log-*.log")), j("debug", "maafw.log")]
    elif kind == "mxu":
        dated = [x for x in glob.glob(j("debug", "*.log")) if re.match(r"\d{4}-\d\d-\d\d", os.path.basename(x))]
        pri = [max(dated, key=os.path.getmtime) if dated else None, j("debug", "maafw.log"), j("debug", "mxu-tauri.log")]
    return [p for p in pri if p and os.path.isfile(p)]


def activity_source(app):
    """解析任务事件用的日志"""
    f = app["folder"]
    if app["kind"] == "maa_wpf":
        return os.path.join(f, "debug", "asst.log")
    if app["kind"] in ("mfa", "mxu"):
        return os.path.join(f, "debug", "maafw.log")
    return None


def error_screenshots(app, limit=8):
    """扫描应用目录中的报错现场截图（debug/on_error、debug/error 等），按最新时间倒序返回"""
    folder = app.get("folder", "")
    if not folder or not os.path.isdir(folder):
        return []
    exts = ("*.png", "*.jpg", "*.jpeg", "*.webp")
    found = []
    seen = set()
    for sub in (("debug", "on_error"), ("debug", "error"), ("debug", "dumps")):
        d = os.path.join(folder, *sub)
        if not os.path.isdir(d):
            continue
        for ext in exts:
            for p in glob.glob(os.path.join(d, ext)):
                np = os.path.normcase(os.path.abspath(p))
                if np in seen or not os.path.isfile(p):
                    continue
                seen.add(np)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                found.append({
                    "path": p,
                    "name": os.path.basename(p),
                    "rel": os.path.relpath(p, folder),
                    "mtime": st.st_mtime,
                    "size": st.st_size,
                })
    found.sort(key=lambda x: x["mtime"], reverse=True)
    return found[:limit]


_TS = r"^\[(\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d)(?:\.\d+)?\]"
RE_MAA = re.compile(_TS + r".*?append_callback \| (TaskChainStart|TaskChainCompleted|TaskChainError|TaskChainStopped|"
                    r"AllTasksCompleted|TaskChainExtraInfo)\s*(\{.*\})?", re.M)
RE_MAA_START = re.compile(_TS + r".*MaaCore Process Start", re.M)
RE_FW_BOOT = re.compile(_TS + r".*?\]\s*Version (v[\w.\-]+)", re.M)
RE_FW_START = re.compile(_TS + r".*?task start:\s*\[cb_detail=(\{.*?\})\]", re.M)
RE_FW_END = re.compile(_TS + r".*?task end:\s*\[cb_detail=(\{.*?\})\]\s*\[ret=(\w+)\]", re.M)


def _ts(s):
    try:
        return time.mktime(time.strptime(s.replace("T", " "), "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return 0


def _tail_text(path, max_bytes=3_000_000):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


_act_cache = {}


def activity(app, since=0):
    """带缓存：日志没变化时直接返回上次结果"""
    src = activity_source(app)
    try:
        st = os.stat(src) if src else None
    except OSError:
        st = None
    key = (app["id"], src, st and st.st_mtime, st and st.st_size, int(since))
    hit = _act_cache.get(app["id"])
    if hit and hit[0] == key:
        return hit[1]
    res = _activity(app, since)
    _act_cache[app["id"]] = (key, res)
    return res


def _activity(app, since=0):
    """
    解析最近的任务事件。返回
      {"events": [{"t", "kind": start|done|fail|stop|all|boot, "text"}], "current": 当前任务名或 None,
       "source": 日志文件名}
    since：只返回该时间之后的事件（运行中传入启动时间）
    """
    src = activity_source(app)
    if not src or not os.path.isfile(src):
        return {"events": [], "current": None, "source": None}
    text = _tail_text(src)
    events = []
    if app["kind"] == "maa_wpf":
        names = {}
        for cfg in _maa_configs(app["folder"]):
            if cfg["current"]:
                for g in cfg["groups"]:
                    for t in g["tasks"]:
                        if t["enabled"]:
                            names.setdefault(t["type"], t["name"])
        for m in RE_MAA_START.finditer(text):
            events.append((m.start(), _ts(m.group(1)), "boot", "MAA 核心已启动"))
        for m in RE_MAA.finditer(text):
            kind, raw = m.group(2), m.group(3) or "{}"
            try:
                chain = json.loads(raw).get("taskchain", "")
            except ValueError:
                chain = ""
            name = names.get(chain) or MAA_TYPE_NAMES.get(chain, chain)
            k = {"TaskChainStart": "start", "TaskChainCompleted": "done", "TaskChainError": "fail",
                 "TaskChainStopped": "stop", "AllTasksCompleted": "all"}.get(kind)
            if not k:
                continue
            txt = {"start": f"开始 {name}", "done": f"完成 {name}", "fail": f"{name} 出错",
                   "stop": f"{name} 已停止", "all": "全部任务完成"}[k]
            events.append((m.start(), _ts(m.group(1)), k, txt))
    else:
        by_name, by_entry = pi_task_labels(app["folder"])
        label = lambda e: by_entry.get(e) or by_name.get(e) or e
        for m in RE_FW_BOOT.finditer(text):
            events.append((m.start(), _ts(m.group(1)), "boot", f"MaaFramework {m.group(2)} 已启动"))
        for m in RE_FW_START.finditer(text):
            try:
                e = json.loads(m.group(2)).get("entry", "")
            except ValueError:
                e = ""
            events.append((m.start(), _ts(m.group(1)), "start", f"开始 {label(e)}"))
        for m in RE_FW_END.finditer(text):
            try:
                e = json.loads(m.group(2)).get("entry", "")
            except ValueError:
                e = ""
            ok = m.group(3) == "true"
            events.append((m.start(), _ts(m.group(1)), "done" if ok else "fail",
                           f"完成 {label(e)}" if ok else f"{label(e)} 失败"))
    events.sort(key=lambda x: x[0])
    if not since:  # 没给时间：只取最近一次启动之后的事件
        boots = [i for i, e in enumerate(events) if e[2] == "boot"]
        if boots:
            events = events[boots[-1]:]
    evs = [{"t": t, "kind": k, "text": s} for _, t, k, s in events if t >= since - 5]
    current = None
    for e in evs:
        if e["kind"] == "start":
            current = e["text"][3:]
        elif e["kind"] in ("done", "fail", "stop", "all"):
            current = None
    return {"events": evs[-40:], "current": current, "source": os.path.relpath(src, app["folder"])}
