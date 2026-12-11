# PixerTool

[English](README.md) | 中文

无需已下架的手机 App，直接从 macOS 或 Linux 向 **G+ Pixer** 电子墨水相框上传照片。

Pixer 官方 App 已从应用商店下架，导致设备无法再接收新图片。PixerTool 基于最后发布的官方 APK 还原了相框的本地上传协议，并用单个无第三方依赖的 Python 脚本重新实现。

```bash
python3 pixer_upload.py photo.jpg
```

<p align="center">
  <img src="misc/images/pixer-hello.jpg" width="620"
       alt="一台 G+ Pixer 电子墨水相框正在显示由 PixerTool 上传的图片">
</p>

## 设备规格

| | |
| --- | --- |
| 型号 | G+ Pixer（`com.gigazone.main.pixer`，App 名「Pixer!」） |
| 屏幕 | 7.8 英寸，1872 × 1404，16 级灰度 |
| Wi-Fi | 802.11 b/g/n，1T1R |
| 电池 | 锂电池 8000 mAh |
| 发售地区 | 中国大陆 / 美国 / 日本 / 俄罗斯 / 中国台湾 |

单张图片的传输负载为 1,314,144 字节。相框的单流 802.11n 无线实测速率约为 0.3 MB/s，因此单次上传大约需要 4 秒。相框收齐数据后会立即回复确认，随后再刷新屏幕。

## 工作原理

直连模式下，相框在 `192.168.1.1:6000` 上运行明文 TCP 服务。图片以 1872 × 1404（或 1404 × 1872）的 16 级灰度缓冲发送，每字节打包两个像素，前面附带一段简短的 ASCII 头部：

```text
#file#000801314144imagebin<1314144 bytes><#MOVE#d>
```

默认情况下，图片转换会逐字节复刻原版 App 的处理流程：整数版 Rec. 601 灰度转换、除数为 17 的单行误差扩散抖动，以及 Java 风格的向零截断整数除法。这些步骤在此均实现逐字节一致，并由单元测试锁定。

完整的线缆协议格式见 [PROTOCOL.md](PROTOCOL.md)。

## 整体架构

<p align="center">
  <img src="misc/images/architecture.png" width="900"
       alt="整体架构：树莓派运行 pixer_web.py、每日英语/GitHub Trending/Hacker News 定时任务以及通过 TCP 6000 端口向相框传图的 pixer_upload.py；Mac mini 提供 llama.cpp 与访问 GitHub/Hacker News 的 HTTPS 代理">
</p>

只有 `pixer_upload.py` 直接与相框通信，其余组件都只负责生成图片再交给它上传。单独使用时，它在任意 Mac 或 Linux 电脑上都能运行。上图是一套配合常开小主机（这里用树莓派 3B+）的部署方案：

- `pixer_web.py` 开机自启，同一 Wi-Fi 下的手机随时可以往相框发照片。
- cron 在 07:30 渲染[每日英语卡片](#每日英语卡片)（条件满足时优先使用[从昨晚的新闻学英语](#从昨晚的新闻学英语)），08:40 准备 [GitHub Trending](#轮播-github-trending) 卡片，并在 09:00 至 18:50 间每 10 分钟轮播下一张；18:40 准备 [Hacker News](#晚间轮播-hacker-news) 卡片，并在 19:00 至 22:30 间每 30 分钟轮播下一张。所有卡片均通过无头 Chromium 将 HTML 渲染为 1872 × 1404 的 PNG。
- Trending 和 Hacker News 卡片需要联网（此处经由 HTTPS 代理访问）并调用本地 LLM 服务（llama.cpp 或 Ollama）总结项目 README 或评论区，这两项服务都运行在 Mac mini 上。
- 树莓派上每次上传都会获取 `/tmp` 下的同一个锁文件，确保手机传图与定时卡片不会同时发往相框。

架构图源文件位于 `misc/images/architecture.drawio`。在 [draw.io](https://www.drawio.com) 中编辑后，可用以下命令导出 PNG：

```bash
/Applications/draw.io.app/Contents/MacOS/draw.io -x -f png -s 2 -b 24 \
  -o misc/images/architecture.png misc/images/architecture.drawio
```

## 环境要求

- Python 3.9 及以上版本（无需安装第三方包）
- `PATH` 中可用的 `ffmpeg` 和 `ffprobe` —— macOS 可执行 `brew install ffmpeg`（解码 HEIC/HEIF 照片需要带 HEVC 支持的 `ffmpeg` 7.1 及以上版本）
- 已连接至 Pixer 自带热点（例如 `Pixer 0939`），或处于可访问已配网相框的局域网内

## 使用方式

短按一次相框电源键将其唤醒，连上它的 Wi-Fi 热点后，先测试上传端口是否可达：

```bash
python3 pixer_upload.py --probe
```

仅转换图片而不连接相框，并将转换结果保存下来便于检查：

```bash
python3 pixer_upload.py photo.jpg --dry-run --output-bin photo.imagebin
```

正式上传图片：

```bash
python3 pixer_upload.py photo.jpg
```

### 选择抖动算法

屏幕只支持 16 级灰度，因此每张图片都会被量化到 16 级灰度。默认值 `app` 逐字节复刻原版 App 的灰度转换与单行误差扩散抖动。此外还提供四种可选算法：

| `--dither` | 特点 |
| --- | --- |
| `app` | 与原版 App 输出完全一致。 |
| `floyd-steinberg` | 二维误差扩散；适合照片，渐变最平滑。 |
| `atkinson` | 舍弃四分之一误差；大面积色块更干净、对比度更高，代价是损失部分暗部与高光细节。 |
| `bayer` | 使用固定的 4 × 4 图案保留平均灰度，适合需要保留渐变的局部刷新。 |
| `none` | 直接四舍五入到最近的灰度级；适合线条画和纯文字。 |

```bash
python3 pixer_upload.py photo.jpg --dither floyd-steinberg
```

后三种算法会将纯白准确识别为纯白。原版 App 的灰度步骤会把纯白算成 254；原版自带的抖动会吸收这个误差，但 Floyd–Steinberg 会因此把纯白背景抖出零星灰点，所以后三种算法改用四舍五入的灰度转换。

如果想直接在屏幕上对比效果，可以生成并推送测试卡：上部按顺序展示 16 级灰度，中部展示所选抖动算法渲染的平滑渐变，下部为 1 到 4 像素宽的黑白条纹：

```bash
python3 misc/make_test_card.py card.pgm
python3 pixer_upload.py card.pgm --dither atkinson
```

### 在局域网中发现相框

```bash
python3 pixer_upload.py --discover
```

该命令会尝试连接 `/24` 网段内每个地址的 6000 端口，并列出对 `#TEST#` 问候回复 `Hello PC!` 的主机。监听该端口的其他服务同样会收到 `#TEST#`，因此请仅在你有权探测的网络中运行。扫描一个 `/24` 网段约需 4 秒。

默认扫描本机默认路由所在网卡的 `/24` 网段（若无默认路由，则回退到相框热点的网段）。如需扫描其他网段可直接指定，例如 `--discover 10.1.0.0/22`。休眠中的相框不会响应探测，扫描前请先短按一次电源键唤醒。

### 读取电量与固件版本

```bash
python3 pixer_upload.py --status
```

用于查询电池电量以及 BLE、显示控制器和 MCU 的固件版本。既可在相框热点下使用，也可加上 `--host FRAME_IP` 在局域网中查询。该操作完全只读。

```text
Pixer at 10.1.7.102:6000
  Battery: 100%
  BLE firmware: GBT_BLE_v.A.14
  Display firmware: GBT_v.A.35
  MCU firmware: GBT_170206-1_7.8A
```

### 不闪屏刷新

原厂固件每次上传都会先把整屏填白，再用会闪的波形重画，发送方无法改变。`pixer_firmware.py` 会给 Pixer! App 自带的主控固件（`res/raw/pixer.bin`）打补丁，让上传时可以选波形：

```bash
python3 pixer_firmware.py path/to/pixer.bin --install --host FRAME_IP --slot 3
```

`--slot` 指定写入哪个主控固件槽。相框总是从最后写入的槽启动，不管是本工具写的还是 Pixer! App 写的，而且无法查询当前是哪个槽，所以要写另一个。主控固件为 `GBT_170206-1_7.8A` 时，App 总是写槽 2，所以本工具从没写过这台相框时用 `3`。工具写完会提示下次该用哪个槽。

相框会重启进入打过补丁的固件，之后需要按住电源键 15 秒恢复出厂，并重新执行 `--setup-wifi`（见[卡死与恢复按键说明](#卡死与恢复按键说明)）。完成后，上传时带上波形编号：

```bash
python3 pixer_upload.py card.png --host FRAME_IP --waveform 3
```

在 7.8 寸相框上，`--waveform 3` 只改变有差异的像素，不填白，也不闪。不加这个选项时，相框和原厂一样先填白，再用会闪的波形重画。连续多次不闪屏刷新可能留下淡淡的残影，隔一段时间普通上传一次即可清掉。上传之后，补丁固件会让显示控制器保持通电、MCU 保持唤醒，这样之后的 `--region ... --waveform 3` 上传才能落在当前画面上（实测空闲 10 分钟后仍正常），而且只刷新这个矩形，屏上其他地方保持不动。相框重启、断电或上传中途失败之后，请先发一次整屏。保持画面更耗电，适合一直插着 USB 电源的相框。`--restore --slot N` 可以装回原厂固件。分析过程见 [PROTOCOL.md](PROTOCOL.md#display-refresh)。

### 用 Python 更新相框

`pixer` 包让应用自己画画面（比如消息通知或时钟），并且只发送变化的部分。安装：`pip install git+https://github.com/ChyiYaqing/PixerTool`。不强制依赖 Pillow，任何带 `size`、`convert("RGB")` 和 `tobytes()` 的图片对象都可以。下面的例子还用到了需要 Pillow 的 `pixer.draw`，请这样安装：`pip install "pixertool[draw] @ git+https://github.com/ChyiYaqing/PixerTool"`。

```python
from pixer import Pixer
from pixer.draw import canvas, font

frame = Pixer("FRAME_IP", firmware="partial")
image, draw = canvas()   # 白底，1872 x 1404
draw.text((1300, 40), "12:01", font=font(96), fill=0)
update = frame.show(image)   # Update(kind="region", region=..., waveform="3", sent=14336)
frame.show(image, clean=True)  # 原厂重画：先填白，再闪屏
```

`show` 会把新画面和相框当前的画面比较。当前画面来自本机每次上传都会保存的 `~/.cache/pixer/shown.png`。比较后它会选择不发送、发送包住变化的一个矩形，或者发送整屏。其他电脑上的上传这边察觉不到，所以同一台相框的所有发送方要跑在同一台电脑上。`firmware` 必须写明相框运行的固件，因为不管是哪种固件，相框报告的版本号都一样：`"stock"` 整屏闪屏重画，`"waveform"` 发送整屏，`"partial"` 只发送那个矩形。在补丁固件上，局部变化不闪屏。换一张新画面时会闪一下（波形 2），用来清掉上一张图的残影；第一次运行，或者变化超过半屏，都算新画面。所有发送方要用同一个地址访问这台相框。画面尺寸要是 1872 x 1404 或 1404 x 1872，也可以直接传文件路径。默认的 `dither="none"` 和 `dither="bayer"` 都能把变化限制在发生的位置。用 `Pixer(host, firmware="partial", dither="bayer")` 可为中间灰度和渐变加上抖动图案。误差扩散可能让一块 200 × 60 的变化一路扩散到屏幕底部。

不闪屏的更新会慢慢积累淡淡的残影；相框重启或某些情况下掉线后，屏上的画面也可能丢失，而相框没法报告这件事。所以距离上次闪屏超过 `full_after` 秒（默认 30 分钟），或者连续 `full_every` 次不闪屏更新之后（默认关闭），下一次本该不闪屏的更新会改为整屏闪一下重画：`Pixer("FRAME_IP", firmware="partial", full_after=600, full_every=50)`。传 `None` 可以关掉其中任何一项。画面没有变化时什么都不发，所以闲置的相框不会闪，不再变化的画面丢了也不会自动恢复。命令行和网页上传不记录闪屏时间，所以只要开着任一项，它们上传之后第一次本该不闪屏的更新会闪一下。

在 7.8 寸相框上实测：整屏 5.8 秒，时钟的一位数字（14 KB）2.9 秒，一条通知框（323 KB）3.6 秒，全程不闪屏（2026-12-04）。相框改为让显示控制器一直通电（补丁 G）之后，时钟秒数的一位数字（36 KB）0.6 到 0.9 秒，整屏闪一下重画 4.2 秒（2026-12-07）。

这个包也能做 `pixer_upload.py` 和 `pixer_firmware.py` 能做的事：

- `pixer.discover(network=None, port=6000)`：找出 `network`（比如 `"10.1.7.0/24"`）上应答的相框，默认扫描本机所在的 /24。
- `pixer.setup_wifi(ssid, password)`：连着相框热点时，让相框加入一个 WPA2 网络，返回相框的设备标识。
- `pixer.patch_firmware(stock)`：给原厂 MCU 固件打补丁，支持不闪屏和局部刷新。
- `frame.ping()`、`frame.battery()` 和 `frame.status()`：相框是否应答、电量百分比，以及电量与各固件版本。
- `frame.show(path, fit="contain", orientation="portrait")`：对文件使用命令行的 `--fit` 和 `--orientation`。
- `frame.clear()`：用原厂重画把整屏刷白。
- `frame.send(image, waveform="3", region=None, fit="cover", orientation="auto")`：不和屏上画面比较，按给定波形发送整张图或其中一个矩形。
- `frame.install_firmware(stock, slot=3, restore=False)`：用原厂 `pixer.bin` 生成补丁固件（`restore=True` 时直接用原厂固件），写入相框当前没在运行的 MCU 槽位，然后相框重启。其他镜像一律拒绝。7.8 寸相框重启后可能掉出局域网，要长按 15 秒重置并重新 `setup_wifi`。
- `Pixer("FRAME_IP", firmware="partial", min_battery=20)`：电量低于 20% 时，`show`、`clear` 和 `send` 抛出 `LowBattery`，什么都不发送。
- `Pixer.from_env(...)` 与 `Pixer.connect(host=None, ...)`：从 `PIXER_HOST`、`PIXER_PORT`、`PIXER_FIRMWARE`、`PIXER_DITHER`、`PIXER_LOCK_WAIT`、`PIXER_MIN_BATTERY` 环境变量创建客户端，或自动在局域网中发现唯一一台相框。
- `frame.info()`、`frame.shown_png()`、`frame.preview(image, ...)` 与 `pixer.encode_image(...)`：以 `FrameInfo` 返回连通性、电量、固件版本与本地刷新计数，读取当前屏幕的 8-bit 灰度 PNG，或在不触发硬件刷新的前提下预演编码与局部/整屏更新计划。`show()`、`send()` 与 `preview()` 统一支持文件路径、PIL 兼容图像、`RenderResult`、原始 4-bit 帧缓冲（`FRAME_BYTES`）以及内存中的 PNG、JPEG、HEIF 字节流。
- `frame.show_text(...)`、`frame.show_card(...)`、`frame.show_dashboard(...)` 以及纯渲染函数 `pixer.render_text`、`pixer.render_card`、`pixer.render_dashboard`（配合 `TextSpec`、`CardSpec`、`DashboardSpec`、`RenderTheme`）：直接渲染 1872 × 1404 的文本、卡片与多分区看板；安装 Pillow（`pixertool[draw]`）时自动启用中英文 TrueType 排版，未安装时回退到内置零依赖 4-bit ASCII 点阵渲染器。

```python
from pixer import CardSpec, Pixer, render_card

# 从环境变量创建，或自动扫描局域网中唯一的相框
frame = Pixer.connect(firmware="partial", min_battery=20)
info = frame.info()

# 直接上屏结构化卡片与看板（后续小改动自动走局部不闪屏刷新）
frame.show_card(
    "构建 #42",
    body="main 分支全部检查通过。",
    badge="PASS",
    items=["单元测试：123 项通过", "MCP 服务已就绪"],
    progress=1.0,
    footer="PixerTool",
)
frame.show_dashboard(
    "早间状态",
    sections=[
        {"title": "电量", "value": f"{info.battery}%", "detail": info.mcu_firmware or ""},
        {"title": "待办", "items": ["审查 PR #42", "同步相框"]},
    ],
)

# 离线预演刷新计划并保存预览 PNG（不连接硬件）
preview = frame.preview(render_card(CardSpec(title="Preview", body="Offline check")))
print(preview.update)
render_card(CardSpec(title="Preview", body="Offline check")).save_png("preview.png")
```

`pixer.draw` 是演示程序用的绘图辅助，需要 Pillow 10.1 或更新版本：`pip install "pixertool[draw] @ git+https://github.com/ChyiYaqing/PixerTool"`。

- `canvas()`：面板大小的白底灰度图，以及在上面画图用的 `ImageDraw`。
- `font(size, path=None)`：`path` 指向的字体文件存在就用它，否则在 macOS 或树莓派系统（`fonts-noto-cjk` 或 `fonts-wqy-microhei`）上找第一个带中文的字体。找不到时，中文会显示成方框。
- `wrap(text, font, width, max_lines=None)`：按 `width` 换行（比行宽还宽的单个字会单独占一行），`text` 内部的换行符另起一行；拉丁字母组成的单词在下一行放得下时整体移下去，不拆开。超过 `max_lines` 时，最后一行以“…”结尾。
- `clip(text, font, width)`：单行，太宽时截断并加“…”。

`examples/` 里有基于它和 `pixer.draw` 的演示程序，需要 Pillow 和一个中文字体（树莓派上装 `fonts-noto-cjk`）。加上 `--preview out.png` 只画出第一帧、不发送。

| 演示 | 内容 |
| --- | --- |
| `clock.py` | 大字时钟，每分钟重画一次；加 `--seconds` 显示秒数，每秒重画 |
| `dashboard.py` | 时钟加最新一条通知；任何脚本都可以用 `notify.py "标题" "正文"` 投递通知 |
| `progress.py` | 分步填满的进度条 |
| `radar.py` | 某地上空的实时航班（默认东京成田），数据来自 adsb.fi 的公开 ADS-B 数据，画在静止的海岸线地图上；局部刷新固件下每次只移动一架飞机，约 0.7 秒、10 KB 一小块 |
| `claude_sessions.py` | 本机 Claude Code 会话正在做什么：上方列出其他会话，下方逐行显示正在跟随的会话的提问、工具调用和回复 |
| `agent_board.py` | 跨 Claude Code、Antigravity 与 Codex 的等待优先看板：顶部突出显示正在等你回复的 Agent（等了多久、问了什么），下方紧凑列出其余会话 |
| `celestial.py` | 离线铜版风格观星历与 3D 物理月相仪（二十四节气星盘、实时亮星星空、太阳高度曲线与七日月相）；默认搭配 `firmware="partial"` 与 `--dither bayer`，每分钟仅局部刷新右侧小矩形而不扰动左侧月球（支持 `--eink-preview` 与 `--contact-sheet`） |

在 partial 固件上，每次重画只发送一个包住全部变化的对齐矩形，比如变化的数字，跨午夜时还包括日期。

![radar.py 显示成田上空的航班：每次只移动一架飞机，红色虚线框是本次刷新的区域](misc/images/radar-demo.gif)

这段动图用成田上空 4 分钟的真实航班数据，按真机实测的刷新节奏重放 `radar.py`，并加速 6 倍。红色虚线框是每次上传的矩形。

```sh
python3 examples/dashboard.py --host FRAME_IP --firmware partial
python3 examples/notify.py "构建完成" "main 上的 #42 已通过"   # 在另一个终端
```

### 通过 AI Agent 驱动相框（MCP Server）

`pixer.mcp` 提供零第三方依赖的 [Model Context Protocol](https://modelcontextprotocol.io) 服务（安装后运行 `pixer-mcp`，或在源码目录直接运行 `python3 -m pixer.mcp`）。服务实现 JSON-RPC 2.0 协议（协商 `2025-03-26` 与 `2024-11-05`），默认使用 `stdio` 传输并支持可选 `http` 模式；既可连接真实相框，也可通过 `--sim-dir` 运行本地 PNG 模拟器，共享同一套局部刷新与残影清理规划逻辑。安装 `pixertool[draw]`（Pillow）可启用中文 TrueType 字体排版，未安装时自动回退到内置 ASCII 点阵渲染。

刷写固件（`install_firmware`）与配网（`setup_wifi`）等高风险硬件操作仅保留在 Python SDK 与命令行中，不对外暴露为 MCP 工具。

#### 在 Claude Code 中接入

```bash
# 连接真实相框
claude mcp add pixer -e PIXER_HOST=10.1.7.102 -e PIXER_FIRMWARE=partial -e PIXER_MIN_BATTERY=20 -- python3 -m pixer.mcp

# 无硬件时连接本地 PNG 模拟器
claude mcp add pixer-sim -- python3 -m pixer.mcp --sim-dir /tmp/pixer-sim
```

#### 在 Claude Desktop、Cursor 或 Antigravity 中接入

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

无硬件时使用本地 PNG 模拟器目录调试：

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

#### 以 HTTP 模式运行

```bash
# 仅本机回环访问（默认）
python3 -m pixer.mcp --host 10.1.7.102 --transport http --http-host 127.0.0.1 --http-port 8765

# 局域网访问（必须配置 Bearer 令牌并指定允许的主机名）
python3 -m pixer.mcp --host 10.1.7.102 --transport http \
  --http-host 0.0.0.0 --http-port 8765 \
  --http-token "replace-with-ascii-secret" \
  --http-allowed-hosts "10.1.7.50,raspberrypi.local"
```

HTTP 模式暴露 `GET /health` 与 `POST /mcp`（对 `/mcp` 的非 `POST` 请求返回 `405` 及 `Allow: POST`）。服务端会在读取请求体之前校验 `Host`、`Origin` 与 `Content-Type: application/json`（默认仅允许回环主机），并设置了 30 秒连接超时。将 `--http-host` 绑定到非回环地址时，必须通过 `--http-token` 或 `PIXER_MCP_TOKEN` 配置纯 ASCII 的 Bearer 令牌（请求 `/mcp` 需附带 `Authorization: Bearer <token>`）。由于图片工具可读取本机图片路径，请仅向可信调用方开放 `--transport http`。

#### 启动参数与环境变量

| 参数 | 环境变量 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--host` | `PIXER_HOST` | 未设置 | 默认相框 IP 或主机名；使用 `--sim-dir`、`pixer_discover` 或调用时传 `host` 可省略。 |
| `--port` | `PIXER_PORT` | `6000` | 默认相框 TCP 端口。 |
| `--firmware` | `PIXER_FIRMWARE` | `partial` | 目标固件模式（`stock`、`waveform`、`partial`）。 |
| `--dither` | `PIXER_DITHER` | `none` | 默认灰度量化与抖动算法。 |
| `--min-battery` | `PIXER_MIN_BATTERY` | 未设置 | 低于该电量百分比时拒绝刷新屏幕。 |
| `--lock-wait` | `PIXER_LOCK_WAIT` | `30` | 等待帧锁的秒数，超时返回 `FrameBusy`。 |
| `--sim-dir` | `PIXER_SIM_DIR` | 未设置 | 启用本地 PNG 模拟器目录，不连接真实硬件。 |
| `--transport` | — | `stdio` | 传输方式（`stdio` 或 `http`）。 |
| `--http-host` / `--http-port` | — | `127.0.0.1` / `8765` | HTTP 模式监听地址与端口。 |
| `--http-token` | `PIXER_MCP_TOKEN` | 未设置 | `/mcp` 鉴权 Bearer 令牌（绑定非回环地址时必填，建议使用 ASCII 字符）。 |
| `--http-allowed-hosts` | `PIXER_MCP_ALLOWED_HOSTS` | 回环地址与监听 IP | 逗号分隔的额外允许 `Host` 与 `Origin` 主机名。 |

#### 暴露的 MCP 工具、资源与提示词

| 工具名 | 功能说明 |
| --- | --- |
| `pixer_discover` | 扫描指定 CIDR 网段（默认本机 `/24`）上开放 6000 端口的 Pixer 相框。 |
| `pixer_status` | 查询连通性、电量、固件版本、`pillow_available` 及本地刷新计数。 |
| `pixer_get_screen` | 读取当前屏幕元信息及可选内联 PNG 图像（`include_image`，默认 `true`）。 |
| `pixer_show_text` | 渲染并展示排版文本（`title`、`subtitle`、`body`、`footer`、`align`、`font_size`、`invert`、`clean`、`dry_run`）。 |
| `pixer_show_card` | 渲染并展示带边框卡片（`title`、`badge`、`body`、`items`、`progress`、`footer`、`invert`、`clean`、`dry_run`）。 |
| `pixer_show_dashboard` | 渲染并展示 1 至 6 分区的指标与列表看板（`title`、`subtitle`、`sections`、`footer`、`invert`、`clean`、`dry_run`）。 |
| `pixer_show_image` | 通过 `path` 或 `image_base64` 发送图片，支持 `fit`、`orientation`、`dither`、`clean` 与 `dry_run`。 |
| `pixer_send_region` | 按指定波形（`0`–`9` 或 `d`）发送整图或 `{x, y, width, height}` 局部矩形。 |
| `pixer_clear` | 使用原厂重画将整屏刷白并清除残影。 |
| `pixer_plan_update` | 预演 `path`、`image_base64` 或 `text` 的差异更新计划并返回可选预览 PNG，不修改屏幕。 |

- **Resources（3）**：`pixer://device/info`（`application/json`）、`pixer://device/capabilities`（`application/json`）、`pixer://screen/current`（`image/png`）。
- **Prompts（3）**：`pixer_briefing`、`pixer_notification`、`pixer_display_note`。

### 从手机直接发照片

`pixer_web.py` 会启动一个轻量网页，同一局域网下的任意手机打开即可直接向相框发照片，无需安装任何 App，图片转换和上传均由运行该服务的电脑完成。

```bash
python3 pixer_web.py
```

```text
Scanning 10.1.7.0/24 for a Pixer frame...
Sending photos to the Pixer frame at 10.1.7.102:6000
On a phone on the same network, open http://10.1.7.49:8000
Press Ctrl-C to stop.
```

不传 `--host` 时，它会用与 `--discover` 相同的扫描方式自动查找相框；若找不到或找到多台则会退出。`--web-port` 可修改网页端口（默认 8000）。网页支持最大 50 MB 的 JPEG、PNG 和 HEIC/HEIF 照片（HEIC/HEIF 需 `ffmpeg` 7.1+ 及 HEVC 支持），会根据照片比例自动选择横屏或竖屏（遵守手机照片的 EXIF 旋转标记），支持 `cover` 和 `contain` 两种适配模式，且一次仅发送一张照片。`--min-battery PERCENT` 会在每次传图前检查电量，低于阈值则拒绝上传，行为与命令行一致。

只要是同一用户、使用相同的 `--host` 和 `--port`，网页端与 `pixer_upload.py` 会共用 `/tmp` 下的锁文件，不会并发冲突：有上传正在进行时，网页会提示手机稍后再试，而 `pixer_upload.py` 最多等待 5 分钟。

网页还提供 `/shown.png` 链接，用来查看最近一次相框确认收到的画面（经过抖动后的 16 级灰度实际显示效果）。无论来自网页还是 `pixer_upload.py`（包括同一用户跑的 cron 定时卡片），每次上传成功后都会把画面保存到 `~/.cache/pixer/shown.png`。其他程序或其他用户的上传不会更新它，且默认按“每用户一台相框”处理。带 `--region` 的上传会删除它，因为矩形以外显示的是什么并不知道。

能打开这个网页的人就拥有更改画面以及查看当前画面的权限（包括通知卡片），这与能直接访问相框 6000 端口的权限等同，请仅在可信局域网内运行。macOS 可能会弹出防火墙询问是否允许 Python 接收传入连接，需点击允许，否则手机无法访问网页。

### 每日英语卡片

`misc/daily_english.py` 可以把影视字幕台词做成学习卡片：大字展示原句、标注一个词或短语的中文释义并附上出处。卡片通过无头 Google Chrome 渲染，再交由 `pixer_upload.py` 上传。

```bash
python3 misc/daily_english.py card misc/english/example.json -o /tmp/english.png &&
  python3 pixer_upload.py /tmp/english.png --host 10.1.7.102 --min-battery 20
```

词库（pool）是一个 JSON 文件，包含 `source` 和一组卡片，每张卡片含 `quote`、`term` 及中文释义 `cn`，格式可参考 `misc/english/example.json`。建议单实例顺序运行：同一天内重复执行会渲染出同一张卡片，上传失败直接重试即可，而且整套词库展示完一轮前不会重复。展示记录保存在 `~/.pixer_english_state.json`，可通过 `--state` 修改路径。

`card` 命令支持同时传入多个词库混合轮播，每张卡片都会显示各自所属词库的出处；如果同一句子出现在两个词库中则会报错。仓库内置了四个职场英语词库（会议、代码评审、进度与延期、邮件与 Slack）：

```bash
python3 misc/daily_english.py card misc/english/my-show.json misc/english/work-*.json -o /tmp/english.png
```

如果要自己整理词库，可以先从字幕文件中筛选候选台词，再手动挑选值得学习的句子并补充释义：

```bash
python3 misc/daily_english.py extract episode.srt
```

每行输出为“命中的词 + 制表符 + 句子”。由于自建词库引用了影视台词，建议仅留本地：Git 默认忽略 `misc/english/*.json`，仅保留示例文件和项目自带的 `work-*.json`。

### 轮播 GitHub Trending

`misc/github_trending.py` 会把当天 [GitHub Trending](https://github.com/trending) 前十个项目制作成卡片轮播展示。脚本会把每个项目的 README 发给 OpenAI 兼容的本地 LLM 服务（如 [llama.cpp](https://github.com/ggml-org/llama.cpp) 或 [Ollama](https://ollama.com)）生成一句话中文总结和两三条要点。`prepare` 负责把当天卡片渲染到目录中，`next` 负责输出下一张卡片路径并循环轮转：

```bash
python3 misc/github_trending.py prepare ~/trending --llm http://10.1.7.106:8080
python3 pixer_upload.py "$(python3 misc/github_trending.py next ~/trending)" \
  --host 10.1.7.102 --min-battery 20
```

默认模型为 `qwen4-35b-a3b`，可用 `--model` 指定其他模型。如果某个项目的 README 读取或总结失败，会回退显示项目原本的 GitHub 简介；如果整个 `prepare` 失败，则会保留前一天的卡片。GitHub 没有官方 Trending API，脚本直接解析网页，若页面改版则 `prepare` 会报错退出。网络请求遵守系统代理环境变量：如果访问 GitHub 需要代理，请只设置 `HTTPS_PROXY`，或把 LLM 主机加入 `NO_PROXY`，避免把 README 发往 LLM 服务时绕行代理。

### 晚间轮播 Hacker News

`misc/hacker_news.py` 以同样的方式处理 [Hacker News](https://news.ycombinator.com)。`prepare` 会按分数从高到低拉取首页 30 条帖子，将每条帖子和前几条热门评论交给 LLM，生成中文标题、事件概述和两三条评论区观点。脚本会保留前 8 条与软件、硬件或科学相关的条目，跳过其余主题以及评论过少或总结失败的条目：

```bash
python3 misc/hacker_news.py prepare ~/hn --llm http://10.1.7.106:8080
python3 pixer_upload.py "$(python3 misc/hacker_news.py next ~/hn)" \
  --host 10.1.7.102 --min-battery 20
```

数据来自官方 [Hacker News API](https://github.com/HackerNews/API)，无需账号。在树莓派上 `prepare` 耗时约几分钟（树莓派上请附加 `--chrome /usr/bin/chromium`）；如果没有任何条目成功总结，会保留上一批卡片。代理配置建议同上。

### 从昨晚的新闻学英语

`misc/news_english.py` 读取 `hacker_news.py prepare` 生成的 `cards.json`，让 LLM 挑出其中一条新闻，生成一句职场同事可能会说的话，包含中文场景说明、英文原句、中文含义和一个值得记住的短语，并按每日英语卡片的样式渲染。如果卡片不是昨晚生成的，或没有合适的话题，它会以状态码 1 退出，方便回退展示常规的每日英语卡片：

```bash
{ python3 misc/news_english.py ~/hn/cards.json -o /tmp/english.png --llm http://10.1.7.106:8080 ||
  python3 misc/daily_english.py card misc/english/work-*.json -o /tmp/english.png; } &&
  python3 pixer_upload.py /tmp/english.png --host 10.1.7.102 --min-battery 20
```

在树莓派上请为两条命令都加上 `--chrome /usr/bin/chromium`。由于句子基于昨晚的新闻摘要生成，如果摘要本身有偏差，生成的句子也可能受到影响。

### 显示新邮件与 GitHub 通知

`misc/inbox_board.py` 可以将未读的 Gmail、GitHub 和 Mattermost 通知汇总成一张卡片，临时替代下一轮轮播卡片。`poll` 负责拉取通知并在有新内容时渲染卡片；`take` 输出待展示卡片的路径，无新通知时以状态码 1 退出从而继续正常轮播；`done` 在上传成功后撤下卡片，在此之前每次 `take` 都会继续提供该卡片，确保跳过或失败的上传不会漏掉提醒：

```bash
python3 misc/inbox_board.py poll ~/inbox --llm http://10.1.7.106:8080
card=$(python3 misc/inbox_board.py take ~/inbox || python3 misc/github_trending.py next ~/trending) &&
  python3 pixer_upload.py "$card" --host 10.1.7.102 --min-battery 20 &&
  python3 misc/inbox_board.py done ~/inbox "$card"
```

当 `$card` 不是通知卡片时，`done` 什么也不会做。如果用 `grep` 过滤上传进度日志，请把 `done` 和上传命令一起放进花括号里（如 `{ upload && done; } 2>&1 | grep -v ...`），否则管道后面的 `&&` 判断的是 `grep` 的退出状态而非上传结果。

凭据文件放在 `~/.config/pixer` 中，并限制仅本人可读（`chmod 600`）；未配置凭据文件的数据源会自动跳过：

- `gmail`：第一行填邮箱地址，第二行填 Google [应用专用密码](https://myaccount.google.com/apppasswords)。脚本通过 IMAP 读取主收件箱（Primary）最近两天的未读邮件，并保持未读状态。若 993 端口被封锁，可设置支持 `CONNECT` 的 HTTP 代理 `HTTPS_PROXY`，IMAP 会与 GitHub 请求一样走代理连接。
- `github-token`：仅勾选 `notifications` 权限的 Classic Personal Access Token（Fine-grained token 无法读取通知）。
- `mattermost`：第一行填服务器 URL，第二行填 [Personal Access Token](https://docs.mattermost.com/developer/personal-access-tokens.html)。卡片会展示最近两天的未读私信、群聊消息，以及频道中提及你用户名、`@channel` 或 `@all` 的未读帖子。每条消息直接截取原文开头而不经模型总结，消息内容不会发给模型。设置 `HTTPS_PROXY` 时请求会走代理。未读状态按频道判定：仅在 Threads 视图里点开过的回复仍会留在卡片上，直到你打开对应频道；而打开频道后，其中的 thread 提及也会被视为已读。

卡片会为每个发件人显示一行由本地 LLM 生成的中文摘要。如果邮件标题或正文包含验证码、密码、银行或金额等敏感词，卡片只会显示发件人与提示，该邮件绝不会发给模型（该检测基于关键词列表，可能漏掉未标明为验证码的数字）。超过 1 MB 的邮件不会下载正文，仅根据标题判断。GitHub 通知最多读取前 50 条，若未读数超出，已读条目可能暂时留在卡片上。磁盘上只保存发件人和卡片上的一行摘要，邮件原文不会落盘或写入日志。在手机上已读的条目会在下次 `poll` 时从卡片移除。

### 显示一页每日晨报

`misc/morning_brief.py` 把今天的日程（`--ics`）、待处理通知（`--inbox`）、昨晚的 Hacker News（`--hn`）与 GitHub Trending（`--trending`）汇总成一张 1872 × 1404 的单页卡片，适合早上刷新一次替代全天轮播。四个来源按需传入任意组合即可：

```bash
python3 misc/morning_brief.py --ics ~/cal.ics --inbox ~/inbox --hn ~/hn \
  --trending ~/trending --llm http://10.1.7.106:8080 -o ~/inbox/morning.png &&
  python3 pixer_upload.py ~/inbox/morning.png --dither none --host 10.1.7.102 --min-battery 20
```

传入 `--llm` 时，脚本会把今日日程标题、Gmail 与 GitHub 待处理的发件人与摘要以及昨晚的 HN/GitHub 动态发给指定模型服务，用来提炼一句今日重点并精选最多 5 条动态；Mattermost 原文片段保留在本地，仅发送未读条数。输出的 PNG 会以 `0600` 权限原子写入。不传 `--llm` 时不会发送任何网络请求，直接基于本地文件排版；如果传入 `--llm` 后请求失败或超时，则会回退到本地排版。`--hn` 与 `--trending` 会跳过超过两天的旧 `cards.json`，`--ics` 解析单次事件（不展开 `RRULE` 重复规则）。如果所有已配置来源都为空，脚本以状态码 1 退出，方便定时任务回退到其他卡片。

### 接入现有 Wi-Fi 网络

先连接相框自带的 Wi-Fi 热点，再执行一次配网命令：

```bash
python3 pixer_upload.py --setup-wifi Home-WiFi
```

请使用 2.4 GHz、WPA2-Personal 加密的 Wi-Fi 网络。命令会以不回显的方式提示输入密码，并通过相框热点明文发送给相框。原厂直连固件即使周围有 Wi-Fi 也可能返回空的扫描列表，因此脚本直接使用你指定的 SSID。配网切换过程中相框热点可能会断开。

收到确认回执表示相框已接收配置。切回目标 Wi-Fi 后运行 `--discover` 确认相框已入网并查出它的 IP 地址（路由器客户端列表中也会显示）。之后在运行定时任务的电脑上测试 TCP 连通性并试传一张照片：

```bash
python3 pixer_upload.py --probe --host FRAME_IP
python3 pixer_upload.py photo.jpg --host FRAME_IP
```

两条命令都正常后，建议在路由器上为相框绑定静态 IP，并在定时任务中使用该地址。

**原厂固件重启注意事项**：在原厂固件（`GBT_170206-1_7.8A`）上，一旦路由器重启或电子屏经历普通冷重启，MCU 会直接以 Wi-Fi 客户端模式重新启动；此后电子屏虽然能重新连上路由器并在 6000 端口接受 TCP 连接，但会在建连后**立刻关闭连接且不返回任何数据**（导致 `--discover`、`--status` 和传图全部失败）。原因在于固件仅在热点模式下接受连接时才置位内部的接收就绪标志，而 `--setup-wifi` 的热切换恰好把该标志保留在了内存中。遇到此情况时，请**长按电源键 15 秒恢复出厂设置**回到相框自带热点，连接热点后重新执行一次 `--setup-wifi` 即可恢复。

为防止定时任务把需要充电的相框耗尽电量，可以加上电量阈值参数；电量低于指定百分比时上传会被跳过并返回退出码 1：

```bash
python3 pixer_upload.py photo.jpg --host FRAME_IP --min-battery 15
```

### 命令行选项

| 选项 | 默认值 | 说明 |
| --- | --- | --- |
| `--orientation {auto,landscape,portrait}` | `auto` | 为 `auto` 时按原图宽高比自动选择横屏或竖屏。 |
| `--fit {cover,contain}` | `cover` | `cover` 裁剪铺满屏幕；`contain` 留白完整显示原图。 |
| `--dither {app,floyd-steinberg,atkinson,none,bayer}` | `app` | 16 级灰度抖动算法，详见[选择抖动算法](#选择抖动算法)。 |
| `--host` / `--port` | `192.168.1.1` / `6000` | 相框地址与端口，默认适用于热点直连模式。 |
| `--waveform {0-9}` | 关闭 | 用该编号的显示波形重画，且不先填白。需要[打过补丁的固件](#不闪屏刷新)，原厂固件会忽略。 |
| `--region X,Y,W,H` | 关闭 | 只发送图片里的这个矩形（坐标按 `--fit` 处理后的画面计算），会扩大到 16 像素对齐的列，并且至少 5 个完整的 1 KiB 数据块。需要配合 `--waveform {0-9}` 使用（否则默认 `"d"` 会先将整屏填白）。需要支持局部载入的[补丁固件](#不闪屏刷新)；原厂固件或只打了波形补丁的固件会把这些字节从整屏图片的起点开始载入，直到下次整屏上传。 |
| `--output-bin PATH` | — | 将打包后的 `imagebin` 数据保存到文件。 |
| `--dry-run` | 关闭 | 仅转换图片，不连接相框。 |
| `--min-battery PERCENT` | 关闭 | 上传前读取电量，低于 `PERCENT` 则跳过上传。 |
| `--probe` | 关闭 | 仅检测 TCP 上传端口连通性后退出。 |
| `--status` | 关闭 | 读取电量及各固件版本后退出。 |
| `--discover [NETWORK]` | 关闭 | 在指定网段（默认本机 `/24`）扫描相框后退出。 |
| `--setup-wifi SSID` | 关闭 | 在相框热点下为相框配置要加入的 WPA2 Wi-Fi。 |

上传前脚本会先检查相框是否有响应，连错 Wi-Fi 时几秒内就会失败，不会白白做完图片转换。传输过程中会在同一行刷新进度条，等待相框确认刷屏期间也会实时计时：

![PixerTool 上传图片演示](misc/images/upload-demo.gif)

上传器最多等待 3 分钟接收完成回执（实际通常在最后一个字节发出后一两秒内就会返回）。回执出现前请保持相框供电和网络连接稳定。输出被重定向到文件或管道时，进度会自动降级为每 10% 打印一行纯文本。

## 故障排查

报错信息会直接指出最可能的原因，而不是只抛原始 socket 错误。例如电脑还连在日常网络中时：

```text
error: cannot reach Pixer at 192.168.1.1:6000: no response within 5 seconds.
  This computer is at 10.1.7.18, a different network from 192.168.1.1. Join the
  frame's own Wi-Fi network (for example "Pixer 0939"), then retry.
```

| 报错关键词 | 含义与处理 |
| --- | --- |
| `a different network from 192.168.1.1` | 当前未连接相框自带的 Wi-Fi 热点。 |
| `on the same network ... probably asleep` | 网络正确，但相框大概率在休眠；短按一次电源键唤醒后重试。 |
| `nothing is listening on port 6000` | 地址可达但 6000 端口未开放——通常是家用路由器也占用了 `192.168.1.1`。 |
| `Pixer closed the connection after #TEST#` | 原厂固件（`GBT_170206-1_7.8A`）在路由器或相框重启后，局域网 6000 端口会建连即断。长按电源键 15 秒恢复出厂进热点模式，再重跑 `--setup-wifi`。 |
| `connection to Pixer was lost after sending N of M bytes` | 传输中途断连，相框仍保留上一张图，重新上传即可。 |
| `did not acknowledge completion` | 数据已全部发完，屏幕可能仍在刷新，请先看一眼屏幕再决定是否重试。 |

## 测试

```bash
python3 -m unittest discover -s tests
```

单元测试使用从反编译 App 中提取的基准值，锁定了灰度权重、抖动输出、4-bit 半字节打包顺序（含竖屏旋转）以及协议头部格式。

GitHub Actions 会在每次 PR 和推送到 `main` 时，在 Python 3.9 和 3.13 环境下（含 `ffmpeg`）运行全部测试，也可以在 Actions 页面手动触发。树莓派支持自动部署：cron 每 10 分钟执行一次 `misc/pixer-deploy.sh`，检查 `main` 是否有新提交且两个 CI 测试任务均通过；满足条件时快进拉取该提交并在本地再跑一遍测试，若本地测试失败则回退到上一个提交，若网页代码有变动则自动重启 `pixer_web.py`。日志写在 `~/pixer-deploy.log`，GitHub 侧无需访问家庭内网。

## 卡死与恢复按键说明

- **短按**：开机 / 唤醒
- **长按 5 秒**：普通重启
- **长按 15 秒**：恢复出厂设置
- 附带顶针可用于戳机身的重置孔（pinhole reset）

如需更换相框连接的 Wi-Fi，使用 `--setup-wifi`。在 `GBT_170206-1_7.8A` 固件上，遇到路由器重启或相框普通重启后局域网无法传图的情况，长按 5 秒重启无法恢复，请使用长按 15 秒恢复出厂并重新执行 `--setup-wifi`。

## 范围与法律声明

本项目是面向设备合法所有者的互操作性工具，基于已文档化的通信协议从零实现，仓库中不包含任何来自原版应用的反编译代码或专有代码。本项目与 Pixer 厂商无任何关联、背书或支持关系。

## 许可证

[MIT](LICENSE)
