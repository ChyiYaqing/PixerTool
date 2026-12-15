# Indoor Air · 室内空气

将刷有 OpenIoT 的大金 G2（BRY88AB151K）接入 Pixer Hub，显示 CO₂、温度、相对湿度、PM2.5、PM10 和 TVOC。左侧山林固定，右侧顶部显示判读来源和时钟。时钟与六项读数右对齐，日期与星期放在单位栏上方。

## 当前时间与数据刷新

- **右上角**显示渲染画面时的时分、月日和星期。时钟随画面更新，电子纸停止刷新后会保留最后一帧。
- **数据刷新**显示 Hub 最近一次收到有效读数的时分秒，取数后才开始模型判读。部分有效时标注「缺测」。没有有效读数时保留上次成功时间，跨日补上月日，从未成功则显示 `--:--:--`。应用只在本机数据目录按传感器分别保存这一时间戳。
- 两处都使用 `utc_offset_hours`，默认值为 `8`，范围为 −12 到 14。

## 本地预览与安装

在仓库根目录运行，使用已安装 Pillow 10.1 或更高版本的 Python。预览采用固定样例，不访问设备。系统缺少中文字体时会显示英文。

```sh
python3 -m pixer.hub check hub/apps/indoor-air --out-png /tmp/indoor-air.png
python3 -m pixer.hub build --apps-dir hub/apps --out-dir hub/site --template-dir hub/template
python3 -m pixer.hub install indoor-air --catalog hub/site
```

## 连接实机

将示例中的 `sensor` 改为传感器的 Bonjour 主机名或内网 IPv4 地址，将 `frame` 改为相框地址。首次运行时核对应用包哈希并确认。第一条运行命令将实时读数保存为 PNG，第二条将画面发往支持局刷的相框，每次上传后等待 60 秒再采集，按 Ctrl+C 停止。

```sh
sensor=bry88ax151k-abcdef.local
frame=192.168.1.42
python3 -m pixer.hub run indoor-air --set sensor_host="$sensor" --sim-dir sim_output/indoor-air
python3 -m pixer.hub run indoor-air --set sensor_host="$sensor" --host "$frame" \
  --firmware partial --no-flash --multi-region --every 60
```

- `--multi-region` 将时钟、读数、数据刷新时间中有变化的数字分块发送。日期、箭头和各项等级也只在变化时更新。固件要求每块至少 5 KiB，横向按 16 像素对齐，数字周围会带少量留白。每块单独等待相框确认。
- 画面相同则跳过。拆分超过 16 块或会增加像素传输量时沿用单块方案。首次无缓存或传输中断丢失缓存后，下一次会用完整画面恢复同步。去掉 `--no-flash` 可恢复定期全刷清除残影的行为。原厂固件请用 `--firmware stock` 并去掉 `--no-flash --multi-region`。
- `sensor_host` 默认值 `openiot.local` 是示例地址。传感器和模型地址均只接受 `.local` 主机名或私有 IPv4 地址。设备和运行 Hub 的主机需能通过局域网互通。
- 如需按整分钟触发，可用 `python3 -m pixer.hub cron indoor-air --set sensor_host="$sensor" --host "$frame" --firmware partial --no-flash --multi-region` 生成每分钟执行的 crontab 行。与常驻循环二选一。采集、判读和传输会有数秒延迟。

## 用局域网模型判读

默认只在本机按下表对照。要启用 AI，将下面的 `m4.local` 改为模型服务器的主机名或内网地址。服务应支持 OpenAI 兼容的结构化输出，实测使用 llama.cpp 和 `qwen4-35b-a3b`。

```sh
python3 -m pixer.hub run indoor-air --set sensor_host="$sensor" --host "$frame" \
  --set llm_host=m4.local --set model=qwen4-35b-a3b \
  --firmware partial --no-flash --multi-region --every 60
```

每次采集后，应用通过 HTTP 向指定主机的 `8080/v1/chat/completions` 发送有效指标的名称、屏幕显示精度下的数值、单位和分档区间。不会发送传感器原始响应、设备标识或 Wi-Fi 信息。模型返回逐项判断，全部与本地对照一致时显示 AI。模型超时、响应无效、与本地结果不符或未配置模型时显示 LOCAL。没有有效数据时跳过请求，来源显示 `--`。画廊预览始终离线。

## 如何看即时等级

**Excellent > Good > Moderate > Poor > Severe** 由优到差。右侧英文标签按本看板的分档表判定，左侧参考线单独控制箭头。读数高于参考范围显示 ↑，低于范围显示 ↓。例如 CO₂ 为 940 ppm 时分档为 Moderate，仍低于左侧 1000 ppm 参考线，无箭头。缺测时清空该行的标签和箭头。

| 指标 | Excellent | Good | Moderate | Poor | Severe |
| --- | --- | --- | --- | --- | --- |
| CO₂ (ppm) | <600 | 600–800 | 801–1000 | 1001–1500 | >1500 |
| 温度 (°C) | 20–24 | 18–26 | 16–28 | 12–32 | 其余 |
| 相对湿度 (%) | 40–55 | 35–60 | 30–65 | 20–75 | 其余 |
| PM2.5 (µg/m³) | ≤12 | 13–35 | 36–55 | 56–150 | >150 |
| PM10 (µg/m³) | ≤15 | 16–45 | 46–120 | 121–195 | >195 |
| TVOC 估算值 (µg/m³) | ≤300 | >300 至 500 | >500 至 1000 | >1000 至 3000 | >3000 |

按屏幕显示精度从左到右选首个匹配区间。CO₂、温湿度及 PM2.5 沿用用户提供的分级表。PM10 借用[欧洲环境署小时浓度分界](https://airindex.eea.europa.eu/AQI/)，将最高两档合并，采用本看板的英文标签。各项均为即时对照，不能用于健康风险判断或认定达标。

**TVOC** 主读数保留 G2 的 ppb，箭头沿用 300 ppb 设备参考线。下方的 ≈ 值按本看板指定的室内混合气系数估算，`µg/m³ ≈ ppb × 4.5`。本地和 M4 使用同一估算浓度分档，例如 470 ppb 约为 2115 µg/m³，对应 Poor。该系数取决于混合气假设，不适用于所有气体或传感器。

## 箭头参考线

| 指标 | 参考范围 | 屏幕缩写及依据 |
| --- | --- | --- |
| CO₂ | < 1000 ppm | UBA · [德国室内空气委员会通风参考](https://www.umweltbundesamt.de/sites/default/files/medien/4031/bilder/dateien/0_hygienic_guide_values_20220704_en.pdf) |
| 温度 | 18–24 °C | UK · [英国居家温度研究综述](https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/905837/heat-energy-efficiency-smart-technology-health-evidence-review.pdf#page=28)中的一般舒适参考，受气候和人群影响 |
| 相对湿度 | 30–50% | EPA · [美国环保署居家理想湿度](https://www.epa.gov/mold/brief-guide-mold-moisture-and-your-home) |
| PM2.5 | ≤ 15 µg/m³ | WHO 24h · [世卫组织 2021 年 24 小时指南值](https://www.who.int/teams/environment-climate-change-and-health/air-quality-and-health/health-impacts/types-of-pollutants) |
| PM10 | ≤ 45 µg/m³ | WHO 24h · [世卫组织 2021 年 24 小时指南值](https://www.who.int/teams/environment-climate-change-and-health/air-quality-and-health/health-impacts/types-of-pollutants) |
| TVOC | ≤ 300 ppb | G2 · 沿用 OpenIoT 1.0.0 管理页绿色分档，仅代表本设备刻度 |

**WHO 24h** 标明参考线的统计时长。看板每分钟只对照最新读数，没有计算 24 小时均值。[WHO 对短期指南值](https://cdn.who.int/media/docs/default-source/air-pollution-documents/air-quality-and-health/m1_intro-ambient-ap.pdf#page=17)还规定了全年第 99 百分位条件。[德国环境署的 TVOC 说明](https://www.umweltbundesamt.de/en/topics/health/commissions-working-groups/german-committee-on-indoor-air-guide-values)也指出总量无法单独用于健康评估。

## 数据与故障处理

每次渲染通过 HTTP 向设备的 `/api/v1/command` 发送一次只读的 MessagePack `status.get` 请求。已在 OpenIoT 1.0.0 普通版上验证。仅支持允许免登录读取状态的设备。仅在可信局域网使用，应用不存储设备响应，也不上传到云端。

按设备的有效标记、单位和采样年龄逐项检查。默认有效期 20 秒，PM2.5 和 PM10 优先使用设备返回的 `max_age_ms`。预热、过期或异常的项目显示 `--`，其他项目照常更新。连接失败、鉴权失败或响应无法解析时显示「离线」，下次刷新自动重试。实机模式不会回退到样例数据。
