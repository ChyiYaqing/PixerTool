# PixerTool

[English](README.md) | 中文

无需已下架的手机 App，直接从 macOS 或 Linux 驱动 **G+ Pixer** 7.8 英寸电子墨水相框。

PixerTool 基于最后发布的官方 APK 还原了相框的本地 TCP 上传协议，并围绕它构建了一套零强制第三方依赖的 Python 3.9+ 工具集：逐字节兼容的命令行上传器、支持不闪屏局部刷新的 MCU 固件补丁器、自带结构化排版渲染与本地 PNG 模拟器的 Python SDK、面向 AI Agent 的 MCP Server、局域网手机传图网页、交互式墨水屏看板应用，以及面向常开小主机的定时信息卡片脚本。

```bash
python3 pixer_upload.py photo.jpg
```

<p align="center">
  <img src="misc/images/pixer-hello.jpg" width="620"
       alt="一台 G+ Pixer 电子墨水相框正在显示由 PixerTool 上传的图片">
</p>

## 目录

- [设备与协议](#设备与协议)
- [环境要求与安装](#环境要求与安装)
- [命令行上传](#命令行上传)
- [不闪屏与局部刷新](#不闪屏与局部刷新)
- [Python SDK](#python-sdk)
- [AI Agent 接入（MCP Server）](#ai-agent-接入mcp-server)
- [Pixer 社区应用中心（Pixer Hub）](#pixer-社区应用中心pixer-hub)
- [手机传图网页与交互式看板应用](#手机传图网页与交互式看板应用)
- [实时演示与常开定时卡片](#实时演示与常开定时卡片)
- [仓库结构](#仓库结构)
- [测试、故障排查与恢复](#测试故障排查与恢复)
- [范围、法律声明与许可证](#范围法律声明与许可证)

## 设备与协议

| 规格 | 参数 |
| --- | --- |
| 型号 | G+ Pixer（`com.gigazone.main.pixer`，App 名「Pixer!」） |
| 屏幕 | 7.8 英寸，1872 × 1404，16 级灰度 |
| Wi-Fi | 802.11 b/g/n，1T1R |
| 电池 | 锂电池 8000 mAh |
| 发售地区 | 中国大陆 / 美国 / 日本 / 俄罗斯 / 中国台湾 |

热点直连模式下，相框在 `192.168.1.1:6000` 上监听明文 TCP。整张画面为 1,314,144 字节（1872 × 1404 或 1404 × 1872，每字节按低半字节优先打包两个 4-bit 灰度像素），前后附带简短 ASCII 帧头帧尾：

```text
#file#000801314144imagebin<1314144 bytes>#MOVE#d
```

在相框实测约 0.3 MB/s 的单流 Wi-Fi 速率下，单次整屏上传约需 4 秒，随后 `pixer_upload.py` 会等待最多 180 秒以接收相框刷屏后的完成回执（`#end1#`）。默认情况下，`pixer_upload.py` 逐字节复刻原版 App 的处理流程：整数版 Rec. 601 灰度转换、除数为 17 的单行误差扩散抖动，以及 Java 风格的向零截断整数除法。完整线缆协议与固件分析见 [PROTOCOL.md](PROTOCOL.md)。

## 环境要求与安装

- **Python 3.9 及以上版本**，无强制第三方包依赖。
- **`PATH` 中可用的 `ffmpeg` 和 `ffprobe`**，用于图片解码与缩放（macOS 可执行 `brew install ffmpeg`；解码 HEIC/HEIF 照片需要带 HEVC 支持的 `ffmpeg` 7.1+）。
- **可选依赖 `Pillow>=10.1`**，用于 `pixer.draw` 演示程序以及 `pixer.render` 的中英文 TrueType 字体排版。未安装 Pillow 时，`pixer.render` 与 `pixer.mcp` 会自动回退到内置零依赖 4-bit ASCII 点阵渲染器。

克隆仓库直接运行：

```bash
git clone https://github.com/ChyiYaqing/PixerTool.git
cd PixerTool
python3 pixer_upload.py --probe
```

或者作为 Python 包安装（同时注册 `pixer` 包及 `pixer-upload`、`pixer-firmware`、`pixer-web`、`pixer-mcp` 四个命令行入口）：

```bash
# 零依赖核心包 + MCP Server
pip install git+https://github.com/ChyiYaqing/PixerTool

# 附带 Pillow，启用 pixer.draw 与中英文 TrueType 排版
pip install "pixertool[draw] @ git+https://github.com/ChyiYaqing/PixerTool"
```

## 命令行上传

短按一次相框电源键唤醒设备，连上相框热点（例如 `Pixer 0939`）或确保处于同一局域网后，先测试连通性再上传：

```bash
python3 pixer_upload.py --probe
python3 pixer_upload.py photo.jpg --dry-run --output-bin photo.imagebin
python3 pixer_upload.py photo.jpg
```

![PixerTool 上传图片演示](misc/images/upload-demo.gif)

### 抖动算法

| `--dither` | 特点 |
| --- | --- |
| `app` | 逐字节复刻原版 App 的灰度与抖动输出（默认）。 |
| `floyd-steinberg` | 二维误差扩散，适合照片，渐变最平滑。 |
| `atkinson` | 舍弃四分之一误差，大面积色块更干净、对比度更高。 |
| `bayer` | 固定 4 × 4 有序抖动图案，兼顾中间灰度与严格局部刷新。 |
| `none` | 直接量化到最近灰度级，最适合文字与线条画。 |

可以用 `misc/make_test_card.py` 生成包含 16 级灰度、平滑渐变与黑白条纹的测试卡：

```bash
python3 misc/make_test_card.py card.pgm
python3 pixer_upload.py card.pgm --dither atkinson
```

### 配网、局域网发现与状态查询

连接相框热点后，为其配置 2.4 GHz WPA2 局域网 Wi-Fi：

```bash
python3 pixer_upload.py --setup-wifi "MyNetwork"
```

扫描本机 `/24` 网段（或指定不超过 1,024 个主机的 CIDR 网段）内已唤醒的相框，并读取电量与固件版本（完全只读）：

```bash
python3 pixer_upload.py --discover
python3 pixer_upload.py --discover 10.1.0.0/22
python3 pixer_upload.py --status --host 10.1.7.102
```

### `pixer_upload.py` 常用参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--orientation {auto,landscape,portrait}` | `auto` | 为 `auto` 时按原图宽高比自动选择横屏或竖屏。 |
| `--fit {cover,contain}` | `cover` | `cover` 裁剪铺满屏幕，`contain` 留白完整显示原图。 |
| `--dither {app,floyd-steinberg,atkinson,none,bayer}` | `app` | 16 级灰度量化与抖动算法。 |
| `--host` / `--port` | `192.168.1.1` / `6000` | 相框地址与 TCP 端口。 |
| `--waveform {0-9}` | `d` | 使用指定显示波形重画且不填白（需要补丁固件；默认值 `d` 为原厂白底重画）。 |
| `--region X,Y,W,H` | 关闭 | 只上传局部矩形，会自动扩展对齐到 16 像素列且至少 5 个完整 1 KiB 数据块。需要局部刷新补丁固件，且请务必搭配 `--waveform 0-9`（否则默认 `d` 会先将整屏填白）。 |
| `--output-bin PATH` | 未设置 | 将打包后的 4-bit 数据写入文件。 |
| `--dry-run` | 关闭 | 仅做转换，不建立网络连接。 |
| `--min-battery PERCENT` | 关闭 | 上传前检查电量，低于阈值则中止上传。 |
| `--probe` | 关闭 | 仅探测端口连通性后退出。 |
| `--status` | 关闭 | 查询电量及 BLE、显示控制器、MCU 固件版本后退出。 |
| `--discover [NETWORK]` | 关闭 | 扫描指定网段（默认本机 `/24`）上的 Pixer 相框后退出。 |
| `--setup-wifi SSID` | 关闭 | 通过相框热点为相框配置 WPA2 网络。 |
| `--sleep MINUTES` | 关闭 | 让相框关机 `MINUTES` 分钟（最多 2184），到点自动开机并重新连上 Wi-Fi；在此之前无法通过网络唤醒。需要补丁固件 `PXV`。 |

每次整屏上传成功后，工具都会把实际显示的 16 级灰度图保存在 `~/.cache/pixer/shown.png`（`--region` 局部上传会清除该文件，因为屏幕其余区域状态未知），并通过 `/tmp` 下的共享锁文件串行化本机并发上传。

## 不闪屏与局部刷新

原厂固件每次上传都会先把整屏填白并闪屏重画。`pixer_firmware.py` 可对 Pixer! 3.06.2 原版主控固件（`res/raw/pixer.bin`，强制校验 SHA-256 完全匹配）打补丁，解锁显示波形选择（`0`-`9`）、保持显示控制器通电，以及无闪屏局部矩形刷新；安装或还原固件要求相框电量不低于 30%（`MIN_BATTERY = 30`）：

```bash
python3 pixer_firmware.py path/to/pixer.bin --install --host 10.1.7.102 --slot 3
```

请始终写入当前未运行的 MCU 槽位（仅由原版 App 更新过的设备填 `3`）。本工具写入的镜像会在 `mcuVersion` 中报告自身槽位（`GBT_170206-1_PXV2` 或 `GBT_170206-1_PXV3`；更早的版本为 `PXU`、`PXT`），之后再刷写可省略 `--slot`，自动写入另一个槽位。它还会拒绝长度读成不足 16 KiB 的固件上传（TCP 把路径或长度拆开时就会这样）；重启后、还没收到整屏图片时收到的矩形上传，会回复 `#end0#`，SDK 和 HAL 会随即补发整屏。从 `PXV` 起，中途有另一台电脑推过图时也会这样补发。补丁同时修复了相框或路由器重启后局域网上传失效，无需恢复出厂；并去掉了原厂固件在家庭网络下开机 5 分钟自动关机的行为（已在 7.8 寸相框上验证）。此后相框会一直开着，适合 USB 供电。原厂固件若重启后 6000 端口立即断开连接，请按住电源键 15 秒恢复出厂进入热点模式，再重新执行 `--setup-wifi`。使用 `--restore --slot N` 可刷回原厂固件。

升级补丁固件后，使用 `--waveform 3` 可不闪屏重画，配合 `--region X,Y,W,H` 可仅刷新局部矩形：

```bash
python3 pixer_upload.py card.png --host 10.1.7.102 --waveform 3
python3 pixer_upload.py card.png --host 10.1.7.102 --waveform 3 --region 1400,40,400,120
```

在 7.8 寸相框启用补丁 G（保持显示控制器通电）后实测：36 KB 局部时钟秒数刷新仅需 0.7 至 0.9 秒且不闪屏。保持显示控制器通电会增加功耗，适合长插 USB 电源使用。技术细节见 [PROTOCOL.md](PROTOCOL.md#display-refresh)。

## Python SDK

`pixer` 包用于在 Python 应用中直接驱动相框，并自动只发送变化部分。

### 智能差异刷新与设备管理（`pixer`）

`Pixer.show()` 会在共享帧锁内将新画面与 `~/.cache/pixer/shown.png` 比较，自动选择开销最小的更新方式：画面未变时不发送（`none`）；在 `firmware="partial"` 上局部改动自动发送硬件对齐的局部矩形（`region`，波形 `"3"`）；首次绘制、变化超过半屏或到达残影清理阈值（默认 `full_after=1800` 秒，可选 `full_every`）时整屏单闪重画（`full`，波形 `"2"`）。传入 `clean=True` 执行原厂白底重画，在 `partial`/`waveform` 固件上传入 `flash=False` 可强制全程不闪屏。

`show()`、`send()` 和 `preview()` 统一支持文件路径、PIL 兼容图像对象（尺寸须为 1872 × 1404 或 1404 × 1872；`fit` 与 `orientation` 仅作用于文件路径与编码图片字节）、`RenderResult`、原始 4-bit 帧缓冲（`FRAME_BYTES` = 1,314,144 字节）以及内存中的 PNG、JPEG、HEIF 字节流。

```python
from pixer import CardSpec, Pixer, render_card

# 自动扫描本机 /24 网段内唯一的相框（读取 PIXER_* 环境变量请使用 Pixer.from_env()）
frame = Pixer.connect(firmware="partial", min_battery=20)
info = frame.info()  # FrameInfo(连通性、电量、固件版本与本地刷新计数)

# 直接渲染并推送结构化卡片与看板（后续小改动自动走局部不闪屏刷新）
frame.show_card(
    "构建 #42",
    body="main 分支全部检查通过。",
    badge="PASS",
    items=["单元测试：123 项通过", "MCP 服务已就绪"],
    progress=1.0,
    footer="PixerTool",
)
battery_text = f"{info.battery}%" if info.battery is not None else "N/A"
frame.show_dashboard(
    "早间状态",
    sections=[
        {"title": "电量", "value": battery_text, "detail": info.mcu_firmware or ""},
        {"title": "待办", "items": ["审查 PR #42", "同步相框"]},
    ],
)

# 不连接硬件离线预演刷新计划并导出预览 PNG
rendered = render_card(CardSpec(title="Preview", body="Offline check"))
preview = frame.preview(rendered)
print(preview.update)
rendered.save_png("preview.png")
```

核心 SDK 接口一览：

| 符号 | 用途 |
| --- | --- |
| `Pixer(host, port=6000, *, firmware, dither="none", lock_wait=300.0, full_after=1800.0, full_every=None, min_battery=None)` | 核心硬件客户端。 |
| `Pixer.from_env(...)` / `Pixer.connect(host=None, ...)` | 从 `PIXER_*` 环境变量构造客户端，或自动扫描局域网中唯一相框。 |
| `frame.show(image, *, clean=False, flash=True, fit="cover", orientation="auto")` | 智能差异上传，返回 `Update(kind, region, waveform, sent)`。 |
| `frame.show_regions(image, *, clean=False, flash=True, fit="cover", orientation="auto")` | 在 `partial` 固件上分块发送分散的改动，按发送顺序返回 `Update` 元组。每块至少 5 KiB，单独等待确认。画面未变时返回一条 `none`。Hub 的 `run` 和 `cron` 可加 `--multi-region` 启用。 |
| `frame.show_text(...)` / `show_card(...)` / `show_dashboard(...)` | 渲染并展示 1872 × 1404 的文本、卡片或 1 至 6 分区看板。 |
| `frame.send(image, *, waveform, region=None, fit="cover", orientation="auto")` / `frame.clear()` | 指定波形/区域直发，或执行原厂整屏刷白。 |
| `frame.preview(image, *, clean=False, flash=True, ...)` / `frame.shown_png()` / `frame.info()` | 离线预演 `PreviewResult`、导出当前屏幕 PNG 字节，以及获取强类型 `FrameInfo`。 |
| `frame.ping()` / `frame.battery()` / `frame.status()` / `frame.install_firmware(stock, *, slot=None, restore=False)` | 连通性探测、电量查询、原始状态字典与 MCU 固件安装/还原。 |
| `pixer.discover(...)` / `pixer.setup_wifi(...)` / `pixer.patch_firmware(...)` / `pixer.encode_image(...)` / `pixer.plan(...)` / `pixer.changed_box(...)` | 模块级发现、配网、打补丁、图像编码与差异规划函数。 |

### 布局渲染、绘图辅助与 HAL

- **`pixer.render`**：纯函数布局渲染器 `render_text(TextSpec)`、`render_card(CardSpec)` 与 `render_dashboard(DashboardSpec)`，返回带 `.to_png()` 和 `.save_png()` 的 `RenderResult(packed, width, height, backend, has_non_ascii)`。安装 Pillow 时自动使用 `backend="pillow"` 渲染中英文 TrueType 字体，未安装时回退到零依赖 4-bit ASCII 点阵后端（`backend="bitmap"`）。
- **`pixer.draw`**（可选 `Pillow>=10.1`）：提供 `canvas()`、`font(size, path=None)`（自动查找 macOS 与树莓派中文字体）、`wrap(text, font, width, max_lines=None)` 与 `clip(text, font, width)`。
- **`pixer.hal`**：硬件无关的 `DisplayRenderer` 抽象层（`Init`、`Close`、`Width`、`Height`、`FlushFull`、`FlushPartial`），提供真实硬件适配器 `PixerRenderer`、零依赖本地 PNG 帧缓冲模拟器 `SimRenderer` 与 `frame_to_png()`。

## AI Agent 接入（MCP Server）

`pixer.mcp` 提供零第三方依赖的 [Model Context Protocol](https://modelcontextprotocol.io) 服务（安装后执行 `pixer-mcp`，或在源码目录运行 `python3 -m pixer.mcp`）。服务实现 JSON-RPC 2.0 协议（支持 `2025-03-26` 与 `2024-11-05`，含批量数组请求），默认通过 `stdio` 通信并支持可选 `http` 模式；既可驱动物理相框（`HardwareBackend`），也可通过 `--sim-dir` 运行本地 PNG 模拟器（`SimBackend`），两端共享同一套 `_plan_for_shown` 局部刷新与残影清理规划逻辑。

刷写固件（`install_firmware`）与配网（`setup_wifi`）等高风险硬件操作仅保留在 Python SDK 和命令行中，不对外暴露为 MCP 工具。

### 在 Claude Code 中接入

```bash
# 连接真实相框
claude mcp add pixer -e PIXER_HOST=10.1.7.102 -e PIXER_FIRMWARE=partial -e PIXER_MIN_BATTERY=20 -- python3 -m pixer.mcp

# 无硬件时连接本地 PNG 模拟器
claude mcp add pixer-sim -- python3 -m pixer.mcp --sim-dir /tmp/pixer-sim
```

### 在 Claude Desktop、Cursor 或 Antigravity 中接入

以下示例假设已通过 `pip install` 安装 `pixertool`。若直接从源码目录运行而不安装，请在 `"env"` 中添加 `"PYTHONPATH": "/path/to/PixerTool"`（或将工作目录 `"cwd"` 设为仓库根目录），并使用 `"command": "python3"`、`"args": ["-m", "pixer.mcp"]`。

连接真实相框：

```json
{
  "mcpServers": {
    "pixer": {
      "command": "pixer-mcp",
      "env": {
        "PIXER_HOST": "10.1.7.102",
        "PIXER_FIRMWARE": "partial",
        "PIXER_MIN_BATTERY": "20"
      }
    }
  }
}
```

无硬件时使用本地 PNG 模拟器目录：

```json
{
  "mcpServers": {
    "pixer-sim": {
      "command": "python3",
      "args": ["-m", "pixer.mcp", "--sim-dir", "/tmp/pixer-sim"]
    }
  }
}
```

### 以 HTTP 模式运行

```bash
# 仅本机回环访问（默认）
python3 -m pixer.mcp --host 10.1.7.102 --transport http --http-host 127.0.0.1 --http-port 8765

# 局域网访问（必须配置纯 ASCII Bearer 令牌与允许访问的主机名）
python3 -m pixer.mcp --host 10.1.7.102 --transport http \
  --http-host 0.0.0.0 --http-port 8765 \
  --http-token "replace-with-ascii-secret" \
  --http-allowed-hosts "10.1.7.50,raspberrypi.local"
```

HTTP 模式暴露 `GET /health` 与 `POST /mcp`（配置令牌时先执行 Bearer 鉴权，未认证请求返回 `401`，鉴权通过后的非 `POST` 请求返回 `405` 及 `Allow: POST`）。服务端会在读取请求体之前校验 `Host`、`Origin`、Bearer 鉴权（若已配置）与 `Content-Type: application/json`，并设置 30 秒连接超时。将 `--http-host` 绑定到非回环地址时，必须通过 `--http-token` 或 `PIXER_MCP_TOKEN` 配置纯 ASCII 令牌（请求 `/mcp` 需携带 `Authorization: Bearer <token>`）。由于图片工具可读取本机图片路径，请仅向可信调用方开放 `--transport http`。

### MCP 启动参数与环境变量

| 参数 | 环境变量 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--host` | `PIXER_HOST` | 未设置 | 默认相框 IP 或主机名；使用 `--sim-dir`、`pixer_discover` 或调用时传 `host` 可省略。 |
| `--port` | `PIXER_PORT` | `6000` | 默认相框 TCP 端口。 |
| `--firmware` | `PIXER_FIRMWARE` | `partial` | 目标固件模式（`stock`、`waveform`、`partial`）。 |
| `--dither` | `PIXER_DITHER` | `none` | 默认灰度量化与抖动算法。 |
| `--min-battery` | `PIXER_MIN_BATTERY` | 未设置 | 电量低于该百分比时拒绝刷新。 |
| `--lock-wait` | `PIXER_LOCK_WAIT` | `30` | 等待帧锁的秒数，超时返回 `FrameBusy`。 |
| `--sim-dir` | `PIXER_SIM_DIR` | 未设置 | 本地 PNG 模拟器输出目录，不连接真实硬件。 |
| `--transport` | — | `stdio` | 传输方式（`stdio` 或 `http`）。 |
| `--http-host` / `--http-port` | — | `127.0.0.1` / `8765` | HTTP 模式监听地址与端口。 |
| `--http-token` | `PIXER_MCP_TOKEN` | 未设置 | `/mcp` 鉴权 Bearer 令牌（非回环绑定时必填，请使用 ASCII 字符）。 |
| `--http-allowed-hosts` | `PIXER_MCP_ALLOWED_HOSTS` | 回环地址与监听 IP | 逗号分隔的额外允许 `Host` 与 `Origin` 主机名。 |

### MCP 工具、资源与提示词

| 工具名 | 功能说明 |
| --- | --- |
| `pixer_discover` | 扫描指定 CIDR 网段（默认本机 `/24`）上开放 6000 端口的 Pixer 相框。 |
| `pixer_status` | 返回连通性、电量、固件版本、`pillow_available` 与本地刷新计数。 |
| `pixer_get_screen` | 读取当前屏幕元信息与可选内联 PNG 图像（`include_image`，默认 `true`）。 |
| `pixer_show_text` | 渲染并展示排版文本（`title`、`subtitle`、`body`、`footer`、`align`、`font_size`、`invert`、`clean`、`dry_run`）。 |
| `pixer_show_card` | 渲染并展示带边框卡片（`title`、`badge`、`body`、`items`、`progress`、`footer`、`invert`、`clean`、`dry_run`）。 |
| `pixer_show_dashboard` | 渲染并展示 1 至 6 分区的指标与列表看板（`title`、`subtitle`、`sections`、`footer`、`invert`、`clean`、`dry_run`）。 |
| `pixer_show_image` | 通过 `path` 或 `image_base64` 发送图片，支持 `fit`、`orientation`、`dither`、`clean` 与 `dry_run`。 |
| `pixer_send_region` | 按指定波形（`0`-`9` 或 `d`）发送整图或 `{x, y, width, height}` 局部矩形。 |
| `pixer_clear` | 使用原厂重画将整屏刷白并清除残影。 |
| `pixer_plan_update` | 预演 `path`、`image_base64` 或 `text` 的差异更新计划并返回可选预览 PNG，不修改屏幕。 |

- **Resources（3）**：`pixer://device/info`（`application/json`）、`pixer://device/capabilities`（`application/json`）、`pixer://screen/current`（`image/png`）。
- **Prompts（3）**：`pixer_briefing`、`pixer_notification`、`pixer_display_note`。

## Pixer 社区应用中心（Pixer Hub）

[在 PixerHub 浏览社区应用](https://chyiyaqing.github.io/PixerTool/)。

`pixer.hub`（`pixer-hub` 或 `python3 -m pixer.hub`）是一套零后端、Git 原生的社区应用注册表与静态画廊：开发者可以基于 `pixer` SDK 构建应用并通过 PR 分享，其他相框用户可以直接浏览、零代码执行预览、哈希校验下载并运行。

### 浏览、安全预览、安装与运行

```bash
# 查看社区应用列表与详情
python3 -m pixer.hub list
python3 -m pixer.hub info pixel-garden

# 零代码执行预览：仅下载 CI 预渲染 PNG 并校验 SHA-256
python3 -m pixer.hub preview pixel-garden -o preview.png
python3 -m pixer.hub preview pixel-garden --host 10.1.7.102 --firmware partial

# 下载、校验 ZIP 与单文件 SHA-256 并运行（首次运行提示按哈希锁定授权）
python3 -m pixer.hub install pixel-garden
python3 -m pixer.hub run pixel-garden --sim-dir ./sim_output
python3 -m pixer.hub run pixel-garden --host 10.1.7.102 --firmware partial
```

社区应用只需实现纯函数 `render(ctx)` 并返回 `RenderResult` 或 4-bit 帧数据，无法直接访问 `Pixer` 对象或相框地址。每次执行前，`pixer-hub run` 会重新校验已安装目录内全部文件的 SHA-256 完整性并应用 `--set key=value` 配置覆盖，在隔离的 Python（`-I`）子进程中运行应用并清理环境变量，校验输出的 `1,314,144` 字节画面后再统一交由 `Pixer.show()` 或 `SimRenderer` 输出。信任授权按 `(id, zip_sha256)` 持久化在 `~/.config/pixer/hub/trust.json`；定时任务可传入 `--trust-sha256 <sha256>` 或用 `pixer-hub cron <id>` 生成 crontab 行。

### 创建并投稿你的应用

```bash
python3 -m pixer.hub new my-app --author your-github-handle
python3 -m pixer.hub check hub/apps/my-app --out-png /tmp/my-app.png
python3 -m pixer.hub build --apps-dir hub/apps --out-dir hub/site --template-dir hub/template
```

将应用目录 `hub/apps/<id>/` 通过 Pull Request 提交即可（详见 [hub/CONTRIBUTING.md](hub/CONTRIBUTING.md)）。`.github/workflows/hub-check.yml` 会在 Python 3.9 与 3.13 下校验清单、拦截软链与危险路径、执行 AST 风险提示扫描、在无 Pillow 环境下验证零依赖应用，并通过双次渲染比对确保离线预览完全确定；合入 `main` 后，`.github/workflows/hub-pages.yml` 按权限隔离阶段（`pack`、零权限 `render-previews`、`assemble`、`deploy`）构建并将静态画廊（`hub/site/`）发布到 GitHub Pages。

## 手机传图网页与交互式看板应用

### 手机传图网页（`pixer_web.py`）

`pixer_web.py` 在局域网内提供一个轻量传图网页，手机浏览器打开即可直接向相框发送最大 50 MB 的 JPEG、PNG、HEIC/HEIF 照片，并通过 `/shown.png` 查看当前屏幕画面：

```bash
python3 pixer_web.py --host 10.1.7.102 --web-port 8000 --min-battery 20
```

省略 `--host` 时会自动扫描本机 `/24` 寻找唯一一台相框。网页上传与 `pixer_upload.py`、Python SDK 共用 `/tmp` 下的帧锁文件，避免并发冲突；请仅在可信局域网内运行。

### 交互式墨水屏看板应用（`cmd/pixer_app.py`）

`cmd/pixer_app.py` 是基于 `pixer.hal.DisplayRenderer` 与 `internal/` 构建的零依赖模块化墨水屏应用，内置 Dashboard / Schedule / Status 多页切换、终端按键控制、带实时 PNG 预览的网页遥控器，以及基于 Open-Meteo 的实时城市天气：

```bash
# 离线运行本地 PNG 模拟器
python3 cmd/pixer_app.py --sim --sim-output ./sim_output

# 连接真实相框，显示杭州天气和室内读数。将 openiot.local 换成传感器地址
python3 cmd/pixer_app.py --discover --probe --min-battery 15 --live \
  --local-data --city Hangzhou --sensor-host openiot.local \
  --page-interval 60 --web-port 8080
```

`--live` 默认按 Dashboard → Schedule → Status → Dashboard 循环，每次整屏切页完成后停留 60 秒。用 `--page-interval 120` 改为每页 2 分钟，设为 `0` 可关闭轮播。通过键盘或网页手动切页后重新计时。数据采集周期由 `--poll-interval` 单独控制，默认 60 秒。

`--sensor-host` 接受大金 G2（OpenIoT）的 `.local` 主机名或内网 IPv4 地址，自动启用 `--local-data`。Status 页显示室内 CO₂、温度、相对湿度、PM2.5、PM10 和 TVOC。缺测项显示 `--`，下次同步自动重试。不接传感器时省略此参数即可。

使用 `--no-live-weather` 可关闭在线天气查询，使用 `--overlay-json` 可注入自定义标题与待办，使用 `--full-refresh-after` 可按周期强制整屏清残影。

## 实时演示与常开定时卡片

### 实时演示程序（`examples/`）

基于 `pixer.draw` 的演示需要 `Pillow>=10.1` 与中文字体（树莓派可安装 `fonts-noto-cjk`），多数支持 `--preview out.png` 本地预览首帧。

| 脚本 | 说明 |
| --- | --- |
| `examples/clock.py` | 大字号时钟，按分钟局部刷新，加 `--seconds` 可按秒刷新。 |
| `examples/dashboard.py` + `examples/notify.py` | 时钟与最新消息通知栏；可在任意终端用 `python3 examples/notify.py "标题" "正文"` 推送通知。 |
| `examples/progress.py` | 分步增长的进度条，演示局部矩形更新。 |
| `examples/radar.py` | 基于 adsb.fi 公开 ADS-B 数据的实时航班雷达（默认成田机场），每次仅局部刷新约 10 KB 矩形（补丁固件约 0.7 秒）。 |
| `examples/claude_sessions.py` | 实时监控本机 Claude Code 会话状态、提示词、工具调用与回复。 |
| `examples/agent_board.py` | 汇总本机 Claude Code、Antigravity 与 Codex 会话的多 Agent 看板，支持不闪屏更新与 token 统计。 |
| `examples/celestial.py` | 离线天文星历与 3D 月相仪（二十四节气、亮星、太阳高度曲线、七日月相），结合 `firmware="partial"` 与 `--dither bayer` 局部刷新分钟而不破坏月面灰阶。 |
| `examples/hal_sim_demo.py` | 零依赖 `SimRenderer` HAL 闭环演示，输出可校验的 `frame_001_full.png` 与 `frame_002_partial.png`。 |

![radar.py 成田机场航班演示：红色虚线框为每次局部刷新的区域](misc/images/radar-demo.gif)

### 常开树莓派定时卡片（`misc/`）

<p align="center">
  <img src="misc/images/architecture.png" width="900"
       alt="整体架构：树莓派运行 pixer_web.py、每日英语/GitHub Trending/Hacker News 定时任务以及通过 TCP 6000 端口向相框传图的 pixer_upload.py；Mac mini 提供 llama.cpp 与 HTTPS 代理">
</p>

`misc/` 目录提供一组通过无头 Chromium 将 HTML 渲染为 1872 × 1404 PNG 并交由 `pixer_upload.py` 上传的定时卡片脚本，适合部署在树莓派等常开小主机上：

| 脚本 | 用途 |
| --- | --- |
| `misc/daily_english.py` | 从字幕或内置职场英语词库（`misc/english/work-*.json`）生成每日英语卡片，状态保存在 `~/.pixer_english_state.json`，并自带 `extract episode.srt` 词条提取工具。 |
| `misc/github_trending.py` | 调用 OpenAI 兼容本地 LLM（`--llm`，如 llama.cpp 或 Ollama）总结每日 GitHub Trending 项目，支持 `prepare` 预渲染与 `next` 轮播。 |
| `misc/hacker_news.py` | 通过官方 HN API 拉取热门帖子与高赞评论并由本地 LLM 生成中文摘要，支持 `prepare` 与 `next` 轮播。 |
| `misc/news_english.py` | 读取昨晚 `hacker_news.py` 生成的 `cards.json` 提炼一条职场地道英语表达；无合适内容时返回退出码 1，便于 cron 回退到 `daily_english.py`。 |
| `misc/inbox_board.py` | 读取 `~/.config/pixer`（`chmod 600`）中的凭据轮询未读 Gmail（IMAP）、GitHub 通知与 Mattermost 提及，过滤敏感词后生成插播卡片（`poll` / `take` / `done`）。 |
| `misc/morning_brief.py` | 聚合 `.ics` 日程、未读收件箱、Hacker News 与 GitHub Trending 生成单页晨报（未配置 `--llm` 时自动使用本地排版回退）。 |
| `misc/make_test_card.py` | 生成 16 级灰度、渐变与黑白条纹校准测试卡。 |
| `misc/pixer-deploy.sh` | 树莓派定时自动部署脚本：确认 `main` 上双版本 CI 全绿后快进拉取、本地复跑单测，必要时自动重启 `pixer_web.py`。 |

## 仓库结构

```text
PixerTool/
├── pixer/                  # 可安装的 Python SDK 包
│   ├── __init__.py         # Pixer 客户端、差异规划、encode_image、preview、info、固件辅助
│   ├── render.py           # 文本/卡片/看板结构化渲染器（Pillow + 零依赖点阵双后端）
│   ├── draw.py             # 可选 Pillow 画布、中文字体查找、wrap 与 clip 工具
│   ├── hal.py              # DisplayRenderer HAL、PixerRenderer、SimRenderer、frame_to_png
│   ├── mcp.py              # 零依赖 MCP Server（stdio / HTTP）与 pixer-mcp CLI
│   └── hub.py              # Pixer 社区应用中心核心引擎、安全安装器与 pixer-hub CLI
├── hub/                    # 社区应用目录（hub/apps/）、静态画廊模板与投稿指南
├── pixer_upload.py         # 独立命令行上传器、编码器、局域网发现与配网工具
├── pixer_firmware.py       # 原厂 MCU 固件补丁器与槽位安装/还原工具
├── pixer_web.py            # 局域网手机传图网页与 /shown.png 预览服务
├── cmd/pixer_app.py        # 零依赖交互式墨水屏看板应用入口
├── internal/               # 看板 UI 组件、页面、数据源、实时天气与网页遥控器
├── examples/               # 基于 SDK 与 HAL 的实时演示程序
├── misc/                   # 定时信息卡片、校准测试卡、自动部署脚本与文档配图
├── tests/                  # 完整 unittest 单元测试套件
├── PROTOCOL.md             # 逆向还原的 TCP 线缆协议与 MCU 固件补丁说明
└── pyproject.toml          # 包元数据与命令行入口配置
```

## 测试、故障排查与恢复

### 运行测试

```bash
python3 -m unittest discover -s tests
```

GitHub Actions（`.github/workflows/ci.yml`）会在每次推送到 `main` 和每个 PR 上，于 Python 3.9 和 3.13 环境（含 `ffmpeg` 与 `Pillow>=10.1`）运行完整单元测试套件。

### 故障排查

| 报错关键词 | 原因与处理 |
| --- | --- |
| `a different network from 192.168.1.1` | 电脑未连接到相框自带的 Wi-Fi 热点。 |
| `on the same network ... probably asleep` | 网络正确但相框处于休眠状态；短按一次电源键唤醒后重试。 |
| `nothing is listening on port 6000` | 该地址有其他设备应答，但未开放 6000 端口（常见为家用路由器也占用了 `192.168.1.1`）。 |
| `Pixer closed the connection after #TEST#` | 原厂局域网固件（`GBT_170206-1_7.8A`）在路由器或相框重启后会建连即断；长按电源键 15 秒恢复出厂进入热点模式，再重新运行 `--setup-wifi`。 |
| `connection to Pixer was lost after sending N of M bytes` | 传输中途断连，相框仍保留上一张图，重新上传即可。 |
| `did not acknowledge completion` | 数据已发完，屏幕可能仍在刷新，稍等几秒观察画面后再决定是否重试。 |

### 卡死与按键恢复

- **短按**：开机 / 唤醒。
- **长按 5 秒**：普通重启。
- **长按 15 秒**：恢复出厂设置并回到热点模式（原厂 `GBT_170206-1_7.8A` 断连恢复或刷写 MCU 固件后必需）。
- **复位孔**：按键无响应时可用附带顶针戳机身复位孔重启。

## 范围、法律声明与许可证

本项目是面向设备合法所有者的互操作性工具，基于已文档化的本地通信协议从零实现，仓库中不包含任何来自原版应用的反编译代码或专有代码。本项目与 Pixer 厂商无任何关联、背书或支持关系。

基于 [MIT 许可证](LICENSE) 开源。
