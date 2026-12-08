#!/usr/bin/env python3
"""Show GitHub Trending on the frame, one project per card, summarised from its README by a local LLM.

  prepare DIR    fetch today's trending list, summarise each README, render DIR/01.png ...
  next DIR       print the next card's path, cycling through the day's cards
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from daily_english import CHROME, render

TRENDING = "https://github.com/trending?since=daily"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
LLM = "http://localhost:8080"
MODEL = "qwen4-35b-a3b"
OLLAMA_MODEL = "gemma4:12b"
COUNT = 10
README_CHARS = 6000
SCHEMA = {
    "type": "object",
    "properties": {
        "tagline": {"type": "string"},
        "points": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 3},
    },
    "required": ["tagline", "points"],
}
SYSTEM = "你为电子墨水屏写 GitHub 项目简介。只依据给出的 README，不要评价 README 本身，不要编造。"
ASK = ("用简体中文介绍这个项目：tagline 一句话说清它是什么（不超过 30 字）；"
       "points 2–3 条亮点或用途（每条不超过 28 字）。")


def get(url: str, headers: Optional[dict] = None, data: Optional[bytes] = None, timeout: float = 30) -> bytes:
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"unsupported URL scheme: {scheme!r}")
    request = urllib.request.Request(url, data, {"User-Agent": "pixer-trending", **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise ValueError(f"response from {url} exceeded {MAX_RESPONSE_BYTES} bytes")
    return payload


def text(fragment: str) -> str:
    """Tags stripped, entities decoded, whitespace collapsed."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def parse_trending(page: str) -> list[dict]:
    repos = []
    for article in re.findall(r'<article class="Box-row">(.*?)</article>', page, re.S):
        name = re.search(r'<h2[^>]*>.*?href="/([^"/]+/[^"/]+)"', article, re.S)
        if not name:
            continue
        description = re.search(r"<p class=[^>]*>(.*?)</p>", article, re.S)  # not the icons' <path>
        language = re.search(r'itemprop="programmingLanguage">([^<]+)<', article)
        stars = re.search(r'/stargazers"[^>]*>.*?</svg>\s*([\d,]+)', article, re.S)
        today = re.search(r"([\d,]+) stars today", article)
        repos.append({
            "name": name.group(1),
            "description": text(description.group(1)) if description else "",
            "language": language.group(1).strip() if language else "",
            "stars": stars.group(1) if stars else "?",
            "today": today.group(1) if today else "?",
        })
    if not repos:
        raise RuntimeError("no repositories found; the trending page layout may have changed")
    return repos


def clean_readme(body: str) -> str:
    """The prose of a README: code, images, badges and HTML tags removed, cut to README_CHARS."""
    body = re.sub(r"```.*?```", "", body, flags=re.S)
    body = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body)
    body = re.sub(r"<[^>]+>", "", body)
    return re.sub(r"\n\s*\n+", "\n\n", body)[:README_CHARS]


def readme(name: str) -> str:
    raw = get(f"https://api.github.com/repos/{name}/readme", {"Accept": "application/vnd.github.raw"})
    return clean_readme(raw.decode("utf-8", "replace"))


def chat(llm: str, model: str, system: str, user: str, schema: dict, temperature: float = 0.2,
         timeout: float = 300):
    """The JSON reply of an OpenAI-compatible server (llama.cpp, Ollama), constrained to the schema."""
    body = {
        "model": model, "temperature": temperature, "reasoning_effort": "none",
        "response_format": {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    base = llm.rstrip("/")
    endpoint = f"{base}/chat/completions" if base.endswith("/v1") else f"{base}/v1/chat/completions"
    reply = get(endpoint, {"Content-Type": "application/json"}, json.dumps(body).encode(), timeout)
    parsed = json.loads(reply)
    if not isinstance(parsed, dict):
        raise ValueError("LLM server did not return a JSON object")
    choices = parsed.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        error = parsed.get("error")
        raise ValueError(f"LLM server returned no choices ({error})" if error else "LLM server returned no choices")
    message = choices[0].get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ValueError("LLM server returned empty or non-text message content")
    return json.loads(content)


def summarise(readme_text: str, llm: str, model: str) -> dict:
    # Without the schema the model tends to critique the README instead of describing the project.
    summary = chat(llm, model, SYSTEM, f"<readme>\n{readme_text}\n</readme>\n\n{ASK}", SCHEMA)
    if not isinstance(summary, dict) or not isinstance(summary.get("tagline"), str) \
            or not isinstance(summary.get("points"), list) or not all(isinstance(p, str) for p in summary["points"]):
        raise ValueError("the model's reply does not match the schema")
    points = [p.strip() for p in summary["points"][:3] if p.strip()]
    if not summary["tagline"].strip() or not points:
        raise ValueError("the model returned an empty summary")
    return {"tagline": summary["tagline"].strip(), "points": points}


def card_page(repo: dict, rank: int, total: int, day: dt.date, model: str) -> str:
    owner, name = repo["name"].split("/", 1)
    size = min(120, int(1690 / (max(len(name), 1) * 0.56)))  # a long name shrinks to stay on one line
    summary = repo.get("summary")
    if summary:
        tagline = html.escape(summary["tagline"])
        points = "".join(f"<li>{html.escape(p)}</li>" for p in summary["points"])
        english = html.escape(repo["description"])
        credit = f"摘要由 {html.escape(model)} 根据 README 生成"
    else:
        tagline, points, english = html.escape(repo["description"] or "（没有简介）"), "", ""
        credit = "未能生成摘要，显示项目原简介"
    meta = " · ".join(filter(None, [html.escape(repo["language"]), f"★ {html.escape(repo['stars'])}"]))
    return f"""<!doctype html><html lang="zh"><head><meta charset="utf-8"><style>
      body {{ margin:0; width:1872px; height:1404px; background:#fff; color:#111; box-sizing:border-box;
             padding:70px 100px 64px; display:flex; flex-direction:column;
             font-family:"Helvetica Neue","PingFang SC","Noto Sans CJK SC",sans-serif; }}
      header {{ display:flex; justify-content:space-between; font-size:34px; color:#555;
               border-bottom:4px solid #111; padding-bottom:20px; }}
      header b {{ color:#111; }}
      .owner {{ font-size:50px; color:#555; margin-top:60px; }}
      .name {{ font-size:{size}px; font-weight:700; line-height:1.1; white-space:nowrap; margin-top:6px; }}
      .tagline {{ font-size:62px; font-weight:600; line-height:1.35; margin-top:56px; }}
      ul {{ margin:36px 0 0; padding:0; list-style:none; }}
      li {{ font-size:44px; line-height:1.45; margin-bottom:18px; padding-left:44px; position:relative; }}
      li::before {{ content:""; position:absolute; left:4px; top:24px; width:16px; height:16px; background:#111; }}
      .english {{ font-size:30px; color:#555; line-height:1.4; margin-top:auto; display:-webkit-box;
                 -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }}
      footer {{ display:flex; justify-content:space-between; align-items:baseline; margin-top:24px;
               border-top:2px solid #bbb; padding-top:22px; font-size:34px; color:#555; }}
      .today {{ font-size:46px; font-weight:700; color:#111; }}
      .credit {{ font-size:26px; color:#777; }}
    </style></head><body>
      <header><span><b>GitHub Trending</b> · {day.month}月{day.day}日</span><span>第 {rank} / {total} 名</span></header>
      <div class="owner">{html.escape(owner)} /</div>
      <div class="name">{html.escape(name)}</div>
      <div class="tagline">{tagline}</div>
      <ul>{points}</ul>
      <div class="english">{english}</div>
      <footer><span>{meta}　<span class="credit">{credit}</span></span>
              <span class="today">+{html.escape(repo["today"])} 今日</span></footer>
    </body></html>"""


def write_card_set(
    directory: Path,
    pages: list[str],
    metadata: dict,
    chrome: str,
    render_fn: Callable[[str, Path, str], None] = render,
) -> None:
    """Render numbered card PNGs and cards.json into a staging folder, then swap it into directory."""
    target = directory.resolve()
    fresh = target.with_name(target.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    for rank, page in enumerate(pages, 1):
        render_fn(page, fresh / f"{rank:02}.png", chrome)
    (fresh / "cards.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=1), encoding="utf-8")
    swap_in(fresh, target)


def prepare(directory: Path, llm: str, model: str, chrome: str, day: dt.date) -> list[dict]:
    repos = parse_trending(get(TRENDING).decode("utf-8", "replace"))[:COUNT]
    for repo in repos:
        try:
            repo["summary"] = summarise(readme(repo["name"]), llm, model)
        except Exception as exc:  # noqa: BLE001
            # Whatever goes wrong for one project (no README, a sleeping LLM server, a malformed
            # reply) costs that project its summary, not the day its cards.
            print(f"{repo['name']}: no summary ({exc})", file=sys.stderr)
    # Render into a fresh folder, then swap it in, so a failed run keeps the last good cards.
    pages = [card_page(repo, rank, len(repos), day, model) for rank, repo in enumerate(repos, 1)]
    write_card_set(directory, pages, {"day": day.isoformat(), "repos": repos}, chrome, render)
    return repos


def swap_in(fresh: Path, directory: Path) -> None:
    """Replace directory with fresh; if the swap fails, put the old directory back."""
    target = directory.resolve()
    old = target.with_name(target.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if target.exists():
        target.rename(old)
    try:
        fresh.rename(target)
    except OSError:
        if old.exists():
            old.rename(target)
        raise
    shutil.rmtree(old, ignore_errors=True)


def next_card(directory: Path) -> Path:
    cards = sorted(directory.glob("[0-9][0-9].png"))
    if not cards:
        raise RuntimeError(f"no cards in {directory}; run prepare first")
    pointer = directory / "next"
    index = 0
    if pointer.is_file():
        try:
            index = int(pointer.read_text(encoding="utf-8").strip()) % len(cards)
        except ValueError:
            index = 0
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=pointer.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as sink:
            sink.write(str((index + 1) % len(cards)))
        os.replace(tmp, pointer)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return cards[index]


def add_llm_args(parser: argparse.ArgumentParser, default_llm: str | None = LLM) -> None:
    server = parser.add_mutually_exclusive_group()
    default_help = f"default: {default_llm}" if default_llm is not None else "off by default"
    server.add_argument("--llm", help=f"OpenAI-compatible LLM server ({default_help})")
    server.add_argument("--ollama", help=f"deprecated alias for --llm (model defaults to {OLLAMA_MODEL})")
    parser.add_argument("--model", help=f"model name (default: {MODEL})")


def llm_config(args: argparse.Namespace, default_llm: str | None = LLM) -> tuple[str | None, str]:
    if args.ollama is not None:
        return args.ollama, OLLAMA_MODEL if args.model is None else args.model
    return (default_llm if args.llm is None else args.llm), (MODEL if args.model is None else args.model)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["prepare", "next"])
    parser.add_argument("directory", type=Path)
    add_llm_args(parser)
    parser.add_argument("--chrome", default=CHROME, help="Chrome or Chromium binary")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "next":
            print(next_card(args.directory))
            return 0
        llm, model = llm_config(args)
        for rank, repo in enumerate(prepare(args.directory, llm, model, args.chrome, dt.date.today()), 1):
            print(f"{rank:2} {repo['name']}: {repo.get('summary', {}).get('tagline', '(no summary)')}")
        return 0
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
