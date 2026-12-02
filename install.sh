#!/bin/sh
# decky-plugin-manager 安装脚本（在掌机上执行）
# 用法：./install.sh            # 安装/更新到 ~/homebrew/plugins/plugin-manager
#       ./install.sh --restart  # 装完自动重启 plugin_loader
set -e

SRC_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
DEST="${DECKY_PLUGINS_DIR:-$HOME/homebrew/plugins}/plugin-manager"

if [ ! -d "$(dirname "$DEST")" ]; then
    echo "找不到 Decky 插件目录：$(dirname "$DEST")" >&2
    echo "（确认 Decky Loader 已安装，或用 DECKY_PLUGINS_DIR 指定）" >&2
    exit 1
fi

mkdir -p "$DEST"
for item in main.py plugin.json package.json dist assets; do
    [ -e "$SRC_DIR/$item" ] || continue
    rm -rf "$DEST/$item"
    cp -r "$SRC_DIR/$item" "$DEST/$item"
done
rm -rf "$DEST/__pycache__"

# 重启后 loader 可能把文件属主改成 root，这里尽量保持当前用户
chown -R "$(id -u):$(id -g)" "$DEST" 2>/dev/null || true

echo "已安装到 $DEST"
python3 - "$DEST" <<'PY'
import json, sys, pathlib
d = pathlib.Path(sys.argv[1])
meta = json.loads((d / "plugin.json").read_text(encoding="utf-8"))
print("插件名：%s   版本：%s" % (meta.get("name"), meta.get("version")))
print("前端 bundle：%s" % ("存在" if (d / "dist" / "index.js").is_file() else "缺失"))
PY

if [ "$1" = "--restart" ]; then
    echo "重启 plugin_loader …"
    if sudo -n true 2>/dev/null; then
        sudo systemctl restart plugin_loader
    else
        sudo systemctl restart plugin_loader
    fi
    sleep 2
    systemctl is-active plugin_loader || true
else
    echo "下一步：sudo systemctl restart plugin_loader"
fi
