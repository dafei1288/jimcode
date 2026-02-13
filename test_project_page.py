#!/usr/bin/env python3
"""Project page WebSocket flow smoke test."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from urllib import request

import websockets


def _create_project(base_url: str, timeout: float) -> str:
    with request.urlopen(f"{base_url.rstrip('/')}/project/new", timeout=timeout) as resp:
        final_url = resp.geturl()
    project_id = final_url.rstrip("/").split("/")[-1]
    if not project_id or project_id == "new":
        raise RuntimeError(f"failed to parse project id from redirect url: {final_url}")
    return project_id


async def _wait_for_types(ws, expected_types, timeout: float) -> dict:
    expected = set(expected_types)
    deadline = time.time() + timeout

    while True:
        remain = deadline - time.time()
        if remain <= 0:
            raise TimeoutError(f"timeout waiting for message type in {sorted(expected)}")

        raw = await asyncio.wait_for(ws.recv(), timeout=remain)
        msg = json.loads(raw)
        msg_type = msg.get("type")
        print(f"[WS] type={msg_type}")
        if msg_type in expected:
            return msg


async def _main(args) -> int:
    base_url = args.base_url.rstrip("/")
    ws_url = args.ws_url.rstrip("/")

    print(f"[INFO] base_url={base_url}")
    print(f"[INFO] ws_url={ws_url}")

    project_id = _create_project(base_url, timeout=args.http_timeout)
    print(f"[INFO] created project_id={project_id}")

    ws_endpoint = f"{ws_url}/ws/project/{project_id}"
    async with websockets.connect(ws_endpoint, max_size=2**22) as ws:
        project_info = await _wait_for_types(ws, ["project_info"], timeout=args.ws_timeout)
        if project_info.get("type") != "project_info":
            raise AssertionError(f"expected project_info, got: {project_info}")

        await ws.send(json.dumps({"action": "ping"}, ensure_ascii=False))
        pong = await _wait_for_types(ws, ["pong"], timeout=args.ws_timeout)
        if pong.get("type") != "pong":
            raise AssertionError(f"expected pong, got: {pong}")

        await ws.send(
            json.dumps(
                {
                    "action": "generate_plan",
                    "intent": "create",
                    "requirement": "创建一个包含首页和健康检查 API 的最小全栈应用。",
                },
                ensure_ascii=False,
            )
        )
        plan_ready = await _wait_for_types(ws, ["plan_ready", "error"], timeout=args.ws_timeout)
        if plan_ready.get("type") != "plan_ready":
            raise AssertionError(f"expected plan_ready, got: {plan_ready}")

    print("\nPROJECT PAGE WS FLOW PASSED")
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run project page WebSocket smoke test.")
    parser.add_argument("--base-url", default="http://localhost:9215", help="Web server base URL")
    parser.add_argument("--ws-url", default="ws://localhost:9215", help="WebSocket server base URL")
    parser.add_argument("--http-timeout", type=float, default=10.0, help="HTTP request timeout in seconds")
    parser.add_argument("--ws-timeout", type=float, default=60.0, help="WebSocket wait timeout in seconds")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        return asyncio.run(_main(args))
    except Exception as exc:
        print(f"\n[FAIL] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
