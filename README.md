# decky-plugin-manager · Decky 插件管理器

[![release](https://img.shields.io/github/v/release/wann1216/decky-plugin-manager?label=release)](https://github.com/wann1216/decky-plugin-manager/releases/latest)
[![license](https://img.shields.io/github/license/wann1216/decky-plugin-manager)](LICENSE)

> **仓库地址**：https://github.com/wann1216/decky-plugin-manager  
> 配套项目：[workbuddy-decky](https://github.com/wann1216/workbuddy-decky)

在 Decky Loader 的侧边栏里多出一个「插件管理器」入口：**一行一个插件 + 一个胶囊开关**，
关掉开关就等于把那个插件**彻底停用**（不只是隐藏界面），重要插件黄色标注、停用前二次确认，
还能直接调插件的先后顺序（= 侧边栏顺序）。

面向 SteamOS / ArmadaOS 类游戏模式掌机（实测 AYN Odin 2 Portal · ArmadaOS 7.2.6 · Decky Loader 3.3.1）。

---

## 一、它解决什么问题

Decky Loader **没有原生的「禁用插件」功能**：装了就一直在，插件崩了、占内存、和别的插件打架，
只能删目录，想恢复又得重装。这个插件把「停用/启用」做成开关：

| 操作 | 实际做的事 |
|---|---|
| 关掉开关 | `plugin.json` → `plugin.json.disabled`，再延迟 2 秒重启 `plugin_loader` |
| 打开开关 | `plugin.json.disabled` → `plugin.json`，同样重启加载器 |
| 调整顺序 | 写 `~/homebrew/settings/loader.json` 的 `pluginOrder`（= 侧边栏顺序） |

因为 loader 只在启动时扫描 `plugin.json`、而且没有热卸载，所以「彻底停用」必然伴随一次重启
（约 2 秒，面板会闪一下回来）。重启用 `systemd-run --on-active=2` 拉起，脱离插件自身进程树，
避免重启把还没返回的调用一起杀掉。

---

## 二、界面

- **一行一个插件**：左侧名称（+ 黄色 `★ 特别重要` 徽章）与功能介绍，右侧只有一个胶囊开关。
- **开关没有外框**：去掉按钮盒子，只留 36×20 的胶囊本身，剩余宽度全部给名称和介绍（介绍最多两行，超出省略）。
- **点行 = 选中**：底部「插件介绍」卡片显示完整说明、版本、作者、启用状态。
- **特别重要插件**（WorkBuddy / Armada Control / DeckyClash）名字显示黄色，关它的开关时开关位置变成
  `确认停用 / 取消` 两个按钮，必须再点一次。
- **列表不含插件管理器自己**：避免「一键把自己关掉、然后没有任何界面能把它打开」的死局；
  排序保存时它保持原有侧边栏位置，不会被挤到末尾。
- **排序模式**：点「排序模式」→ 每行右侧变成 `↑`/`↓` → 点「保存排序」写入 `pluginOrder`。

样式效果见 [`docs/plugin-manager-preview.html`](docs/plugin-manager-preview.html)
（原生 Decky 插件库的样子见 [`docs/decky-plugin-library.html`](docs/decky-plugin-library.html)，是本插件的设计参照）。

---

## 三、安装

### 方式 0：下载 Release 包（最省事）

[v1.0.1 Release](https://github.com/wann1216/decky-plugin-manager/releases/tag/v1.0.1) → 下载 `plugin-manager-v1.0.1.zip`（26 KB）

```sh
unzip plugin-manager-v1.0.1.zip -d ~/homebrew/plugins/plugin-manager
sudo systemctl restart plugin_loader
```

zip 里是插件根目录的内容（`main.py` / `dist/` / `plugin.json` / `package.json` / `assets/`），
解到 `plugin-manager` 目录下即可。**先确认 `plugin.json` 里有 `"flags": ["root"]`**——
没有它开关会全部静默失败（见 §五 第 8 条）。

### 方式 A：直接拷目录（推荐）

```sh
# 在掌机上
git clone https://github.com/wann1216/decky-plugin-manager.git /tmp/dpm
mkdir -p ~/homebrew/plugins/plugin-manager
cp -r /tmp/dpm/{main.py,plugin.json,package.json,dist,assets} ~/homebrew/plugins/plugin-manager/
chown -R "$(id -u):$(id -g)" ~/homebrew/plugins/plugin-manager
sudo systemctl restart plugin_loader
```

或者用仓库自带的脚本（在掌机上执行，仓库目录下）：

```sh
./install.sh          # 装到 ~/homebrew/plugins/plugin-manager 并重启加载器
```

### 方式 B：从另一台机器推过去

```sh
tar czf - main.py plugin.json package.json dist assets \
  | ssh <user>@<掌机IP> 'mkdir -p ~/homebrew/plugins/plugin-manager && tar xzf - -C ~/homebrew/plugins/plugin-manager'
ssh <user>@<掌机IP> 'echo <密码> | sudo -S -p "" systemctl restart plugin_loader'
```

装好后 Decky 侧边栏（QAM → 插件图标）里会出现**插件管理器**，图标是斜 45° 的 FaPlug 插头。

### 卸载

```sh
rm -rf ~/homebrew/plugins/plugin-manager && sudo systemctl restart plugin_loader
```

---

## 四、仓库结构

```
main.py                  # 后端：枚举插件 / 停用启用 / 写排序
dist/index.js            # 前端：面板 UI（Decky 前端包已内置 React 等，不需要 node_modules）
plugin.json              # Decky 插件清单（name = 「插件管理器」）
package.json
assets/icon.png|icon.svg  # 侧边栏图标（白色斜 45° 插头）
docs/*.html               # 效果预览
install.sh                # 掌机端一键安装
```

后端只用标准库，**没有第三方依赖**；前端是单文件 bundle，不需要在掌机上跑 `npm build`。

### 后端接口（`class Plugin` 的 async 方法 = 前端 `callable` 名）

| 方法 | 参数 | 返回 |
|---|---|---|
| `plugins_list` | — | `{ok, items:[{id,name,version,author,enabled,important,desc}]}` |
| `plugin_toggle` | `folder, enable` | `{ok, id, enabled, restarting}` |
| `plugin_reorder` | `order:[id…]` | `{ok, order:[name…], restarting}` |

`items` 已按 `loader.json` 的 `pluginOrder` 排序，未登记的新插件排在后面。

---

## 五、实现要点（踩过的坑）

1. **插件目录定位**：`plugin_loader` 以 root 运行，`~` 会指向 `/root`。按
   `$UNPRIVILEGED_PATH/plugins` → `/var/home/<user>/homebrew/plugins` → `~/homebrew/plugins` 三级兜底。
2. **停用必须重启**：只改文件名不会立刻生效（loader 启动时才扫描，也没有热卸载接口）。
3. **重启不能自杀**：插件自己在 loader 进程里，直接 `systemctl restart plugin_loader` 会把未返回的
   RPC 一起杀掉 → 用 `systemd-run --collect --on-active=2` 延迟到独立 unit 里执行。
4. **排序会被写回冲掉**：loader 退出时会把内存里的 `pluginOrder` 写回文件，所以必须在
   「stop → 写 → start」的窗口内改，同样通过 `systemd-run` 延迟执行。
5. **隐藏自己不能破坏排序**：`plugin_reorder` 收到的清单里没有插件管理器，兜底补全时按
   `loader.json` 里的原 index 插回，而不是追加到末尾。
6. **禁用按钮别被焦点样式刷白**：Decky 的 `.gpfocus` 会强制改背景，自定义禁用/无框样式必须带
   `!important` 同优先级覆盖（见 `dist/index.js` 的 `WB_CSS`）。
7. **`plugin.json` 的 `name` 必须与 `manifest.name` 一致**：loader 按 `name` 路由 callable 与面板，
   两者不同会出现「插件在但面板空白 / 调不到后端」。
8. **必须声明 `"flags": ["root"]`**：Decky 只给带 `root` 标志的插件跑 root 进程，其余跑在非特权用户下。
   本插件要改名 root 属主的 `plugin.json`，没有这个标志时**所有开关都会静默失败**
   （`Permission denied: .../plugin.json -> .../plugin.json.disabled`，界面无任何提示）。
   判断方法：`ps -ef | grep main.py` 看本插件进程的属主是不是 `root`。

---

## 六、已知限制

- 停用/启用、保存排序都会重启一次 `plugin_loader`（约 2 秒），期间面板会短暂断开，属正常现象。
- 「特别重要」名单写死在 `main.py` 的 `PM_IMPORTANT`（`workbuddy` / `armada-control` / `DeckyClash` / 本插件），
  想加自己的插件改这个 dict 即可。
- 插件介绍文案在 `PM_DESC` 里维护，未登记的插件回落到 `plugin.json` 的 `publish.description`。
- 不支持「只停用某个插件的部分功能」——这是插件自身的事，本插件只做整插件开关。

---

## 七、许可

MIT。插件图标使用 Font Awesome Free 的 `plug` 路径（CC BY 4.0），已按 45° 旋转。
