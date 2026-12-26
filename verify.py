# -*- coding: utf-8 -*-
'''
@File    :   verify.py
@Time    :   2026-12-26
@Desc    :   测试 Deadline Knit 的真实 HTTP 入口、任务排序和公开的演示行为。
             在独立的回环地址服务器模拟 GitHub 连接器，检查请求只读取预配置仓库的
             公开接口并且没有 Authorization 头，同时检查两次读取命中缓存。
             不请求第三方服务，不需要连接器凭据，也不会创建 Sprites 资源。
@Notice  :   Python 3.13 标准库，两个服务都监听操作系统分配的临时回环端口。
'''
import json
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import urlopen

from server import Source, fixture, handler_for, task_cards


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def get(base, path):
    with urlopen(base + path, timeout=3) as response:
        return json.load(response)


def main():
    records = []

    class Gateway(BaseHTTPRequestHandler):
        def do_GET(self):
            records.append((self.path, self.headers.get("Authorization")))
            blob = json.dumps(fixture()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(blob)))
            self.end_headers()
            self.wfile.write(blob)

    gateway, gateway_url = serve(Gateway)
    demo, demo_url = serve(handler_for(Source("demo", "test/demorepo", "you", "")))
    agent, agent_url = serve(handler_for(Source("gateway", "test/mocked", "you", gateway_url)))
    try:
        assert get(demo_url, "/health") == {"status": "ok", "mode": "demo"}
        brief = get(demo_url, "/api/brief")
        assert brief["source"] == "fixture" and len(brief["tasks"]) == 5
        assert [task["lane"] for task in brief["tasks"]] == ["Now", "Now", "Next", "Waiting", "Waiting"]
        assert brief["tasks"][0]["why"] == "Overdue by 1d"
        assert all(task["url"] is None for task in brief["tasks"])
        assert get(agent_url, "/health")["mode"] == "gateway"
        connected = get(agent_url, "/api/brief")
        assert connected["source"] == "mock-gateway" and len(connected["tasks"]) == 5
        assert get(agent_url, "/api/brief") == connected
        assert records == [("/repos/test/mocked/issues?state=open&per_page=100&page=1", None)]
        assert all(task["url"].startswith("https://github.com/test/mocked/") for task in connected["tasks"])
        try:
            get(agent_url, "/api/brief/../../secret")
        except HTTPError as error:
            assert error.code == 404
        else:
            raise AssertionError("Unknown route unexpectedly returned data")
        sample = fixture()
        sample[0]["body"] = "Due: 2026-02-31 or deadline 2026-12-31"
        parsed = next(task for task in task_cards(sample, date(2026, 12, 26), "you", "test/repo", "demo") if task["number"] == 27)
        assert parsed["due"] == "2026-12-31"
    finally:
        for server in (agent, demo, gateway):
            server.shutdown()
            server.server_close()
    print("OK: demo, triage, date parsing, connector HTTP, credential boundary, cache, and unknown route")


if __name__ == "__main__":
    main()
