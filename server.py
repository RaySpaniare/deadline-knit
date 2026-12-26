# -*- coding: utf-8 -*-
'''
@File    :   server.py
@Time    :   2026-12-26
@Desc    :   在 Fly.io Sprites 上运行的个人 GitHub 待办代理。代理仅从预配置仓库
             的 GitHub issues API 读取公开给当前连接器的 Issue 和 Pull Request，
             识别标题及正文中明确指定的日期、优先级标签、停滞时长和自己的任务。
             通过比对预计截止日与 UTC 当前日期，输出排序依据、待办分组及可点击
             链接。代理只允许固定仓库和 GET 方法，避免向访客开放任意请求路由。
             连接器凭据驻留在 Fly 网关。本地演示使用内置合成任务及固定时钟以复现
             结果，用户对任务的暂存或恢复保存在访问者自己的浏览器中。
@Notice  :   Python 3.13 标准库。本地默认演示，Sprite 使用 --mode gateway 和仓库参数启动。
'''
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
DUE = re.compile(r"\b(?:due|deadline)\s*[:=]?\s*(\d{4}-\d{2}-\d{2})\b", re.I)
CACHE_SECONDS = 60


def fixture() -> list[dict]:
    # 模拟的 GitHub 响应字段；演示时不发外网请求。
    data = [
        (27, "Decide whether to backfill the rain-gauge archive", "Due: 2026-12-25", "P0", "2026-12-24", False, "you"),
        (41, "Review the December station manifest", "Deadline: 2026-12-27", "review", "2026-12-25", True, "you"),
        (38, "Confirm unit conversions with the field team", "", "blocked", "2026-12-13", False, "sam"),
        (49, "Write a handoff for the seasonal QA run", "Due: 2026-12-30", "documentation", "2026-12-23", False, "you"),
        (52, "Group duplicate sensor warnings", "", "enhancement", "2026-12-26", False, "alex"),
    ]
    return [
        {
            "number": number, "title": title, "body": body,
            "labels": [{"name": label}], "updated_at": f"{updated}T12:00:00Z",
            "assignees": [{"login": owner}], "pull_request": {} if pull else None,
        }
        for number, title, body, label, updated, pull, owner in data
    ]


def task_cards(items: list[dict], today: date, owner: str, repo: str, mode: str) -> list[dict]:
    cards = []
    for item in items:
        number = int(item["number"])
        pull = item.get("pull_request") is not None
        due = None
        for match in DUE.finditer(f"{item.get('title', '')}\n{item.get('body') or ''}"):
            try:
                due = date.fromisoformat(match[1])
                break
            except ValueError:
                continue
        labels = sorted({str(label["name"]).casefold() for label in item.get("labels", []) if isinstance(label, dict)})
        assignees = [str(entry["login"]).casefold() for entry in item.get("assignees", [])]
        mine = bool(owner and owner.casefold() in assignees)
        updated = date.fromisoformat(item["updated_at"][:10])
        days_left = (due - today).days if due else None
        age = max(0, (today - updated).days)
        blocked = "blocked" in labels
        critical = bool({"p0", "priority: critical", "urgent"}.intersection(labels))
        if days_left is not None and days_left < 0:
            lane, detail = "Now", f"Overdue by {-days_left}d"
        elif critical or (days_left is not None and days_left <= 1):
            lane, detail = "Now", f"Due in {days_left}d" if days_left is not None else "Critical priority label"
        elif blocked:
            lane, detail = "Waiting", "Blocked label"
        elif due or mine or pull:
            lane = "Next"
            detail = f"Due in {days_left}d" if due else "Assigned to you" if mine else "Open pull request"
        else:
            lane, detail = "Waiting", f"No update in {age}d" if age >= 7 else "No explicit deadline"
        cards.append({
            "number": number, "title": str(item["title"]), "kind": "Pull request" if pull else "Issue",
            "lane": lane, "why": detail, "due": due.isoformat() if due else None,
            "updated_days": age, "mine": mine, "labels": labels,
            "url": f"https://github.com/{repo}/{'pull' if pull else 'issues'}/{number}" if mode == "gateway" else None,
            "_priority": ({"Now": 0, "Next": 1, "Waiting": 2}[lane], days_left if due else 999, not mine, -age, number),
        })
    return [{key: value for key, value in card.items() if key != "_priority"}
            for card in sorted(cards, key=lambda card: card["_priority"])]


class Source:
    def __init__(self, mode: str, repo: str, owner: str, mock_url: str):
        self.mode = mode
        self.repo = repo
        self.owner = owner
        self.mock_url = mock_url
        self.cache_until = 0.0
        self.cache = None
        self.lock = Lock()

    def github(self) -> list[dict]:
        if self.mock_url:
            gateway = self.mock_url
        else:
            binary = shutil.which("sprite-env")
            if binary is None:
                raise RuntimeError("sprite-env connector discovery is available inside a Sprite")
            proc = subprocess.run(
                [binary, "connectors", "find", "github"], timeout=8,
                check=True, capture_output=True, text=True, encoding="utf-8",
            )
            result = json.loads(proc.stdout)
            if result.get("match") != "connected":
                raise RuntimeError("The Sprite has no allowed GitHub connector")
            gateway = result["connector"]["gateway_base_url"]

        rows = []
        for page in range(1, 4):
            url = f"{gateway.rstrip('/')}/repos/{self.repo}/issues?state=open&per_page=100&page={page}"
            request = Request(url, headers={"Accept": "application/vnd.github+json"})
            with urlopen(request, timeout=10) as response:
                content = response.read(4_000_001)
            if len(content) > 4_000_000:
                raise RuntimeError("GitHub response exceeded the request budget")
            batch = json.loads(content)
            if not isinstance(batch, list):
                raise RuntimeError("GitHub connector returned an unexpected response")
            rows.extend(batch)
            if len(batch) < 100:
                break
        return rows

    def brief(self) -> dict:
        with self.lock:
            now = monotonic()
            if self.cache and now < self.cache_until:
                return self.cache
            demo = self.mode == "demo"
            today = date(2026, 12, 26) if demo else datetime.now(timezone.utc).date()
            mode_label = "fixture" if demo else "mock-gateway" if self.mock_url else "sprite-connector"
            self.cache = {
                "repository": self.repo, "as_of": today.isoformat(), "source": mode_label,
                "tasks": task_cards(fixture() if demo else self.github(), today, self.owner, self.repo, self.mode),
                "max_items": 300,
            }
            self.cache_until = monotonic() + CACHE_SECONDS
            return self.cache


def handler_for(source: Source):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                content = (ROOT / "index.html").read_bytes()
                self.send(200, "text/html; charset=utf-8", content)
                return
            if path == "/health":
                self.send_json(200, {"status": "ok", "mode": source.mode})
                return
            if path != "/api/brief":
                self.send_json(404, {"error": "Route not found"})
                return
            try:
                self.send_json(200, source.brief())
            except (HTTPError, URLError, subprocess.SubprocessError, RuntimeError, ValueError, KeyError):
                self.send_json(502, {"error": "GitHub connector could not supply the brief. Check Sprite access."})

        def send_json(self, status: int, data: dict):
            self.send(status, "application/json; charset=utf-8", json.dumps(data).encode("utf-8"))

        def send(self, status: int, kind: str, content: bytes):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(content)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a read-only personal GitHub issue brief")
    parser.add_argument("--mode", choices=["demo", "gateway"], default="demo")
    parser.add_argument("--repo", default="deadline-knit/workbench")
    parser.add_argument("--owner", default="you")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--mock-gateway", default="", help="Loopback-only mock for connector integration tests")
    args = parser.parse_args()
    if not REPOSITORY.fullmatch(args.repo) or any(part in {".", ".."} for part in args.repo.split("/")):
        parser.error("Repository must be owner/name")
    if args.mock_gateway:
        parsed = urlparse(args.mock_gateway)
        if args.mode != "gateway" or parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.username:
            parser.error("--mock-gateway is reserved for loopback HTTP integration tests")
    source = Source(args.mode, args.repo, args.owner, args.mock_gateway)
    with ThreadingHTTPServer((args.host, args.port), handler_for(source)) as server:
        print(f"Deadline Knit at http://{args.host}:{args.port} ({args.mode})", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
