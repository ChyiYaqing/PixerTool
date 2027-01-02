# PixerTool

[English](README.md) | 中文

从 macOS 或 Linux 向 **G+ Pixer** 7.8 英寸电子墨水相框发送图片。相框原来的手机 App 已停止维护，PixerTool 不依赖它。屏幕为 1872 × 1404 像素，16 级灰度。

```bash
python3 pixer_upload.py photo.jpg
```

<p align="center">
  <img src="misc/images/pixer-hello.jpg" width="620"
       alt="一台 G+ Pixer 相框正在显示 PixerTool 发送的图片">
</p>

PixerTool 还包括：

- [补丁固件](#补丁固件)：局部更新屏幕，不闪屏
- [Python SDK](#python-sdk)：只发送变化的部分
- [MCP 服务器](#mcp-服务器)：供 AI Agent 使用
- [社区应用](#社区应用)
- [手机传图网页和看板应用](#手机网页和看板)
- [演示程序和定时卡片](#演示程序和定时卡片)

## 安装

需要 Python 3.9 或更高版本，并且 `PATH` 中有 `ffmpeg` 和 `ffprobe`。HEIC 和 HEIF 照片需要 `ffmpeg` 7.1 或更高版本，并且编译时启用了 HEVC 支持。不需要安装任何 Python 包。

从源码目录运行：

```bash
git clone https://github.com/ChyiYaqing/PixerTool.git
cd PixerTool
```

也可以用 pip 安装。`draw` 选项会一并安装 Pillow，`pixer.draw`、大多数演示程序和中文文字都需要它：

```bash
pip install "pixertool[draw] @ git+https://github.com/ChyiYaqing/PixerTool"
```

安装后可以使用 `pixer-upload`、`pixer-firmware`、`pixer-web`、`pixer-mcp` 和 `pixer-hub` 命令。

## 发送图片

1. 短按一次电源键，唤醒相框。
2. 连接相框的 Wi-Fi 热点，例如 `Pixer 0939`。
3. 检查连接，然后发送图片：

   ```bash
   python3 pixer_upload.py --probe
   python3 pixer_upload.py photo.jpg
   ```

![PixerTool 上传图片](misc/images/upload-demo.gif)

### 让相框连接你的 Wi-Fi

连着相框热点时，告诉它要加入哪个 2.4 GHz WPA2 网络。然后把电脑切回该网络，查找相框：

```bash
python3 pixer_upload.py --setup-wifi "MyNetwork"
python3 pixer_upload.py --discover
python3 pixer_upload.py photo.jpg --host FRAME_IP
```

下文的 `FRAME_IP` 都指 `--discover` 打印的地址。它扫描本机所在的 `/24` 网络，`--discover NETWORK` 可以扫描其他网络。路由器可能会更换这个地址，最好在路由器里为相框保留固定地址。

### 选项

| 选项 | 作用 |
| --- | --- |
| `--orientation {auto,landscape,portrait}` | 选择方向。`auto` 跟随图片。 |
| `--fit {cover,contain}` | 裁剪图片以填满屏幕（`cover`，默认），或留边显示整张图片。 |
| `--dither METHOD` | 选择把图片转成 16 级灰度的方法，见下一张表。 |
| `--dry-run`、`--output-bin PATH` | 只转换不发送，或保存转换后的数据。 |
| `--min-battery PERCENT` | 电量低于该值时不发送。 |
| `--status` | 打印电量和固件版本。 |
| `--waveform {0-9}` | 重画前不填白。`3` 不闪屏。需要补丁固件。 |
| `--region X,Y,W,H` | 只发送一个矩形，会扩大到对齐 16 像素列且至少 5 KiB。务必加上 `--waveform 3`，否则会先把整屏填白。需要补丁固件。 |
| `--sleep MINUTES` | 让相框关机，最长 2184 分钟，到点后自己开机并连回 Wi-Fi。在此之前无法通过网络唤醒。需要 `PXV` 版补丁固件。 |

| `--dither` | 适合 |
| --- | --- |
| `app` | 与原 App 的输出逐字节相同（默认）。 |
| `floyd-steinberg` | 渐变平滑的照片。 |
| `atkinson` | 大面积平涂和强对比。 |
| `bayer` | 局部更新，因为改动不会影响周围的像素。 |
| `none` | 文字和线条图。 |

## 补丁固件

原厂固件每次上传都会把整屏填白并闪烁。`pixer_firmware.py` 为相框的 MCU 固件打补丁。打过补丁的相框可以：

- 不闪屏重画，也可以只重画一个矩形
- 在相框或路由器重启后，继续接收通过你的 Wi-Fi 发来的图片
- 一直开机。原厂固件在家庭网络中启动 5 分钟后就会关机
- 报告自己重启过，或有另一台电脑发过图，SDK 会据此重新发送整屏
- 休眠指定的时间

在 7.8 英寸相框上，36 KB 的时钟更新约需 0.1 秒发送，随后刷新；不间断地连续发送时，每次约需 0.7 秒。发送整张图片约需 1.4 秒。打过补丁的相框会让显示控制器一直通电、Wi-Fi 一直醒着，请接着 USB 电源使用。

补丁只适用于 Pixer! App 3.06.2 版中的 `pixer.bin`。本仓库不包含这个文件。请从 APK 中提取，并先把相框充电到至少 30%：

```bash
unzip -j Pixer-3.06.2.apk res/raw/pixer.bin
python3 pixer_firmware.py pixer.bin --install --host FRAME_IP --slot 3
```

> [!WARNING]
> 相框有 2 和 3 两个固件槽位。只能写入没有在运行的槽位。如果写入正在运行的槽位时失败，相框可能没有可启动的固件。

如果相框只用原 App 更新过，请使用 `--slot 3`。首次安装之后不必再写 `--slot`：相框会在 `--status` 中报告自己的槽位，工具会写入另一个。

要恢复原厂固件，把 `--install` 换成 `--restore`。原厂固件不报告槽位，请记下工具打印的槽位，下次要用。重启后，它也不再接收通过你的 Wi-Fi 发来的图片。长按电源键 15 秒，再运行一次 `--setup-wifi`。

之后就可以不闪屏发送：

```bash
python3 pixer_upload.py card.png --host FRAME_IP --waveform 3
python3 pixer_upload.py card.png --host FRAME_IP --waveform 3 --region 1400,40,400,120
```

[PROTOCOL.md](PROTOCOL.md)（英文）记录了通信协议、每处补丁和反汇编分析。[IMPOSSIBLE.md](IMPOSSIBLE.md) 列出目前仍做不到的事。

## Python SDK

`Pixer.show()` 会把新图片与本机上次发送的图片比较。局部变化只发送一个矩形，变化超过半屏时重画整屏。

```python
from pixer import Pixer

frame = Pixer.connect(firmware="partial", min_battery=20)  # finds the frame on your network
frame.show("photo.jpg")
frame.show_card("Build #42", badge="PASS", body="All checks passed on main.", progress=1.0)
frame.show_dashboard("Morning", sections=[
    {"title": "Battery", "value": f"{frame.battery()}%"},
    {"title": "Tasks", "items": ["Review the pull request", "Water the plants"]},
])
```

`firmware` 要与相框实际运行的固件一致：`"stock"`（原厂）、`"waveform"`（不闪屏，但只能整屏更新）或 `"partial"`（当前补丁）。

- `show()` 接受文件路径、编码后的图片字节、1872 × 1404 或 1404 × 1872 的 PIL 图片，或打包好的帧。它返回实际发送的更新，类型是 `none`、`region` 或 `full`。
- 不闪屏的更新会留下淡淡的残影。默认情况下，距上次闪屏满 30 分钟后的第一次变化会闪一次，重画整屏。可以用 `full_after` 和 `full_every` 调整。
- `show_regions()` 把分散的变化作为多个矩形分别发送。
- `preview()` 只计算更新，不连接相框。

这个包还有三个模块：

- `pixer.render` 排版文字、卡片和看板。没有 Pillow 时只能绘制 ASCII 字符。
- `pixer.draw` 为 Pillow 提供画布、字体和文字换行。
- `pixer.hal` 用同一个接口输出到相框或 PNG 文件。`SimRenderer` 不需要相框。

完整说明请运行 `python3 -m pydoc pixer`。

> [!NOTE]
> 同一台电脑上的所有工具共用一把锁，以及 `~/.cache/pixer/shown.png` 里的一份屏幕副本。只有 `PXV` 版固件能发现另一台电脑发来的图片。使用其他固件时，请只用一台电脑发送。

## MCP 服务器

`pixer.mcp` 让 AI Agent 在相框上显示文字、卡片、看板和图片。要添加到 Claude Code，请在源码目录中运行：

```bash
claude mcp add pixer -e PIXER_HOST=FRAME_IP -e PIXER_FIRMWARE=partial -- python3 -m pixer.mcp
```

对于 Claude Desktop、Cursor 和其他客户端，请先安装 PixerTool，再添加以下配置：

```json
{
  "mcpServers": {
    "pixer": {
      "command": "pixer-mcp",
      "env": {"PIXER_HOST": "FRAME_IP", "PIXER_FIRMWARE": "partial", "PIXER_MIN_BATTERY": "20"}
    }
  }
}
```

`PIXER_FIRMWARE` 默认是 `partial`。如果相框没有打补丁，请设为 `stock`。没有相框也可以试用：加上 `--sim-dir DIR`，服务器会把 PNG 文件写到该目录。

| 工具 | 用途 |
| --- | --- |
| `pixer_show_text`、`pixer_show_card`、`pixer_show_dashboard`、`pixer_show_image` | 绘制并显示内容。 |
| `pixer_send_region`、`pixer_clear` | 发送一个矩形，或清空屏幕。 |
| `pixer_discover`、`pixer_status`、`pixer_get_screen`、`pixer_plan_update` | 读取状态，或计算更新。 |

Agent 无法刷写固件，也无法设置 Wi-Fi。

服务器默认使用 stdio。加上 `--transport http` 后，它在 `127.0.0.1:8765` 上提供 `POST /mcp`。要监听其他地址，必须用 `--http-token` 或 `PIXER_MCP_TOKEN` 设置令牌。如果客户端使用主机名，或服务器监听 `0.0.0.0`，请在 `--http-allowed-hosts` 中列出客户端使用的主机名和地址。图片工具可以读取服务器所在电脑上的文件，所以只能让可信的客户端连接。全部选项见 `python3 -m pixer.mcp --help`。

## 社区应用

可以[在 PixerHub 浏览应用](https://chyiyaqing.github.io/PixerTool/)，也可以使用命令行：

```bash
python3 -m pixer.hub list
python3 -m pixer.hub preview pixel-garden -o preview.png
python3 -m pixer.hub install pixel-garden
python3 -m pixer.hub run pixel-garden --host FRAME_IP --firmware partial
```

`preview` 只下载一张图片，不运行应用代码。`run` 会检查应用的哈希，首次运行时征求你的同意，再在单独的进程中运行应用，并且不会把相框地址交给它。这个进程不是沙箱，信任一个应用之前请先读它的代码。`python3 -m pixer.hub cron APP --host FRAME_IP` 会打印一行可以放进 crontab 的命令。

要编写应用，请阅读 [hub/CONTRIBUTING.md](hub/CONTRIBUTING.md)（英文）。

## 手机网页和看板

`pixer_web.py` 提供一个网页，同一网络中的任何手机都能用它发送照片：

```bash
python3 pixer_web.py --host FRAME_IP --min-battery 20
```

用手机浏览器打开这台电脑的 8000 端口即可。网页没有密码，请只在可信的网络中运行。

`cmd/pixer_app.py` 是一个看板应用，有日程页和状态页、实时天气，以及可选的网页遥控器。可以先在没有相框的情况下试用：

```bash
python3 cmd/pixer_app.py --sim
python3 cmd/pixer_app.py --host FRAME_IP --live --local-data --city Hangzhou --web-port 8080
```

在 `--live` 模式下，它每 60 秒换一页。`--page-interval 0` 让它停在一页。`--sensor-host` 可以加上大金 G2 空气传感器的读数。

## 演示程序和定时卡片

`examples/` 中的演示程序会在运行期间持续更新相框。大多数需要 Pillow 和中日韩字体，在 Raspberry Pi OS 上是 `fonts-noto-cjk`。

| 脚本 | 显示的内容 |
| --- | --- |
| `clock.py` | 大时钟，每分钟更新，加 `--seconds` 则每秒更新。 |
| `dashboard.py`、`notify.py` | 带最新通知的时钟，以及发送通知的命令。 |
| `progress.py` | 进度条。 |
| `radar.py` | 地图上的实时航班。 |
| `claude_sessions.py` | 你的 Claude Code 会话正在做什么。 |
| `agent_board.py` | 把 Claude Code、Antigravity 和 Codex 会话放在一块看板上。 |
| `celestial.py` | 月亮、星空和二十四节气。 |
| `hal_sim_demo.py` | 用 `SimRenderer` 写出 PNG 文件。不需要相框，也不需要 Pillow。 |

![radar.py 显示成田机场周边：每次只移动一架飞机，移动范围在红色虚线框内](misc/images/radar-demo.gif)

`misc/` 中的脚本每次生成一张图片，适合用 cron 运行。它们用无头 Chrome 或 Chromium 绘制。

| 脚本 | 生成的内容 |
| --- | --- |
| `daily_english.py` | 一句英语，来自你自己的字幕或自带的职场语料。 |
| `news_english.py` | 根据前一晚的 Hacker News 卡片生成的英语卡片。 |
| `github_trending.py`、`hacker_news.py` | 每个项目或每篇文章一张卡片，由本地大模型写摘要。 |
| `inbox_board.py` | 新的 Gmail、GitHub 和 Mattermost 通知。 |
| `morning_brief.py` | 把日历、收件箱和新闻放在一页。 |

每个脚本的选项见 `--help`。`inbox_board.py` 从 `~/.config/pixer` 读取密码和令牌，请对这些文件执行 `chmod 600`。

## 故障排查

| 报错信息 | 处理方法 |
| --- | --- |
| `a different network from 192.168.1.1` | 连接相框热点，或用 `--host` 指定地址。 |
| `probably asleep` | 短按一次电源键，然后重试。 |
| `nothing is listening on port 6000` | 这个地址属于其他设备，通常是路由器。用 `--host` 指定相框的地址。 |
| `Pixer closed the connection after #TEST#` | 原厂固件在你的 Wi-Fi 中重启后会这样。长按电源键 15 秒，再运行一次 `--setup-wifi`。补丁固件已解决这个问题。 |
| `connection to Pixer was lost` | 上传时 Wi-Fi 断开了。重新发送图片。 |
| `did not acknowledge completion` | 数据已经送达。先看一眼相框，再决定是否重发。 |

电源键有三种用法：

- 短按：开机。
- 长按 5 秒：重启。
- 长按 15 秒：清除 Wi-Fi 设置，回到热点模式。

如果按键没有反应，请使用针孔复位。

## 开发

```bash
python3 -m unittest discover -s tests
```

CI 会在 Python 3.9 和 3.13 上运行同样的测试。

## 许可证

[MIT](LICENSE)。PixerTool 供相框的所有者使用。它不包含原 App 的任何代码，与 Pixer 的制造商也没有关系。
