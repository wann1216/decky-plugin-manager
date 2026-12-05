"""插帧（Frame Generation）插件的「彻底停用」与冲突检测。

问题：插件管理器把 plugin.json 改名只让加载器不再加载插件，但插帧插件往往在系统里
留下了独立于插件本体的东西，停用后照样生效：

  · Vulkan 隐式层清单   ~/.local/share/vulkan/implicit_layer.d/*.json
  · systemd drop-in    改掉整个会话的 gamescope（FrameWing 就是这么干的）
  · 启动参数 token      Steam 快捷方式里的 VELA_* / RP6FG=1
  · 共享内存控制块      /dev/shm/rp6fg-live-*
  · 常驻进程            vela-npu 之类的守护

本模块把这些逐项登记，停用插件时一并清掉；并提供 fg_status() 供界面显示冲突。
"""

import glob
import os
import shutil
import subprocess
from pathlib import Path

HOME = Path(os.path.expanduser("~"))
LAYER_DIR = HOME / ".local/share/vulkan/implicit_layer.d"
LAYER_OFF = HOME / ".local/share/vulkan/implicit_layer.d.disabled"
DROPIN_DIR = HOME / ".config/systemd/user/gamescope-session-plus@steam.service.d"

# 插件文件夹名 -> 该插件会留下的东西
PROVIDERS = {
    "Vela": {
        "label": "Vela（NPU 插帧）",
        "layers": ["VkLayer_VELA_npu*.json"],
        "procs": ["plugins/Vela/main.py"],
        "shm": [],
        "dropins": [],
        "units": [],
    },
    "FrameWing": {
        "label": "FrameWing（Vulkan 插帧）",
        "layers": ["VkLayer_FRAMEWING*.json"],
        "procs": ["framewing", ".framewing"],
        "shm": [],
        "dropins": ["90-framewing.conf"],
        "units": [],
    },
    "LSFG-VK": {
        "label": "LSFG-VK（Vulkan 插帧）",
        "layers": ["VkLayer_LSFG*.json", "lsfg-vk*.json"],
        "procs": ["lsfg-vk"],
        "shm": [],
        "dropins": [],
        "units": [],
    },
    "rp6-framegen": {
        "label": "rp6 FrameGen（硬件块匹配）",
        "layers": ["VkLayer_RP6*.json", "rp6fg*.json"],
        "procs": ["rp6fg"],
        "shm": ["/dev/shm/rp6fg-live-*"],
        "dropins": [],
        "units": [],
    },
}

SYSTEM_GAMESCOPE = "/usr/bin/gamescope"


def _matches(patterns):
    out = []
    for pat in patterns:
        out.extend(glob.glob(str(LAYER_DIR / pat)))
    return sorted(set(out))


def _proc_running(patterns):
    hits = []
    for pat in patterns:
        try:
            r = subprocess.run(["pgrep", "-f", pat], capture_output=True, timeout=5)
            if r.returncode == 0:
                hits.append(pat)
        except (OSError, subprocess.SubprocessError):
            pass
    return hits


def fg_status():
    """谁"装了"、谁"正在生效"、有没有真正的冲突。

    装着 ≠ 生效：Vulkan 隐式层要靠 enable_environment 变量才加载，插件停着时代码不执行；
    所以只有「进程在跑」或「drop-in 真的改了指错」才算生效。
    """
    items, armed = [], 0
    for folder, spec in PROVIDERS.items():
        layers = _matches(spec["layers"])
        dropins = [str(DROPIN_DIR / d) for d in spec["dropins"] if (DROPIN_DIR / d).exists()]
        shm = []
        for pat in spec["shm"]:
            shm.extend(glob.glob(pat))
        procs = _proc_running(spec["procs"])
        # drop-in 是否真的把 gamescope 换走了
        hijack = False
        for d in dropins:
            try:
                if SYSTEM_GAMESCOPE not in Path(d).read_text(encoding="utf-8", errors="replace"):
                    hijack = True
            except OSError:
                pass
        on = bool(procs or shm or hijack)
        armed += 1 if on else 0
        items.append({
            "folder": folder,
            "label": spec["label"],
            "installed": bool(layers or dropins),
            "active": on,
            "hijack": hijack,
            "layers": [os.path.basename(x) for x in layers],
            "dropins": [os.path.basename(x) for x in dropins],
            "shm": [os.path.basename(x) for x in shm],
            "processes": procs,
        })
    installed = sum(1 for i in items if i["installed"])
    return {
        "providers": items,
        "installed": installed,
        "active": armed,
        "conflict": armed > 1,
        "hint": ("%d 个插帧插件正在同时生效，游戏里会互抢 present" % armed) if armed > 1 else "",
    }


def purge(folder):
    """把某个插件留下的插帧痕迹全部失效（不删文件，移到 .disabled 目录）。"""
    spec = PROVIDERS.get(folder)
    if not spec:
        return None
    done = []
    LAYER_OFF.mkdir(parents=True, exist_ok=True)
    for f in _matches(spec["layers"]):
        dst = LAYER_OFF / os.path.basename(f)
        try:
            if dst.exists():
                dst.unlink()
            shutil.move(f, dst)
            done.append("层清单 " + os.path.basename(f))
        except OSError:
            pass
    for d in spec["dropins"]:
        src = DROPIN_DIR / d
        if not src.exists():
            continue
        try:
            # FrameWing 的 drop-in 把整个会话的 gamescope 换成它自己的版本：
            # 停用它之后必须指回系统那一个，否则会话仍跑魔改版。
            txt = src.read_text(encoding="utf-8", errors="replace")
            if "GAMESCOPE_BIN" in txt:
                lines = []
                for ln in txt.splitlines():
                    if ln.strip().startswith("Environment=") and "GAMESCOPE_BIN" in ln:
                        lines.append('# 已停用（插件管理器）：' + ln.strip())
                        lines.append('Environment="GAMESCOPE_BIN=%s"' % SYSTEM_GAMESCOPE)
                    else:
                        lines.append(ln)
                src.write_text("\n".join(lines) + "\n", encoding="utf-8")
                done.append("gamescope 指回系统版")
            else:
                off = LAYER_OFF / d
                if off.exists():
                    off.unlink()
                shutil.move(src, off)
                done.append("drop-in " + d)
        except OSError:
            pass
    for pat in spec["shm"]:
        for f in glob.glob(pat):
            try:
                os.unlink(f)
                done.append("共享内存 " + os.path.basename(f))
            except OSError:
                pass
    for pat in spec["procs"]:
        try:
            subprocess.run(["pkill", "-f", pat], capture_output=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        pass
    return done
