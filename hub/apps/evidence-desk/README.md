# Evidence Desk · 证据桌

**先看证据，再判断改动是否成立。** 有两张截图时，用同一块像素区域做前后对照；
没有截图时，展开同一条用例在两个版本上的实测值。右侧或底部单列尚未验证的事项。
所有测试结果和未验证项均由提交者提供，应用不运行代码、不读会话、不联网。

One 1872 × 1404, 16-gray proof sheet. It **displays**, not independently
verifies, a supplied claim, results and explicitly unverified items. The image
difference is measured locally; it does not determine correctness.

## Try it without a device

From the repository root with Python 3.9+ and Pillow 10.1+:

```sh
python -m pixer.hub check hub/apps/evidence-desk --out-png proof.png
python -m unittest discover -s tests -p 'test_evidence_desk.py'
```

The preview uses a synthetic map with deliberately clipped text on the left.
It never reads a live bundle. For the test-only example, build and install into
a **temporary** Hub home in this shell, not your usual one:

```sh
work=$(mktemp -d)
export PIXER_HUB_HOME="$work/home" PIXER_HUB_CONFIG="$work/config"
mkdir "$work/apps"
cp -R hub/apps/evidence-desk "$work/apps/"
python -m pixer.hub build --apps-dir "$work/apps" --out-dir "$work/site"
python -m pixer.hub install evidence-desk --catalog "$work/site"
data="$PIXER_HUB_HOME/data/evidence-desk"
mkdir -p "$data"
cp hub/apps/evidence-desk/sample.json "$data/review.json"
python -m pixer.hub run evidence-desk --sim-dir "$work/frames" --set language=en
```

Review the app and the package hash before approving it at the Hub prompt.
Labels default to Chinese when a local CJK font is present, otherwise English.
Use `--set language=zh` or `--set language=en` to override. Chinese text needs a
local font such as Noto Sans CJK on Linux; report text is not translated.

## 本地接入 / Live input

在本机由人或 CI 生成一份 `review.json`，写入
`${PIXER_HUB_HOME:-$HOME/.local/share/pixer/hub}/data/evidence-desk/`。
下例是**虚构演示**。接入真实结果时替换所有字段并移除 `demo`。仅写文件不会刷新屏幕，
更新后重新运行 Hub；先用 `--sim-dir` 查看效果。

```json
{
  "demo": true,
  "recorded_at": "2026-10-18T09:40:00Z",
  "claim": "超时重试不再重复创建订单",
  "before": "build-71",
  "after": "build-72",
  "checks": [
    {"name":"首次请求超时", "before":"fail", "after":"pass", "observed":["写入 2 笔","写入 1 笔"]},
    {"name":"两个客户端并发重试", "before":"fail", "after":"pass", "observed":["写入 2 笔","写入 1 笔"]},
    {"name":"新订单使用不同的键", "before":"pass", "after":"pass", "observed":["新增 1 笔","新增 1 笔"]},
    {"name":"一小时后重试", "before":"skip", "after":"fail", "observed":["未执行","写入 2 笔"]}
  ],
  "unverified": ["服务重启后再次提交", "旧版客户端兼容性"]
}
```

The review is one UTF-8 JSON object (≤16 KiB). Use short, single-line fields:

- `claim` (1–52 characters), `before` and `after` revision labels (1–16),
  `recorded_at` in UTC as above. Optional `demo: true` marks synthetic reports.
- `checks`: 1–4 uniquely named checks (name ≤28). Both outcomes on each row
  must be `pass`, `fail`, `skip` or `unknown`. Only **after** passes count
  toward the displayed fraction; skipped and unknown checks stay visible.
  Without screenshots, an optional `observed` pair (≤28 characters each) shows
  the actual before/after readings, not a rephrased verdict.
- `unverified`: required list of 0–3 items (≤36 each). An empty list means
  “none reported”, **not** full coverage. Unknown keys and duplicates are errors.

### 同像素截图对照 / Local PNG pair

To add screenshots, omit all `observed` fields. Prepare two PNGs with identical
dimensions and layout origin. Keep the fields above, add `images` with the exact
SHA-256 of each file, and optionally set `crop: [x, y, width, height]` in **source**
pixels from the top left. For example, with both files already in the data
directory and a matching report (without `observed`):

```sh
cd "$data"
python - <<'PY'
from pathlib import Path
import hashlib, json
review = Path("review.json")
report = json.loads(review.read_text(encoding="utf-8"))
report["images"] = {
    side: hashlib.sha256(Path(side + ".png").read_bytes()).hexdigest()
    for side in ("before", "after")
}
# Optional for screenshots at least 968 × 536: report["crop"] = [120, 80, 848, 456]
tmp = Path("review.next")
tmp.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
tmp.replace(review)
PY
```

Publish both PNGs first, then the JSON. The hashes catch stale or mixed updates,
not fabricated evidence. The app uses only `review.json`, `before.png` and
`after.png` under the Hub-provided data directory on POSIX hosts. It rejects
links, special files, unequal dimensions, bad hashes and out-of-bounds crops.
PNGs must be single-frame, ≤4 MiB each, ≤4096 px per side and ≤8 million pixels.
Transparency is composited on white. Both samples are centered, never enlarged,
and reduced together only if needed to fit 848 × 456. Change counts compare
the displayed grayscale samples after resizing and quantization, excluding padding.
If `images` is absent, even stale PNGs are ignored. Missing or invalid inputs
fail the run rather than showing a demo; a physical panel may retain its last
frame, so check the printed report timestamp. Keep private data off shared screens.
