#!/usr/bin/env python3
"""End-to-end smoke test for Web UI API + WebSocket project flow."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from typing import Iterable, Tuple
from urllib import error, request

import websockets


def _http_json(url: str, method: str = "GET", payload: dict | None = None, timeout: float = 10.0) -> Tuple[int, dict]:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = request.Request(url, data=data, headers=headers, method=method)
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            parsed = json.loads(body) if body else {}
            return resp.status, parsed
    except error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body) if body else {}
        except json.JSONDecodeError:
            parsed = {"raw": body}
        return exc.code, parsed


def _create_project(base_url: str, timeout: float) -> str:
    url = f"{base_url.rstrip('/')}/project/new"
    with request.urlopen(url, timeout=timeout) as resp:
        final_url = resp.geturl()
    project_id = final_url.rstrip("/").split("/")[-1]
    if not project_id or project_id == "new":
        raise RuntimeError(f"failed to parse project id from redirect url: {final_url}")
    return project_id


async def _wait_for_types(ws, expected_types: Iterable[str], timeout: float) -> dict:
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


async def _run_ws_plan_flow(ws_url: str, project_id: str, timeout: float) -> dict:
    ws_endpoint = f"{ws_url.rstrip('/')}/ws/project/{project_id}"
    async with websockets.connect(ws_endpoint, max_size=2**22) as ws:
        await _wait_for_types(ws, ["project_info"], timeout)

        await ws.send(json.dumps({"action": "ping"}, ensure_ascii=False))
        await _wait_for_types(ws, ["pong"], timeout)

        await ws.send(
            json.dumps(
                {
                    "action": "generate_plan",
                    "intent": "create",
                    "requirement": "使用 FastAPI 构建一个最小待办 API，包含新增与列表接口。",
                },
                ensure_ascii=False,
            )
        )
        plan_ready = await _wait_for_types(ws, ["plan_ready", "error"], timeout)
        return plan_ready


async def _run_ws_execution_flow(ws_url: str, project_id: str, timeout: float) -> dict:
    ws_endpoint = f"{ws_url.rstrip('/')}/ws/project/{project_id}"
    async with websockets.connect(ws_endpoint, max_size=2**22) as ws:
        await _wait_for_types(ws, ["project_info"], timeout)
        await ws.send(json.dumps({"action": "confirm_plan"}, ensure_ascii=False))
        return await _wait_for_types(ws, ["deploy_success", "deploy_error", "error"], timeout)


def _assert(condition: bool, message: str):
    if not condition:
        raise AssertionError(message)


async def _main(args) -> int:
    base_url = args.base_url.rstrip("/")
    ws_url = args.ws_url.rstrip("/")

    print(f"[INFO] base_url={base_url}")
    print(f"[INFO] ws_url={ws_url}")

    status, health = _http_json(f"{base_url}/api/health", timeout=args.http_timeout)
    _assert(status == 200, f"health http status expected 200, got {status}")
    _assert(health.get("status") == "ok", f"health payload not ok: {health}")
    print("[PASS] /api/health")

    status, catalog = _http_json(f"{base_url}/api/expert-catalog", timeout=args.http_timeout)
    _assert(status == 200, f"expert catalog http status expected 200, got {status}")
    _assert("experts" in catalog and "default_route" in catalog, f"expert catalog shape invalid: {catalog}")
    print("[PASS] /api/expert-catalog")

    project_id = _create_project(base_url, timeout=args.http_timeout)
    print(f"[INFO] created project_id={project_id}")

    status, detail = _http_json(f"{base_url}/api/projects/{project_id}", timeout=args.http_timeout)
    _assert(status == 200, f"project detail http status expected 200, got {status}")
    _assert(detail.get("id") == project_id, f"project detail id mismatch: {detail}")
    print("[PASS] /api/projects/{id}")

    default_route = catalog.get("default_route", {}) or {}
    route_role = "frontend" if "frontend" in default_route else next(iter(default_route), None)
    _assert(route_role is not None, f"expert catalog default_route is empty: {catalog}")

    selected_route = default_route.get(route_role, {}) or {}
    primary = selected_route.get("primary")
    backup = selected_route.get("backup")
    _assert(primary, f"default_route.{route_role}.primary missing: {catalog}")

    expert_payload = {
        "expert_selection": {
            route_role: {
                "primary": primary,
                "backup": backup,
            }
        }
    }
    status, expert_update = _http_json(
        f"{base_url}/api/projects/{project_id}/experts",
        method="PUT",
        payload=expert_payload,
        timeout=args.http_timeout,
    )
    _assert(
        status == 200 and isinstance(expert_update, dict) and expert_update.get("success") is True,
        f"expert update failed: {status}, {expert_update}",
    )
    print("[PASS] /api/projects/{id}/experts")

    budget_payload = {
        "budget_policy": {
            "mode": "balanced",
            "project_budget_usd": 8.0,
            "per_task_budget_usd": 0.5,
        }
    }
    status, budget_update = _http_json(
        f"{base_url}/api/projects/{project_id}/budget-policy",
        method="PUT",
        payload=budget_payload,
        timeout=args.http_timeout,
    )
    _assert(
        status == 200 and isinstance(budget_update, dict) and budget_update.get("success") is True,
        f"budget update failed: {status}, {budget_update}",
    )
    print("[PASS] /api/projects/{id}/budget-policy")

    plan_msg = await _run_ws_plan_flow(ws_url, project_id, timeout=args.ws_timeout)
    _assert(plan_msg.get("type") == "plan_ready", f"plan generation failed: {plan_msg}")
    print("[PASS] WebSocket generate_plan -> plan_ready")

    status, plan_data = _http_json(f"{base_url}/api/projects/{project_id}/plan", timeout=args.http_timeout)
    _assert(status == 200, f"plan detail http status expected 200, got {status}")
    _assert(plan_data.get("plan_status") == "pending", f"plan status expected pending, got {plan_data}")
    print("[PASS] /api/projects/{id}/plan")

    if args.run_execution:
        result = await _run_ws_execution_flow(ws_url, project_id, timeout=args.ws_timeout)
        msg_type = result.get("type")
        if msg_type == "deploy_success":
            print("[PASS] WebSocket confirm_plan -> deploy_success")
        elif msg_type == "deploy_error" and args.allow_deploy_error:
            print("[WARN] deploy_error received (accepted by --allow-deploy-error)")
        else:
            raise AssertionError(f"execution flow unexpected result: {result}")

    print("\nALL SMOKE CHECKS PASSED")
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Web UI API/WebSocket smoke tests.")
    parser.add_argument("--base-url", default="http://localhost:9215", help="Web server base URL")
    parser.add_argument("--ws-url", default="ws://localhost:9215", help="WebSocket server base URL")
    parser.add_argument("--http-timeout", type=float, default=10.0, help="HTTP request timeout in seconds")
    parser.add_argument("--ws-timeout", type=float, default=60.0, help="WebSocket wait timeout in seconds")
    parser.add_argument("--run-execution", action="store_true", help="Also run confirm_plan execution/deploy flow")
    parser.add_argument(
        "--allow-deploy-error",
        action="store_true",
        help="Treat deploy_error as acceptable when --run-execution is enabled",
    )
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
