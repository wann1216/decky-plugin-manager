# 插件管理器（Plugin Manager）— Decky 插件后端
# 列出 ~/homebrew/plugins 下所有插件，支持彻底停用/启用（改名 plugin.json + 重启 plugin_loader）。
import asyncio
import json
import os
import re
import subprocess
import time
from pathlib import Path

try:
    import framegen  # 插帧插件的彻底停用与冲突检测
except ImportError:  # 打包时漏了文件也不该让整个插件起不来
    framegen = None


def _plugins_dir():
    # plugin_loader 以 root 运行，~ 可能指向 /root；按 UNPRIVILEGED_PATH → 绝对路径 → ~ 的顺序找
    cands = [os.environ.get("UNPRIVILEGED_PATH", "") + "/plugins",
             "/var/home/armada/homebrew/plugins",
             os.path.expanduser("~/homebrew/plugins")]
    for p in cands:
        if p.strip("/") and Path(p).is_dir():
            return Path(p)
    return Path(cands[1])


PLUGINS_DIR = _plugins_dir()

# 特别重要的插件：黄色显示，停用需二次确认
PM_IMPORTANT = {
    "plugin-manager": "本插件：插件管理器。停用后将无法从界面管理插件，而且不能从界面恢复（需手动把 plugin.json.disabled 改回 plugin.json），所以停用前会再确认一次。",
    "workbuddy": "WorkBuddy 设备助手：对话运维、备份、手机文件收发、经验库。停用后此面板与全部自动化消失。",
    "armada-control": "ArmadaOS 系统控制：电源/休眠策略、按键与手柄映射、设备级设置。停用影响掌机系统功能。",
    "DeckyClash": "网络代理：分流规则与站点加速（GitHub 等走代理的规则在此维护）。停用后部分网络访问变慢或不通。",
}

PM_DESC = {
    "plugin-manager": "插件管理器：一行行列出已安装的全部 Decky 插件，开关一键彻底停用/启用（摘掉插件清单并重启插件加载器，后台任务与面板功能全部停掉/恢复），特别重要的插件黄色标注、停用需二次确认，底部显示选中插件的功能介绍。",
    "DeckyClash": "Clash/mihomo 代理面板：订阅、分流规则、TUN 模式。掌机访问 GitHub 等站点的加速/分流规则在这里维护。",
    "FrameWing": "画面超分与补帧：LSFG-VK 插帧与 FSR 超分，按游戏配置分辨率与帧率增强。",
    "Vela": "Vela 中文版：骁龙 NPU 按游戏超分（FSR4-NPU / SGSR3）与插帧，含系统文件包一键安装、游戏排除列表与面板汉化。",
    "armada-control": "ArmadaOS 系统控制：电源与休眠策略、按键/手柄映射、设备级设置。",
    "armada-emulation": "ArmadaOS 模拟器：游戏模拟器的安装与统一启动入口。",
    "armada-installer": "ArmadaOS 安装器：系统组件与应用的安装部署工具。",
    "armada-store": "ArmadaOS 应用商店：浏览与安装掌机应用。",
    "uu-accelerator": "UU 加速器：联机游戏网络加速（含 cgroup 与 DNS 转发兼容组件）。",
    "workbuddy": "WorkBuddy 设备助手：对话式运维、备份、手机文件收发、本地经验库与自动化任务。",
}


def plugins_state_sync():
    """已装插件清单：名称/版本/作者/启用态/是否特别重要/介绍。"""
    items = []
    try:
        dirs = sorted(PLUGINS_DIR.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "items": []}
    for d in dirs:
        if not d.is_dir() or d.name == "plugin-manager":
            continue  # 插件管理器自身不出现在列表里
        pj, dis = d / "plugin.json", d / "plugin.json.disabled"
        enabled = pj.exists()
        if not enabled and not dis.exists():
            continue  # 不是插件目录
        meta = {}
        for cand in (pj, dis):
            try:
                meta = json.loads(cand.read_text(encoding="utf-8"))
                break
            except Exception:  # noqa: BLE001
                pass
        pkg = {}
        try:
            pkg = json.loads((d / "package.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
        pub = meta.get("publish") or {}
        items.append({
            "id": d.name,
            "name": meta.get("name") or d.name,
            "version": meta.get("version") or pkg.get("version") or "",
            "author": meta.get("author") or "",
            "enabled": bool(enabled),
            "important": d.name in PM_IMPORTANT,
            "desc": PM_DESC.get(d.name) or pub.get("description") or "",
        })
    # 按 loader.json 的 pluginOrder（=侧边栏顺序）排；未登记的排到后面
    pos = {}
    try:
        for i, n in enumerate(json.loads(_loader_settings_path().read_text(encoding="utf-8")).get("pluginOrder") or []):
            pos.setdefault(n, i)
    except Exception:  # noqa: BLE001
        pass
    items.sort(key=lambda it: (pos.get(it["name"], 10 ** 6), not it["important"], it["name"].lower()))
    return {"ok": True, "items": items}



def loader_restart_sync():
    """用户显式要求时才重启加载器；延迟 5 秒，避开面板存活期。"""
    try:
        r = subprocess.run(
            ["systemd-run", "--collect", "--unit=wb-pmrestart",
             "--on-active=5", "/usr/bin/systemctl", "restart", "plugin_loader"],
            check=False, capture_output=True, timeout=8)
        if r.returncode != 0:
            return {"ok": False, "error": "调度失败: " + (r.stderr or b"").decode("utf-8", "replace")[:200]}
        return {"ok": True, "note": "5 秒后重启加载器，面板会自动关闭"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}


def plugin_toggle_sync(folder, enable):
    """彻底停用/启用插件：改名 plugin.json（加载器只在启动时扫描），再调度重启加载器生效。"""
    name = str(folder or "")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", name) or name in (".", ".."):
        return {"ok": False, "error": "bad plugin id"}
    d = PLUGINS_DIR / name
    pj, dis = d / "plugin.json", d / "plugin.json.disabled"
    if not d.is_dir() or (not pj.exists() and not dis.exists()):
        return {"ok": False, "error": "插件不存在: " + name}
    try:
        if enable and dis.exists() and not pj.exists():
            dis.rename(pj)
        elif not enable and pj.exists():
            pj.rename(dis)
    except OSError as exc:  # noqa: BLE001
        if isinstance(exc, PermissionError) or "Permission denied" in str(exc):
            return {"ok": False,
                    "error": "权限不足，无法改名 plugin.json（需以 root 运行：plugin.json 的 flags 要含 \"root\"）"}
        return {"ok": False, "error": str(exc)}
    # 不再自动重启加载器：面板开着时重启会让 Steam 界面崩掉。
    # 只标记 needs_restart，由用户点「重启加载器生效」再触发（延迟 5 秒，等面板关掉）。
    cleaned = []
    if not enable and framegen is not None:
        # 插帧类插件：只改名 plugin.json 不够，层清单 / systemd drop-in / 共享内存仍在生效
        try:
            cleaned = framegen.purge(name) or []
        except Exception:  # noqa: BLE001 - 清理失败也要放行停用
            cleaned = []
    return {"ok": True, "id": name, "enabled": bool(enable),
            "needs_restart": True, "cleanup": cleaned}


def _loader_settings_path():
    for p in (str(PLUGINS_DIR.parent / "settings" / "loader.json"),
              "/var/home/armada/homebrew/settings/loader.json",
              os.path.expanduser("~/homebrew/settings/loader.json")):
        if p.strip("/") and Path(p).is_file():
            return Path(p)
    return Path("/var/home/armada/homebrew/settings/loader.json")


ORDER_PAYLOAD = "/var/tmp/wb-order.json"
ORDER_APPLY = "/var/tmp/wb-order-apply.py"
_APPLY_SRC = """import json
p = "/var/home/armada/homebrew/settings/loader.json"
try:
    d = json.load(open(p, encoding="utf-8"))
except Exception:
    d = {}
d["pluginOrder"] = json.load(open("/var/tmp/wb-order.json", encoding="utf-8"))["names"]
json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("order written:", len(d["pluginOrder"]))
"""


def plugin_reorder_sync(order):
    """固定插件排序：写 loader.json 的 pluginOrder（=侧边栏顺序）。
    loader 运行中退出会把内存旧值写回 → 必须在「停 loader」窗口内写，
    故用 systemd-run 延迟独立执行 stop -> 写 -> start。"""
    ids = [str(x) for x in (order or [])]
    if not ids or len(ids) > 64 or len(set(ids)) != len(ids):
        return {"ok": False, "error": "bad order"}
    names = []
    for pid in ids:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", pid):
            return {"ok": False, "error": "bad plugin id"}
        d = PLUGINS_DIR / pid
        meta = None
        for cand in (d / "plugin.json", d / "plugin.json.disabled"):
            try:
                meta = json.loads(cand.read_text(encoding="utf-8"))
                break
            except Exception:  # noqa: BLE001
                pass
        if meta is None:
            return {"ok": False, "error": "插件不存在: " + pid}
        names.append(meta.get("name") or pid)
    try:  # 兜底：清单外的插件（如隐藏的插件管理器、停用中的）保持原相对位置，避免丢序/被挪到末尾
        old_order = []
        try:
            old_order = json.loads(_loader_settings_path().read_text(encoding="utf-8")).get("pluginOrder") or []
        except Exception:  # noqa: BLE001
            old_order = []
        known = set()
        for dd in PLUGINS_DIR.iterdir():
            for cand in (dd / "plugin.json", dd / "plugin.json.disabled"):
                try:
                    known.add(json.loads(cand.read_text(encoding="utf-8")).get("name") or dd.name)
                    break
                except Exception:  # noqa: BLE001
                    pass
        for nm in [n for n in old_order if n in known and n not in names]:
            names.insert(min(old_order.index(nm), len(names)), nm)
        for nm in sorted(known):
            if nm not in names:
                names.append(nm)
    except OSError:
        pass
    try:
        Path(ORDER_PAYLOAD).write_text(json.dumps({"names": names}, ensure_ascii=False), encoding="utf-8")
        Path(ORDER_APPLY).write_text(_APPLY_SRC, encoding="utf-8")
    except OSError as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    restarted = False
    for unit in ("wb-pmorder", "wb-pmorder-%d" % int(time.time())):
        try:
            r = subprocess.run(
                ["systemd-run", "--collect", "--unit=" + unit, "--on-active=8", "/bin/sh", "-c",
                 "systemctl stop plugin_loader; sleep 1; python3 " + ORDER_APPLY + "; systemctl start plugin_loader"],
                check=False, capture_output=True, timeout=8)
            restarted = r.returncode == 0
        except Exception:  # noqa: BLE001
            restarted = False
        if restarted:
            break
    return {"ok": True, "order": names, "restarting": restarted}



# ===================== 版本与更新检查 =====================
STORE_URL = "https://plugins.deckbrew.xyz/plugins"
GE_LATEST_URL = "https://api.github.com/repos/GloriousEggroll/proton-ge-custom/releases/latest"
CACHE_DIR = Path("/var/home/armada/.cache/plugin-manager")
PLUGIN_CACHE = CACHE_DIR / "plugin-updates.json"
SYS_CACHE = CACHE_DIR / "system-components.json"
CACHE_TTL = 12 * 3600


def _http_json(url, timeout=10):
    import urllib.request
    req = urllib.request.Request(url, headers={
        "User-Agent": "plugin-manager/1.1",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _cache_read(path):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(d, dict) and time.time() - float(d.get("_ts") or 0) < CACHE_TTL:
            return d
    except Exception:  # noqa: BLE001
        pass
    return None


def _cache_write(path, data):
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        data = dict(data)
        data["_ts"] = time.time()
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _clean_ver(v):
    """version 文件里有时是「1796774395 experimental-11.0-...」，取最后一个可读串。"""
    t = str(v or "").strip()
    if not t:
        return ""
    parts = t.split()
    for p in reversed(parts):
        if any(ch.isalpha() for ch in p):
            return p
    return parts[-1]


def _ver_key(v):
    """把 2.1.2 / v1.0.3 / GE-Proton9-20 都拆成可比较的数字元组。"""
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(n) for n in nums[:6]) or (0,)


def plugins_updates_sync(force=False):
    """已装插件的最新版本（Decky 商店），返回 {插件目录名: {latest, hasUpdate}}。"""
    cached = None if force else _cache_read(PLUGIN_CACHE)
    store = (cached or {}).get("store")
    if not store:
        try:
            raw = _http_json(STORE_URL, timeout=12)
            store = {}
            for entry in raw if isinstance(raw, list) else []:
                name = entry.get("name")
                vers = entry.get("versions") or []
                latest = vers[0].get("name") if vers and isinstance(vers[0], dict) else ""
                if name and latest:
                    store[name] = latest
                    store[name.lower()] = latest
            _cache_write(PLUGIN_CACHE, {"store": store})
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc), "updates": {}}

    out = {}
    try:
        for d in PLUGINS_DIR.iterdir():
            pj = d / "plugin.json"
            if not pj.is_file():
                continue
            try:
                meta = json.loads(pj.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            name, local = meta.get("name") or d.name, meta.get("version") or ""
            if not local:
                try:
                    local = json.loads((d / "package.json").read_text(encoding="utf-8")).get("version") or ""
                except Exception:  # noqa: BLE001
                    local = ""
            latest = store.get(d.name) or store.get(name) or store.get(d.name.lower()) or store.get(name.lower())
            if latest and local and _ver_key(latest) > _ver_key(local):
                out[d.name] = {"latest": latest, "current": local}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "updates": out}
    return {"ok": True, "updates": out, "count": len(out)}


def _gpu_component(force):
    """显卡驱动：本地 mesa 版本 + dnf 可升级版本。"""
    name, local = "Mesa Vulkan（freedreno）", ""
    try:
        r = subprocess.run(["rpm", "-q", "mesa-vulkan-drivers", "--qf", "%{VERSION}-%{RELEASE}"],
                           capture_output=True, text=True, timeout=8)
        if r.returncode == 0:
            local = r.stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    latest = ""
    if force:
        try:
            r = subprocess.run(["dnf", "-q", "check-update", "mesa-vulkan-drivers"],
                               capture_output=True, text=True, timeout=90)
            for line in (r.stdout or "").splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "mesa-vulkan-drivers":
                    latest = parts[1]
        except Exception:  # noqa: BLE001
            pass
    return {"id": "gpu", "name": name, "current": local, "latest": latest,
            "hasUpdate": bool(latest and _ver_key(latest) > _ver_key(local))}


def _proton_components(prev_latest=""):
    """兼容层：本机 Proton / GE 版本，GE 与 GitHub 最新 tag 比对。"""
    items, ge_latest = [], ""
    try:
        ge_latest = _http_json(GE_LATEST_URL, timeout=10).get("tag_name") or ""
    except Exception:  # noqa: BLE001
        ge_latest = ""
    if not ge_latest:
        ge_latest = prev_latest or ""
    roots = [Path("/var/home/armada/.steam/root/compatibilitytools.d"),
             Path("/usr/share/steam/compatibilitytools.d")]
    seen = set()
    for root in roots:
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            if not d.is_dir() or d.name in seen or ".bak" in d.name:
                continue
            seen.add(d.name)
            ver = d.name
            for f in ("version", "compatibilitytool.vdf"):
                try:
                    txt = (d / f).read_text(encoding="utf-8", errors="replace")
                    m = re.search(r'"?version"?\s*"?([\w.\-]+)', txt)
                    if f == "version" and txt.strip():
                        ver = txt.strip().splitlines()[0][:40]
                        break
                    if m:
                        ver = m.group(1)
                        break
                except Exception:  # noqa: BLE001
                    continue
            ver = _clean_ver(ver)
            is_ge = "GE-Proton" in d.name or "GE-Proton" in ver
            has = bool(is_ge and ge_latest and _ver_key(ge_latest) > _ver_key(ver))
            items.append({"id": d.name, "name": d.name, "current": ver,
                          "latest": ge_latest if is_ge else "",
                          "hasUpdate": has})
    return items


def system_components_sync(force=False):
    """显卡驱动 + 兼容层。force=True 才会真的去查 dnf（较慢）。"""
    cached = None if force else _cache_read(SYS_CACHE)
    if cached and cached.get("components"):
        return {"ok": True, "components": cached["components"], "cached": True}
    prev_ge = ""
    if cached:
        for c in cached.get("components") or []:
            if c.get("id") == "ge-proton" and c.get("latest"):
                prev_ge = c["latest"]
    comps = [_gpu_component(force)] + _proton_components(prev_ge)
    if cached:
        prev_map = {c.get("id"): c for c in (cached.get("components") or [])}
        for c in comps:
            if not c.get("latest"):
                old = prev_map.get(c.get("id")) or {}
                if old.get("latest"):
                    c["latest"] = old["latest"]
                    c["hasUpdate"] = _ver_key(c["latest"]) > _ver_key(c.get("current"))
    if force:
        _cache_write(SYS_CACHE, {"components": comps})
    return {"ok": True, "components": comps, "cached": False}


class Plugin:
    async def loader_restart(self):
        return await asyncio.to_thread(loader_restart_sync)


    async def plugins_list(self):
        return await asyncio.to_thread(plugins_state_sync)

    async def plugin_toggle(self, folder, enable):
        return await asyncio.to_thread(plugin_toggle_sync, folder, bool(enable))

    async def plugin_reorder(self, order):
        return await asyncio.to_thread(plugin_reorder_sync, list(order or []))

    async def fg_status(self):
        """插帧提供者扫描：谁装着了、谁在生效、有没有多个同时存在。"""
        if framegen is None:
            return {"providers": [], "conflict": False, "active": 0, "hint": "framegen.py 缺失"}
        return await asyncio.to_thread(framegen.fg_status)

    async def fg_purge(self, folder):
        """单独清理某个插帧插件留下的系统级痕迹（不清插件目录）。"""
        if framegen is None:
            return {"ok": False, "error": "framegen.py 缺失"}
        done = await asyncio.to_thread(framegen.purge, str(folder or ""))
        return {"ok": done is not None, "cleanup": done or [], "error": "" if done is not None else "不是插帧插件"}


    async def plugins_updates(self, force=False):
        return await asyncio.to_thread(plugins_updates_sync, bool(force))

    async def system_components(self, force=False):
        return await asyncio.to_thread(system_components_sync, bool(force))

    async def _unload(self):
        return True
