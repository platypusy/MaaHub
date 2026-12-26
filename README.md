# MaaHub

一个统一管理游戏自动化脚本的桌面程序，适用于基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) / MaaCore 的项目，例如：

- [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights)：明日方舟
- [M9A](https://github.com/MAA1999/M9A)：重返未来：1999
- [MaaEnd](https://github.com/MaaEnd/MaaEnd)：明日方舟：终末地

在一个窗口里统一启动它们，查看各自的配置和任务，追踪运行进度。当前版本 **v1.3.0**，更新内容见 [CHANGELOG](CHANGELOG.md)。

> MaaHub 不包含任何自动化脚本，也不修改它们的文件。脚本需要从各自的项目单独下载。

![首页](docs/screenshots/home-light.png)

| 应用详情：配置任务与运行记录 | 顺序执行（深色主题） |
|---|---|
| ![详情页](docs/screenshots/detail.png) | ![顺序执行](docs/screenshots/sequence.png) |

## 功能

- **统一启动**：每个程序一张卡片，一键启动或停止，显示运行状态和时长。
- **真实版本与更新检查**：从程序文件、`interface.json` 和运行日志里读取真实版本，并支持通过 Mirror酱 / GitHub Releases 一键只读检查新版本。
- **配置与任务**：直接读取各软件自己的配置文件，列出每套配置或实例里的任务和勾选状态（只读）。
- **运行动态与报错截图**：解析软件日志，实时显示当前正在执行的任务和已完成的任务；自动发现并预览 `debug/on_error` 报错现场截图。
- **顺序执行与定时启动**：把多个程序排成队列，前一个退出后自动启动下一个，并自动识别脚本自动更新重启；支持创建每日/按星期/单次定时计划，到点自动启动顺序队列或自定义应用组合。
- **日志查看**：按级别筛选、搜索，自动刷新。
- **自动识别**：支持多层目录扫描找出 MAA 系程序，自动读取 `interface.json` 元数据并提取图标和主题色。
- **系统托盘与桌面通知**：关闭窗口可最小化到系统托盘后台挂机，并在程序退出或队列完成时发送 Windows 桌面通知。
- 浅色 / 深色 / 跟随系统主题，全中文界面。

## 支持的程序类型

| 类型 | 例子 | 启动参数 | 读取的配置 |
|---|---|---|---|
| MAA 官方界面 | MAA | `--config <配置名>` | `config/gui.new.json` |
| MFAAvalonia | M9A | `[--autostart] -i <实例> [-q]`（兼容旧版 `-c`） | `config/instances/*.json` |
| MXU | MaaEnd | `--autostart -i <实例名> -q` | `config/mxu-*.json` |
| 通用程序 | 任意 exe | 自定义 | — |

## 下载使用

到 [Releases](../../releases/latest) 下载便携版 `MaaHub-v<版本号>-portable.zip`（当前为 [MaaHub-v1.3.0-portable.zip](../../releases/latest/download/MaaHub-v1.3.0-portable.zip)），解压后双击 `MaaHub.exe`，不需要安装。

运行环境：Windows 10 / 11 64 位，需要 [WebView2 运行时](https://developer.microsoft.com/microsoft-edge/webview2/)（Windows 11 自带）。

详细用法见 [使用说明.txt](使用说明.txt)。

## 从源码运行

需要 Windows 和 Python（已在 Python 3.12 上测试）。

```bat
git clone https://github.com/platypusy/MaaHub.git
cd MaaHub
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

**打包成 exe**：双击 `build.bat`。它会自动创建虚拟环境、安装依赖和 PyInstaller，按 `app.py` 中的版本号生成 `dist\MaaHub.exe` 和便携版 `dist\MaaHub-v<版本号>-portable.zip`。

**运行单元测试**：

```bat
.venv\Scripts\python -m unittest discover -s tests -v
```

想了解内部原理、修改功能或支持新的程序类型，请看 [开发说明](docs/开发说明.md)。

## 项目结构

```
app.py           程序入口，用 pywebview 承载界面，向前端提供接口
core.py          后台逻辑：识别程序、启动停止、进程监控（含更新防抖）、顺序执行、日志
integrations.py  读取各软件的版本、配置任务、只读更新检查、报错截图与运行动态解析
tray.py          Windows 原生系统托盘与桌面通知（纯 ctypes，无额外依赖）
web/             界面（原生 HTML / CSS / JS，无框架）
docs/            开发说明与截图
使用说明.txt      随便携版分发的说明
build.bat        一键构建
CHANGELOG.md     更新日志
```

应用列表与设置保存在程序同目录的 `maahub_apps.json`，不会上传到仓库。

## 许可证

[MIT](LICENSE)
