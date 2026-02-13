"""
Web UI for Multi-Agent Software Development Framework
使用 FastAPI + WebSocket 提供实时执行反馈
"""
import os
import sys
import json
import re
import asyncio
import threading
import queue
from datetime import datetime
from typing import Dict, Optional, List
from io import StringIO

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Body, HTTPException
from fastapi import Query
from starlette.websockets import WebSocketState
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
import uvicorn
import logging


def _parse_log_level(value: Optional[str], default: int) -> int:
    if not value:
        return default
    level_name = value.strip().upper()
    level = logging.getLevelName(level_name)
    return level if isinstance(level, int) else default


_console_level = _parse_log_level(os.getenv("LOG_LEVEL"), logging.INFO)
_ws_level = _parse_log_level(os.getenv("WS_LOG_LEVEL"), logging.DEBUG)
_root_level = min(_console_level, _ws_level)

# 配置日志输出到控制台（控制台与 WebSocket 可分别设置等级）
_console_handler = logging.StreamHandler()
_console_handler.setLevel(_console_level)
logging.basicConfig(
    level=_root_level,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[_console_handler]
)

logger = logging.getLogger(__name__)

# 添加框架到路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent_framework import (
    MultiAgentWorkflow,
    MockLLMClient,
    OpenAIClient,
    AnthropicClient,
    ThirdPartyLLMClient
)
from agent_framework.core import (
    ExpertRegistry,
    CatalogLoader,
    CatalogValidationError,
    get_default_catalog,
    classify_change_impact,
)
from task_storage import task_storage, TaskStatus
from docker_manager import docker_manager

app = FastAPI(title="多智能体软件开发框架 - Web UI")
catalog_loader = CatalogLoader()
catalog_loader.ensure_global_catalog()
expert_registry = ExpertRegistry(loader=catalog_loader)

EXCLUDED_PATHS = {"node_modules", "__pycache__", ".git", ".venv", "dist", "build", ".mypy_cache"}
MAX_FILE_BYTES = 200_000


def _get_project_catalog_path_by_task(task) -> str:
    return str(CatalogLoader.resolve_project_catalog_path(task.output_dir))


def _get_project_catalog_path_by_id(project_id: str) -> Optional[str]:
    task = task_storage.get_task(project_id)
    if not task:
        return None
    return _get_project_catalog_path_by_task(task)


def _load_effective_catalog_for_task(task) -> Dict:
    project_catalog_path = _get_project_catalog_path_by_task(task)
    return catalog_loader.load_effective_catalog(project_catalog_path=project_catalog_path)


def _safe_project_path(base_dir: str, relative_path: str) -> str:
    base_dir = os.path.abspath(base_dir)
    relative_path = relative_path.strip().lstrip("/").lstrip("\\")
    target = os.path.abspath(os.path.join(base_dir, relative_path))
    if not target.startswith(base_dir):
        raise ValueError("Invalid path")
    return target


def _guess_touched_files(text: str) -> List[str]:
    """从用户输入中提取可能涉及的文件路径（启发式）。"""
    if not text:
        return []
    candidates = set()
    for match in re.findall(r"[\w./-]+\.[A-Za-z0-9]+", text):
        if "/" in match or "." in match:
            candidates.add(match.strip())
    return sorted(candidates)


def _detect_api_change(text: str) -> bool:
    text_lower = (text or "").lower()
    keywords = ["api", "接口", "endpoint", "route", "schema", "数据库", "db", "sql", "migration"]
    return any(kw in text_lower for kw in keywords)


def _detect_resource_change(text: str) -> bool:
    text_lower = (text or "").lower()
    keywords = ["docker", "compose", "部署", "端口", "port", "env", "环境变量", "cpu", "内存", "容器"]
    return any(kw in text_lower for kw in keywords)


def decide_modify_intent(impact: str) -> str:
    """将影响等级映射到后续执行路径。"""
    if impact == "micro_fix":
        return "micro_fix_direct"
    if impact == "module_change":
        return "modify_module"
    return "modify"

# ==================== 新增：Dashboard 和 Project 页面路由 ====================

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard():
    """Dashboard 首页"""
    with open("templates/dashboard.html", "r", encoding="utf-8") as f:
        return f.read()


@app.get("/project/new", response_class=HTMLResponse)
async def new_project():
    """新建项目页面"""
    # 重定向到一个带新项目ID的页面
    import uuid
    new_id = str(uuid.uuid4())
    # 创建项目记录
    output_dir = f"./output/project_{new_id}"
    task_storage.create_task(
        task_id=new_id,
        project_name=f"New Project {datetime.now().strftime('%Y%m%d_%H%M%S')}",
        requirement="",
        config={
            "llm_type": "mock",
            "catalog_path": str(CatalogLoader.resolve_project_catalog_path(output_dir)),
        },
        output_dir=output_dir
    )
    # 重定向到项目页面
    from fastapi.responses import RedirectResponse
    return RedirectResponse(f"/project/{new_id}")


@app.get("/project/{project_id}", response_class=HTMLResponse)
async def project_view(project_id: str):
    """项目详情页"""
    with open("templates/project.html", "r", encoding="utf-8") as f:
        template = f.read()

    # 可以在模板中替换项目信息
    return template


# ==================== API 端点 ====================

@app.get("/api/health")
async def health_check():
    """健康检查"""
    return {"status": "ok", "timestamp": datetime.now().isoformat()}


@app.get("/api/docker/status")
async def docker_status():
    """检查 Docker 状态"""
    try:
        # 尝试连接 Docker
        docker_manager._connect_docker()
        if docker_manager.client:
            # 获取 Docker 信息
            info = docker_manager.client.info()
            return {
                "status": "connected",
                "docker_version": docker_manager.client.version()["Version"],
                "containers": info.get("Containers", 0),
                "running": info.get("ContainersRunning", 0)
            }
        else:
            return {"status": "disconnected", "error": "Docker daemon is not running"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


@app.get("/api/projects")
async def get_projects_api():
    """获取项目列表和统计"""
    all_projects = task_storage.get_tasks(limit=100)

    # 计算统计
    stats = {
        "total": len(all_projects),
        "running": 0,
        "completed": 0,
        "failed": 0
    }

    # 准备项目列表数据
    projects = []
    for t in all_projects:
        status = t.status.value

        # 更新统计
        if status == "running":
            stats["running"] += 1
        elif status == "completed":
            stats["completed"] += 1
        elif status == "failed":
            stats["failed"] += 1

        # 获取容器信息（如果有）
        container_info = docker_manager.containers.get(t.project_name)
        port = container_info.port if container_info else None

        projects.append({
            "id": t.id,
            "name": t.project_name,
            "status": status,
            "created_at": t.created_at,
            "progress": t.progress_percentage or 0,
            "tokens": t.metrics.get("tokens", {}).get("total_tokens", 0) if t.metrics else 0,
            "port": port
        })

    return {
        "stats": stats,
        "projects": projects
    }


@app.get("/api/projects/{project_id}")
async def get_project_detail_api(project_id: str):
    """获取单个项目详情"""
    task = task_storage.get_task(project_id)
    if not task:
        return {"error": "项目不存在"}, 404

    # 获取容器信息
    container_info = docker_manager.containers.get(task.project_name)

    return {
        "id": task.id,
        "name": task.project_name,
        "requirement": task.requirement,
        "config": task.config,
        "status": task.status.value,
        "output_dir": task.output_dir,
        "created_at": task.created_at,
        "metrics": task.metrics,
        "plan": task.plan,
        "plan_status": task.plan_status,
        "plan_updated_at": task.plan_updated_at,
        "port": container_info.port if container_info else None,
        "url": container_info.url if container_info else None,
        "app_kind": container_info.app_kind if container_info else None
    }


@app.patch("/api/projects/{project_id}")
async def update_project_name(project_id: str, data: dict = Body(...)):
    """更新项目名称"""
    task = task_storage.get_task(project_id)
    if not task:
        return {"error": "项目不存在"}, 404

    new_name = data.get("name")
    if not new_name:
        return {"error": "项目名称不能为空"}, 400

    # 更新任务存储
    task_storage.update_project_name(project_id, new_name)

    logger.info(f"项目名称已更新: {project_id} -> {new_name}")

    return {
        "success": True,
        "name": new_name
    }


@app.put("/api/projects/{project_id}/config")
async def update_project_config(project_id: str, config: dict = Body(...)):
    """更新项目配置"""
    task = task_storage.get_task(project_id)
    if not task:
        return {"error": "项目不存在"}, 404

    updated = task_storage.update_config(project_id, config)
    if not updated:
        return {"error": "更新配置失败"}, 500

    return {"success": True, "config": updated.config}


@app.get("/api/expert-catalog")
async def get_expert_catalog(project_id: Optional[str] = Query(None)):
    """获取可用专家目录"""
    project_catalog_path = _get_project_catalog_path_by_id(project_id) if project_id else None
    registry = ExpertRegistry(project_catalog_path=project_catalog_path, loader=catalog_loader)
    effective = registry.get_effective_catalog()
    return {
        "experts": registry.list_experts(),
        "default_route": registry.get_default_route(),
        "llm_profiles": effective.get("llm_profiles", {}),
    }


@app.get("/api/catalog/effective")
async def get_effective_catalog(project_id: Optional[str] = Query(None)):
    """获取合并后的有效目录（全局 + 项目覆盖）"""
    project_catalog_path = _get_project_catalog_path_by_id(project_id) if project_id else None
    try:
        catalog = catalog_loader.load_effective_catalog(project_catalog_path=project_catalog_path)
    except CatalogValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"catalog": catalog}


@app.get("/api/catalog/global")
async def get_global_catalog():
    """获取全局目录"""
    path = catalog_loader.ensure_global_catalog()
    catalog = catalog_loader.load_catalog(path)
    return {"path": str(path), "catalog": catalog}


@app.put("/api/catalog/global")
async def put_global_catalog(data: dict = Body(...)):
    """更新全局目录"""
    catalog = data.get("catalog", data)
    try:
        path = catalog_loader.write_global_catalog(catalog)
    except CatalogValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"success": True, "path": str(path), "catalog": catalog}


@app.get("/api/projects/{project_id}/catalog")
async def get_project_catalog(project_id: str):
    """获取项目覆盖目录文件内容"""
    task = task_storage.get_task(project_id)
    if not task:
        raise HTTPException(status_code=404, detail="项目不存在")

    path = _get_project_catalog_path_by_task(task)
    catalog = catalog_loader.load_catalog(path)
    return {"path": path, "catalog": catalog}


@app.put("/api/projects/{project_id}/catalog")
async def put_project_catalog(project_id: str, data: dict = Body(...)):
    """更新项目覆盖目录"""
    task = task_storage.get_task(project_id)
    if not task:
        raise HTTPException(status_code=404, detail="项目不存在")

    catalog = data.get("catalog", data)
    path = _get_project_catalog_path_by_task(task)
    try:
        written = catalog_loader.write_project_catalog(catalog, project_catalog_path=path)
    except CatalogValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    updated = task_storage.update_config(project_id, {"catalog_path": path})
    payload_config = updated.config if updated else {}
    return {"success": True, "path": str(written), "catalog": catalog, "config": payload_config}


@app.put("/api/projects/{project_id}/experts")
async def update_project_experts(project_id: str, data: dict = Body(...)):
    """更新项目专家主备配置"""
    task = task_storage.get_task(project_id)
    if not task:
        raise HTTPException(status_code=404, detail="项目不存在")

    expert_selection = data.get("expert_selection", data)
    if not isinstance(expert_selection, dict):
        raise HTTPException(status_code=400, detail="expert_selection 必须是对象")

    project_catalog_path = _get_project_catalog_path_by_task(task)
    current = catalog_loader.load_catalog(project_catalog_path)
    current["version"] = current.get("version", 1)
    current["routes"] = expert_selection
    try:
        catalog_loader.write_project_catalog(current, project_catalog_path=project_catalog_path)
    except CatalogValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    updated = task_storage.update_config(
        project_id,
        {
            "expert_selection": expert_selection,
            "catalog_path": project_catalog_path,
        },
    )
    if not updated:
        raise HTTPException(status_code=500, detail="更新专家配置失败")

    return {
        "success": True,
        "expert_selection": updated.config.get("expert_selection", {}),
        "catalog_path": project_catalog_path,
    }


@app.put("/api/projects/{project_id}/budget-policy")
async def update_budget_policy(project_id: str, data: dict = Body(...)):
    """更新项目预算策略"""
    task = task_storage.get_task(project_id)
    if not task:
        raise HTTPException(status_code=404, detail="项目不存在")

    budget_policy = data.get("budget_policy", data)
    if not isinstance(budget_policy, dict):
        raise HTTPException(status_code=400, detail="budget_policy 必须是对象")

    project_catalog_path = _get_project_catalog_path_by_task(task)
    current = catalog_loader.load_catalog(project_catalog_path)
    current["version"] = current.get("version", 1)
    current["budget_policy"] = budget_policy
    try:
        catalog_loader.write_project_catalog(current, project_catalog_path=project_catalog_path)
    except CatalogValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    updated = task_storage.update_config(
        project_id,
        {
            "budget_policy": budget_policy,
            "catalog_path": project_catalog_path,
        },
    )
    if not updated:
        raise HTTPException(status_code=500, detail="更新预算策略失败")

    return {
        "success": True,
        "budget_policy": updated.config.get("budget_policy", {}),
        "catalog_path": project_catalog_path,
    }


@app.get("/api/projects/{project_id}/plan")
async def get_project_plan(project_id: str):
    """获取项目计划"""
    task = task_storage.get_task(project_id)
    if not task:
        return {"error": "项目不存在"}, 404

    return {
        "plan": task.plan,
        "plan_status": task.plan_status,
        "plan_updated_at": task.plan_updated_at,
        "requirement": task.requirement
    }


@app.post("/api/projects/{project_id}/plan/confirm")
async def confirm_project_plan(project_id: str):
    """确认项目计划"""
    task = task_storage.get_task(project_id)
    if not task:
        return {"error": "项目不存在"}, 404
    if not task.plan:
        return {"error": "没有可确认的计划"}, 400

    task_storage.set_plan_status(project_id, "approved")
    return {"success": True, "plan_status": "approved"}


@app.post("/api/projects/{project_id}/plan/reject")
async def reject_project_plan(project_id: str):
    """驳回/重置项目计划"""
    task = task_storage.get_task(project_id)
    if not task:
        return {"error": "项目不存在"}, 404

    task_storage.set_plan_status(project_id, "rejected")
    return {"success": True, "plan_status": "rejected"}


@app.get("/api/projects/{project_id}/files")
async def list_project_files(project_id: str, path: str = Query("", description="相对路径")):
    """列出项目目录文件"""
    task = task_storage.get_task(project_id)
    if not task:
        return {"error": "项目不存在"}, 404

    try:
        base_dir = task.output_dir
        target = _safe_project_path(base_dir, path)
        if not os.path.exists(target):
            return {"error": "路径不存在"}, 404
        if not os.path.isdir(target):
            return {"error": "路径不是目录"}, 400

        entries = []
        for name in sorted(os.listdir(target)):
            if name in EXCLUDED_PATHS:
                continue
            full = os.path.join(target, name)
            entry_type = "dir" if os.path.isdir(full) else "file"
            size = os.path.getsize(full) if os.path.isfile(full) else None
            entries.append({"name": name, "type": entry_type, "size": size})

        return {
            "path": path or "",
            "entries": entries
        }
    except ValueError:
        return {"error": "非法路径"}, 400
    except Exception as e:
        return {"error": str(e)}, 500


@app.get("/api/projects/{project_id}/file")
async def read_project_file(project_id: str, path: str = Query(..., description="相对文件路径")):
    """读取项目文件内容"""
    task = task_storage.get_task(project_id)
    if not task:
        return {"error": "项目不存在"}, 404

    try:
        base_dir = task.output_dir
        target = _safe_project_path(base_dir, path)
        if not os.path.exists(target):
            return {"error": "文件不存在"}, 404
        if not os.path.isfile(target):
            return {"error": "路径不是文件"}, 400

        size = os.path.getsize(target)
        with open(target, "rb") as f:
            data = f.read(MAX_FILE_BYTES + 1)
        truncated = len(data) > MAX_FILE_BYTES
        if truncated:
            data = data[:MAX_FILE_BYTES]
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError:
            content = data.decode("utf-8", errors="replace")

        return {
            "path": path,
            "size": size,
            "truncated": truncated,
            "content": content
        }
    except ValueError:
        return {"error": "非法路径"}, 400
    except Exception as e:
        return {"error": str(e)}, 500


# ==================== 项目 WebSocket 端点 ====================

@app.websocket("/ws/project/{project_id}")
async def project_websocket(websocket: WebSocket, project_id: str):
    """项目页面 WebSocket 端点"""
    print(f"[DEBUG] WebSocket 连接建立: project_id={project_id}")
    logger.info(f"WebSocket 连接建立: project_id={project_id}")
    await manager.connect(websocket)
    loop = asyncio.get_running_loop()
    log_forwarder = WebSocketLoggingHandler(websocket, loop)
    root_logger = logging.getLogger()
    root_logger.addHandler(log_forwarder)

    # 发送项目初始信息
    task = task_storage.get_task(project_id)
    if task:
        print(f"[DEBUG] 发送项目初始信息: name={task.project_name}, status={task.status.value}")
        logger.info(f"发送项目初始信息: name={task.project_name}, status={task.status.value}")
        await websocket.send_json({
            "type": "project_info",
            "data": {
                "name": task.project_name,
                "status": task.status.value,
                "metrics": task.metrics,
                "plan_status": task.plan_status
            }
        })
    else:
        print(f"[DEBUG] 项目不存在: project_id={project_id}")
        logger.warning(f"项目不存在: project_id={project_id}")

    try:
        while True:
            try:
                data = await websocket.receive_json()
            except RuntimeError as e:
                # WebSocket 连接已关闭
                if "not connected" in str(e) or "close message" in str(e):
                    print(f"[DEBUG] WebSocket 连接已关闭")
                    logger.info(f"WebSocket 连接已关闭")
                    break
                raise

            print(f"[DEBUG] 收到 WebSocket 消息: {data}")
            logger.info(f"收到 WebSocket 消息: {data}")
            action = data.get("action")

            if action == "chat":
                # 处理聊天消息，生成/修改代码并部署
                content = data.get("content", "")
                print(f"[DEBUG] 处理聊天消息: content={content}")
                logger.info(f"处理聊天消息: content={content}")
                await handle_project_chat(websocket, project_id, content)
            elif action == "confirm_plan":
                print(f"[DEBUG] 确认计划: project_id={project_id}")
                logger.info(f"确认计划: project_id={project_id}")
                try:
                    await websocket.send_json({
                        "type": "log",
                        "data": "✅ 已收到计划确认，准备开始执行...",
                        "timestamp": datetime.now().isoformat()
                    })
                except RuntimeError:
                    pass
                await execute_confirmed_plan(websocket, project_id)
            elif action == "generate_plan":
                requirement = data.get("requirement", "")
                intent = data.get("intent", "create")
                print(f"[DEBUG] 重新生成计划: project_id={project_id}, requirement={requirement}")
                logger.info(f"重新生成计划: project_id={project_id}")
                await generate_project_plan(requirement, websocket, project_id, intent=intent)
            elif action == "ping":
                try:
                    await websocket.send_json({"type": "pong"})
                except RuntimeError:
                    break
            else:
                print(f"[DEBUG] 未知的 action: {action}")
                logger.warning(f"未知的 action: {action}")

    except WebSocketDisconnect:
        print(f"[DEBUG] WebSocket 断开连接: project_id={project_id}")
        logger.info(f"WebSocket 断开连接: project_id={project_id}")
        manager.disconnect(websocket)
    except Exception as e:
        print(f"[DEBUG] WebSocket 错误: {e}")
        logger.error(f"WebSocket 错误: {e}", exc_info=True)
        try:
            await websocket.send_json({
                "type": "error",
                "data": f"错误: {str(e)}"
            })
        except RuntimeError:
            pass
        manager.disconnect(websocket)
    finally:
        try:
            root_logger.removeHandler(log_forwarder)
        except Exception:
            pass


async def analyze_user_intent(content: str, project_exists: bool, llm_client) -> dict:
    """使用 LLM 分析用户意图"""
    from agent_framework.core.llm_client import Message

    prompt = f"""你是一个智能开发助手。分析用户输入，判断用户想做什么。

用户输入: {content}
项目状态: {'已存在' if project_exists else '不存在'}

意图类型（只返回其中一种）:
- create: 创建新项目
- modify: 修改现有代码或修复问题
- deploy: 部署/运行项目（不修改代码）
- redeploy: 重新部署（不修改代码）
- stop: 停止容器

**重要判断规则：**
1. 如果用户报告任何错误、失败、bug → **直接返回 modify**，不要问用户
2. 用户说"构建错误"、"部署失败"、"有bug"等 → **modify**，系统应自动修复
3. 用户说"修改"、"改"、"添加"、"删除"等 → **modify**
4. 用户说"部署"、"运行"、"启动"且没有提到错误 → **deploy**
5. 用户说"停止"、"关闭" → **stop**
6. 如果项目不存在且用户想创建 → **create**

注意：当用户报告问题时，不要返回 query！应该直接返回 modify 并让系统自动修复。

直接返回 JSON（不要有其他文字）：
{{"intent": "类型", "confidence": 0.0-1.0, "requirement": "提取的需求描述"}}
"""

    max_retries = 3
    last_error = None

    for attempt in range(max_retries):
        try:
            logger.info(f"LLM 意图分析尝试 {attempt + 1}/{max_retries}")

            response = llm_client.chat([
                Message(role="system", content="你是意图分析专家。用户报告问题时，直接返回 modify，不要问。只返回 JSON。"),
                Message(role="user", content=prompt)
            ])

            logger.info(f"LLM 响应: {response.content[:200]}")

            # 提取 JSON - 更宽松的模式
            json_match = re.search(r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}', response.content, re.DOTALL)
            if json_match:
                json_str = json_match.group(0)
                result = json.loads(json_str)

                intent = result.get("intent", "unclear")
                # 验证 intent 是否合法
                valid_intents = ["create", "modify", "modify_module", "deploy", "redeploy", "stop", "unclear"]
                if intent not in valid_intents:
                    intent = "unclear"

                result["intent"] = intent
                logger.info(f"LLM 意图分析成功: {intent}")
                return result
            else:
                logger.warning(f"响应中未找到 JSON，尝试重试")
                last_error = "未找到 JSON"

        except json.JSONDecodeError as e:
            last_error = str(e)
            logger.warning(f"JSON 解析失败: {e}")
        except Exception as e:
            last_error = str(e)
            logger.error(f"LLM 调用失败: {e}")

    # 所有重试失败后，返回一个安全的默认值
    logger.error(f"LLM 意图分析完全失败，最后错误: {last_error}")

    # 基于项目状态和内容返回安全默认值
    if not project_exists:
        return {
            "intent": "create",
            "confidence": 0.3,
            "requirement": content,
            "reasoning": "LLM 失败，项目不存在默认创建"
        }
    else:
        content_lower = content.lower()
        # 优先检查是否有错误/问题关键词
        error_keywords = ["错误", "error", "失败", "fail", "bug", "问题", "不工作", "没法", "不能"]
        has_error = any(kw in content_lower for kw in error_keywords)

        if has_error or "修改" in content or "改" in content or "添加" in content or "删除" in content:
            return {
                "intent": "modify",
                "confidence": 0.5,
                "requirement": content,
                "reasoning": "LLM 失败，检测到错误或修改关键词"
            }
        # 否则返回 query，让用户澄清
        return {
            "intent": "query",
            "confidence": 0.3,
            "requirement": content,
            "reasoning": "LLM 失败，需要用户澄清意图"
        }


def fallback_intent_analysis(content: str, project_exists: bool) -> dict:
    """降级方案：LLM 失败时的简单判断"""
    # 只做最基本的判断
    if not project_exists:
        return {
            "intent": "create",
            "confidence": 0.3,
            "requirement": content,
            "reasoning": "LLM 失败，项目不存在"
        }
    else:
        # 简单检查是否有修改意图
        if any(w in content.lower() for w in ["修改", "改", "添加", "删除", "实现"]):
            return {
                "intent": "modify",
                "confidence": 0.4,
                "requirement": content,
                "reasoning": "LLM 失败，检测到修改关键词"
            }
        return {
            "intent": "query",
            "confidence": 0.3,
            "requirement": content,
            "reasoning": "LLM 失败，需要澄清"
        }


async def handle_project_chat(websocket: WebSocket, project_id: str, content: str):
    """处理项目聊天消息"""
    print(f"[DEBUG] handle_project_chat 开始: project_id={project_id}, content={content}")
    logger.info(f"收到聊天消息: project_id={project_id}, content={content}")

    task = task_storage.get_task(project_id)
    if not task:
        print(f"[DEBUG] 项目不存在: {project_id}")
        await websocket.send_json({
            "type": "error",
            "data": "项目不存在"
        })
        logger.error(f"项目不存在: {project_id}")
        return

    project_name = task.project_name
    output_dir = task.output_dir
    print(f"[DEBUG] 项目信息: name={project_name}, output_dir={output_dir}")
    logger.info(f"项目信息: name={project_name}, output_dir={output_dir}")

    # 如果已有待确认计划，允许用户直接文本确认
    if task.plan_status == "pending" and content.strip() in ["确认", "确认计划", "继续", "开始"]:
        await execute_confirmed_plan(websocket, project_id)
        return

    # 注意：前端已经显示了用户消息，不需要后端再次发送

    try:
        # 发送处理状态
        print(f"[DEBUG] 发送处理状态日志")
        await websocket.send_json({
            "type": "log",
            "data": f"正在分析: {content}"
        })

        # 检测项目是否存在
        project_exists = os.path.exists(output_dir) and \
                        (os.path.exists(os.path.join(output_dir, "package.json")) or \
                         os.path.exists(os.path.join(output_dir, "requirements.txt")))

        print(f"[DEBUG] 项目状态: project_exists={project_exists}")
        logger.info(f"项目状态: project_exists={project_exists}")

        content_lower = content.lower()
        error_keywords = ["错误", "error", "失败", "fail", "bug", "问题", "不工作", "没法", "不能", "报错", "部署失败", "构建失败"]

        if project_exists and any(kw in content_lower for kw in error_keywords):
            error_context = task.error_message or ""
            await websocket.send_json({
                "type": "message",
                "role": "assistant",
                "content": "检测到错误，开始自动修复并重新部署..."
            })
            await modify_project_code(
                f"修复部署/构建错误。\n错误信息: {error_context}\n用户补充: {content}",
                output_dir,
                websocket,
                project_id
            )
            await deploy_project(project_name, output_dir, websocket, project_id)
            return

        # 使用 LLM 分析意图
        config = task.config or {"llm_type": "mock"}
        llm_client = create_llm_client(config)

        intent_result = await analyze_user_intent(content, project_exists, llm_client)
        intent = intent_result.get("intent", "unclear")
        confidence = intent_result.get("confidence", 0.0)
        requirement = intent_result.get("requirement", content)

        print(f"[DEBUG] LLM 意图分析: intent={intent}, confidence={confidence}")
        logger.info(f"LLM 意图分析: {intent_result}")

        # 根据意图处理
        if intent == "create" or (intent == "unclear" and not project_exists):
            # 创建新项目
            print(f"[DEBUG] 路径: 创建新项目")
            await websocket.send_json({
                "type": "log",
                "data": "正在生成项目计划..."
            })

            await generate_project_plan(requirement or content, websocket, project_id, intent="create")
            return

        elif intent == "deploy" or intent == "redeploy":
            # 部署项目
            print(f"[DEBUG] 路径: 部署项目")
            await websocket.send_json({
                "type": "message",
                "role": "assistant",
                "content": "正在部署项目..."
            })

            await deploy_project(project_name, output_dir, websocket, project_id)

        elif intent == "stop":
            # 停止容器
            print(f"[DEBUG] 路径: 停止容器")
            await websocket.send_json({
                "type": "message",
                "role": "assistant",
                "content": "正在停止容器..."
            })

            safe_name = project_name.lower().replace(' ', '-').replace('_', '-')
            success = await docker_manager.stop_container(safe_name)
            if success:
                await websocket.send_json({
                    "type": "message",
                    "role": "assistant",
                    "content": "✅ 容器已停止"
                })
            else:
                await websocket.send_json({
                    "type": "message",
                    "role": "assistant",
                    "content": "⚠️ 停止失败或容器未运行"
                })

        elif intent == "query":
            # 用户询问，需要更多信息
            print(f"[DEBUG] 路径: 询问用户")
            await websocket.send_json({
                "type": "message",
                "role": "assistant",
                "content": f"我理解您提到：{content}\n\n请告诉我您希望如何修改？例如：\n- 修复某个功能\n- 添加新特性\n- 修改样式\n- 其他具体需求"
            })

        elif intent == "modify":
            # 修改代码
            touched_files = _guess_touched_files(requirement or content)
            impact = classify_change_impact(
                requirement or content,
                touched_files=touched_files,
                has_api_change=_detect_api_change(requirement or content),
                has_resource_change=_detect_resource_change(requirement or content),
            )
            route_intent = decide_modify_intent(impact)

            print(f"[DEBUG] 路径: 修改代码，影响等级={impact}, route={route_intent}")
            await websocket.send_json({
                "type": "log",
                "data": f"变更影响等级: {impact}"
            })

            if route_intent == "micro_fix_direct":
                await websocket.send_json({
                    "type": "log",
                    "data": "检测为微修复，直接修改并部署..."
                })
                await modify_project_code(requirement or content, output_dir, websocket, project_id)
                await deploy_project(project_name, output_dir, websocket, project_id)
                return

            await websocket.send_json({
                "type": "log",
                "data": "正在生成修改计划..."
            })
            await generate_project_plan(requirement or content, websocket, project_id, intent=route_intent)
            return

        elif intent == "modify_module":
            await websocket.send_json({
                "type": "log",
                "data": "正在生成模块修改计划..."
            })
            await generate_project_plan(requirement or content, websocket, project_id, intent="modify_module")
            return

        else:
            # 意图不明确，使用原有逻辑作为降级方案
            print(f"[DEBUG] 意图不明确，使用降级方案")
            if not project_exists:
                await websocket.send_json({
                    "type": "log",
                    "data": "正在生成项目计划..."
                })
                await generate_project_plan(content, websocket, project_id, intent="create")
            else:
                await websocket.send_json({
                    "type": "log",
                    "data": "正在生成修改计划..."
                })
                await generate_project_plan(content, websocket, project_id, intent="modify")

    except Exception as e:
        print(f"[DEBUG] 处理项目聊天失败: {e}")
        logger.error(f"处理项目聊天失败: {e}", exc_info=True)
        await websocket.send_json({
            "type": "error",
            "data": f"处理失败: {str(e)}"
        })


async def generate_project_plan(requirement: str, websocket: WebSocket, project_id: str, intent: str = "create"):
    """生成项目计划（不执行开发）"""
    from agent_framework import MultiAgentWorkflow

    task = task_storage.get_task(project_id)
    if not task:
        try:
            await websocket.send_json({
                "type": "error",
                "data": "任务不存在"
            })
        except RuntimeError:
            pass
        return None

    requirement = requirement or ""
    previous_requirement = task.requirement
    task_storage.update_requirement(project_id, requirement)

    # 使用任务配置中的 LLM
    config = task.config or {"llm_type": "mock"}
    llm_client = create_llm_client(config)
    effective_catalog = _load_effective_catalog_for_task(task)
    project_catalog_path = _get_project_catalog_path_by_task(task)

    try:
        await websocket.send_json({
            "type": "log",
            "data": "开始生成计划..."
        })
    except RuntimeError:
        pass

    workflow = MultiAgentWorkflow(
        project_name=os.path.basename(task.output_dir),
        llm_client=llm_client,
        output_dir=task.output_dir,
        max_iterations=1,
        catalog=effective_catalog,
        project_catalog_path=project_catalog_path,
        budget_policy=effective_catalog.get("budget_policy", config.get("budget_policy")),
        enable_testing=False,
        enable_bug_fix=False,
        enable_evaluation=False,
        generate_readme=False,
        generate_design_doc=False
    )
    workflow.context["intent"] = intent
    if previous_requirement and previous_requirement != requirement:
        workflow.context["previous_requirement"] = previous_requirement

    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        None,
        lambda: workflow.run(requirement, plan_only=True)
    )

    plan = result.get("plan") if isinstance(result, dict) else None
    if not plan:
        try:
            await websocket.send_json({
                "type": "error",
                "data": "计划生成失败"
            })
        except RuntimeError:
            pass
        return None

    # 附加元数据，便于确认后执行
    plan["_meta"] = {
        "intent": intent,
        "requirement": requirement
    }

    task_storage.update_plan(project_id, plan, plan_status="pending")

    try:
        await websocket.send_json({
            "type": "plan_ready",
            "data": {
                "plan": plan,
                "plan_status": "pending"
            }
        })
        await websocket.send_json({
            "type": "message",
            "role": "assistant",
            "content": "✅ 计划已生成。请在右侧面板确认计划后再开始执行。"
        })
    except RuntimeError:
        pass

    return plan


async def execute_confirmed_plan(websocket: WebSocket, project_id: str):
    """执行已确认的计划"""
    task = task_storage.get_task(project_id)
    if not task or not task.plan:
        try:
            await websocket.send_json({
                "type": "error",
                "data": "没有可执行的计划"
            })
        except RuntimeError:
            pass
        return

    plan = task.plan or {}
    if plan.get("needs_clarification"):
        questions = plan.get("open_questions", [])
        msg = "计划需要澄清，请先补充信息：\n" + "\n".join([f"- {q}" for q in questions])
        try:
            await websocket.send_json({
                "type": "message",
                "role": "assistant",
                "content": msg
            })
        except RuntimeError:
            pass
        return

    task_storage.set_plan_status(project_id, "approved")
    try:
        await websocket.send_json({
            "type": "plan_status",
            "data": {"plan_status": "approved"}
        })
    except RuntimeError:
        pass

    output_dir = task.output_dir
    project_name = task.project_name
    requirement = task.requirement or plan.get("_meta", {}).get("requirement", "")
    intent = plan.get("_meta", {}).get("intent", "create")

    try:
        await websocket.send_json({
            "type": "message",
            "role": "assistant",
            "content": "🚀 计划已确认，开始执行..."
        })
    except RuntimeError:
        pass

    if intent in {"modify", "modify_module"}:
        await modify_project_code(requirement, output_dir, websocket, project_id)
    else:
        await generate_project_code(requirement, output_dir, websocket, project_id, plan_override=plan)

    await deploy_project(project_name, output_dir, websocket, project_id)


async def generate_project_code(requirement: str, output_dir: str, websocket: WebSocket, project_id: str, plan_override: Optional[Dict] = None):
    """生成项目代码"""
    from agent_framework import MultiAgentWorkflow

    # 确保输出目录存在
    os.makedirs(output_dir, exist_ok=True)

    # 获取任务配置，使用用户配置的 LLM
    task = task_storage.get_task(project_id)
    if not task:
        try:
            await websocket.send_json({
                "type": "error",
                "data": "任务不存在"
            })
        except RuntimeError:
            pass
        return None

    # 使用任务配置中的 LLM
    config = task.config or {"llm_type": "mock"}
    llm_client = create_llm_client(config)
    effective_catalog = _load_effective_catalog_for_task(task)
    project_catalog_path = _get_project_catalog_path_by_task(task)

    print(f"[DEBUG] 使用 LLM 类型: {config.get('llm_type', 'mock')}")
    logger.info(f"使用 LLM 类型: {config.get('llm_type', 'mock')}")

    # 如果使用 Mock LLM，发出警告
    if config.get('llm_type') == 'mock':
        try:
            await websocket.send_json({
                "type": "message",
                "role": "assistant",
                "content": "⚠️ 警告：当前使用 Mock LLM，只能生成 README，无法生成真实代码。请在设置中配置真实的 LLM API Key。"
            })
            await websocket.send_json({
                "type": "log",
                "data": "⚠️ Mock LLM 只能生成 README，无法生成真实代码"
            })
        except RuntimeError:
            pass

    workflow = MultiAgentWorkflow(
        project_name=os.path.basename(output_dir),
        llm_client=llm_client,
        output_dir=output_dir,
        max_iterations=1,
        catalog=effective_catalog,
        project_catalog_path=project_catalog_path,
        budget_policy=effective_catalog.get("budget_policy", config.get("budget_policy")),
        enable_testing=False,
        enable_bug_fix=False,
        enable_evaluation=False,
        generate_readme=True,
        generate_design_doc=False
    )

    # 设置回调来发送进度
    async def send_progress(event_type, data):
        try:
            if event_type == "phase_start":
                phase_name = data.get('phase', 'unknown')
                await websocket.send_json({
                    "type": "log",
                    "data": f"[{phase_name}] 开始..."
                })
                await websocket.send_json({
                    "type": "metrics",
                    "event": "phase_start",
                    "data": {"phase": phase_name}
                })
            elif event_type == "phase_end":
                phase_name = data.get("phase", "unknown")
                duration = data.get("duration_seconds", 0)
                await websocket.send_json({
                    "type": "log",
                    "data": f"[{phase_name}] 完成 (耗时 {duration:.2f}s)"
                })
                await websocket.send_json({
                    "type": "metrics",
                    "event": "phase_complete",
                    "data": {"phases": {phase_name: {"duration": duration}}}
                })
            elif event_type == "total_tasks":
                # 发送总任务数更新
                await websocket.send_json({
                    "type": "metrics",
                    "event": "total_tasks",
                    "data": {"total": data.get("total", 0)}
                })
            elif event_type == "token_update":
                tokens = data.get("tokens", {})
                await websocket.send_json({
                    "type": "metrics",
                    "event": "token_update",
                    "data": {"tokens": tokens}
                })
            elif event_type == "final_metrics":
                # 发送最终指标
                phases = data.get("phases", {})
                tokens = data.get("tokens", {})
                progress = data.get("progress", {})

                await websocket.send_json({
                    "type": "metrics",
                    "event": "final_metrics",
                    "data": {
                        "phases": phases,
                        "tokens": tokens,
                        "progress": progress
                    }
                })
            elif event_type == "task_start":
                await websocket.send_json({
                    "type": "log",
                    "data": f"开始任务: {data.get('task_type', 'unknown')} [{data.get('task_id', '')}]"
                })
            elif event_type == "task_complete":
                status = data.get("status", "unknown")
                duration = data.get("duration", 0)
                await websocket.send_json({
                    "type": "log",
                    "data": f"任务完成: {status} (耗时 {duration:.2f}s)"
                })
                # 发送进度指标更新
                await websocket.send_json({
                    "type": "metrics",
                    "event": "task_complete",
                    "data": data
                })
        except RuntimeError:
            pass

    workflow.on_progress = send_progress

    # 运行工作流（使用包装函数来捕获 stdout）
    try:
        await websocket.send_json({
            "type": "log",
            "data": "开始生成代码..."
        })
    except RuntimeError:
        pass

    # 获取当前事件循环，传递给执行器线程
    main_loop = asyncio.get_running_loop()

    # 创建一个包装函数来捕获 stdout
    def run_with_stdout_capture():
        # 创建 WebSocket 日志处理器
        log_handler = WebSocketLogHandler(websocket, main_loop)

        # 设置其他回调
        def on_task_start(task_id, task_type):
            try:
                asyncio.run_coroutine_threadsafe(
                    websocket.send_json({
                        "type": "log",
                        "data": f"开始任务: {task_type} [{task_id}]"
                    }),
                    loop
                )
            except:
                pass

        def on_task_complete(task_id, status, metrics):
            try:
                asyncio.run_coroutine_threadsafe(
                    websocket.send_json({
                        "type": "log",
                        "data": f"任务完成: {status} (耗时 {metrics.get('duration_seconds', 0):.2f}s)"
                    }),
                    loop
                )
            except:
                pass

        def on_token_usage(tokens):
            try:
                asyncio.run_coroutine_threadsafe(
                    websocket.send_json({
                        "type": "metrics",
                        "event": "token_update",
                        "data": {"tokens": tokens}
                    }),
                    loop
                )
            except:
                pass

        # 保存原始回调并设置组合回调
        original_on_progress = workflow.on_progress

        def combined_on_progress(event_type, data):
            # 调用原始回调
            if original_on_progress:
                try:
                    # 这是一个协程函数，需要在线程池中运行
                    future = asyncio.run_coroutine_threadsafe(
                        original_on_progress(event_type, data),
                        loop
                    )
                    future.result(timeout=5)
                except:
                    pass

        workflow.on_progress = combined_on_progress
        workflow.on_task_start = on_task_start
        workflow.on_task_complete = on_task_complete
        workflow.on_token_usage = on_token_usage

        # 重定向 stdout
        queue_stdout = QueueStdout(log_handler)
        old_stdout = sys.stdout
        old_stderr = sys.stderr

        try:
            sys.stdout = queue_stdout
            sys.stderr = queue_stdout

            result = workflow.run(requirement, plan_override=plan_override)

            # 发送最终指标
            metrics = workflow.get_metrics()
            try:
                asyncio.run_coroutine_threadsafe(
                    websocket.send_json({
                        "type": "metrics",
                        "event": "final_metrics",
                        "data": {
                            "phases": {phase_name: {"duration": phase_data.get("duration_seconds", 0)}
                                     for phase_name, phase_data in metrics.get("phases", {}).items()},
                            "tokens": metrics.get("tokens", {}),
                            "progress": {"percentage": 100}
                        }
                    }),
                    loop
                )
            except:
                pass

            return result
        finally:
            # 恢复 stdout
            sys.stdout = old_stdout
            sys.stderr = old_stderr
            queue_stdout.flush()
            log_handler.stop()

    # 在线程池中运行
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, run_with_stdout_capture)

    # 安全发送完成消息（检查连接状态）
    try:
        # 检查 WebSocket 是否仍然连接
        if websocket.client_state == WebSocketState.CONNECTED:
            await websocket.send_json({
                "type": "log",
                "data": "代码生成完成！"
            })
        else:
            logger.info("WebSocket 已关闭，跳过完成消息")
    except RuntimeError as e:
        if "close message has been sent" in str(e):
            logger.info("WebSocket 已关闭，跳过完成消息")
        else:
            logger.warning(f"发送完成消息时出错: {e}")

    return result


async def modify_project_code(modification: str, output_dir: str, websocket: WebSocket, project_id: str):
    """修改项目代码 - 使用 LLM 理解需求并修改代码"""
    from agent_framework.core.llm_client import Message

    logger.info(f"修改项目代码: modification={modification}, output_dir={output_dir}")

    try:
        await websocket.send_json({
            "type": "log",
            "data": f"🔍 开始分析修改需求: {modification}"
        })
    except RuntimeError:
        pass

    try:
        await websocket.send_json({
            "type": "message",
            "role": "assistant",
            "content": f"正在分析您的需求：{modification}"
        })
    except RuntimeError:
        pass

    # 获取任务配置
    task = task_storage.get_task(project_id)
    if not task:
        try:
            await websocket.send_json({
                "type": "error",
                "data": "任务不存在"
            })
        except RuntimeError:
            pass
        return

    # 使用任务配置中的 LLM
    config = task.config or {"llm_type": "mock"}
    llm_client = create_llm_client(config)

    # 收集项目文件信息
    try:
        await websocket.send_json({
            "type": "log",
            "data": "📁 正在扫描项目文件..."
        })
    except RuntimeError:
        pass

    project_files = []
    for root, dirs, files in os.walk(output_dir):
        # 跳过 node_modules 和其他依赖目录
        dirs[:] = [d for d in dirs if d not in ['node_modules', '__pycache__', '.git', 'dist', 'build']]
        for file in files:
            if file.endswith(('.py', '.js', '.ts', '.tsx', '.jsx', '.json', '.html', '.css', '.md')):
                file_path = os.path.join(root, file)
                rel_path = os.path.relpath(file_path, output_dir)
                project_files.append(rel_path)

    try:
        await websocket.send_json({
            "type": "log",
            "data": f"找到 {len(project_files)} 个项目文件"
        })
    except RuntimeError:
        pass

    # 读取关键文件内容（限制大小）
    file_contents = {}
    for file_path in project_files[:20]:  # 最多读取 20 个文件
        full_path = os.path.join(output_dir, file_path)
        try:
            with open(full_path, 'r', encoding='utf-8') as f:
                content = f.read()
                if len(content) < 10000:  # 只读取小于 10KB 的文件
                    file_contents[file_path] = content
        except Exception as e:
            logger.warning(f"读取文件失败 {file_path}: {e}")

    # 构建 LLM 提示
    files_summary = "\n".join([f"- {f}" for f in project_files])

    # 限制文件内容大小
    files_json = json.dumps(file_contents, indent=2, ensure_ascii=False)
    if len(files_json) > 8000:
        files_json = files_json[:8000] + "\n... (内容过长，已截断)"

    prompt = f"""用户要求修改项目，请分析需求并生成**最小化变更**。

## 修改需求
{modification}

## 项目文件
{files_summary}

## 当前文件内容（部分）
{files_json}

## 任务
1. 分析用户的修改需求
2. **只修改与问题相关的文件**，不要删除无关代码
3. 对已有文件请输出 **unified diff（最小改动）**，不要整文件重写
4. 新建文件放到 create_files，删除文件放到 delete_files

请以 JSON 格式返回（必须是纯 JSON，不要有其他文字）:
{{
    "analysis": "对修改需求的分析",
    "patches": [
        {{
            "path": "文件路径",
            "reason": "修改原因",
            "diff": "@@ -旧行号,旧行数 +新行号,新行数 @@\\n-旧行\\n+新行\\n  unchanged"
        }}
    ],
    "create_files": [
        {{
            "path": "新文件路径",
            "content": "完整内容"
        }}
    ],
    "delete_files": ["可选要删除的文件路径"]
}}

注意：
- diff 使用 unified diff 格式（仅 @@ hunks，不要包含 ---/+++ 文件头）
- 如果没有需要修改的文件，patches 为空即可
"""

    try:
        await websocket.send_json({
            "type": "log",
            "data": "🤖 正在调用 AI 分析需求（这可能需要 10-30 秒）..."
        })
    except RuntimeError:
        pass

    try:
        await websocket.send_json({
            "type": "message",
            "role": "assistant",
            "content": "🤖 正在分析代码结构，请稍候..."
        })
    except RuntimeError:
        pass

    def _apply_unified_diff(original_text: str, diff_text: str) -> Optional[str]:
        """应用 unified diff（仅支持 @@ hunks）"""
        if not diff_text:
            return None

        original_lines = original_text.splitlines()
        has_trailing_newline = original_text.endswith('\n')
        new_lines: List[str] = []
        orig_idx = 0

        diff_lines = diff_text.splitlines()
        i = 0
        while i < len(diff_lines):
            line = diff_lines[i]
            if line.startswith('---') or line.startswith('+++'):
                i += 1
                continue
            if line.startswith('@@'):
                match = re.match(r'^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@', line)
                if not match:
                    return None
                start_old = int(match.group(1))
                target_idx = max(start_old - 1, 0)
                if target_idx < orig_idx:
                    return None
                new_lines.extend(original_lines[orig_idx:target_idx])
                orig_idx = target_idx
                i += 1
                while i < len(diff_lines) and not diff_lines[i].startswith('@@'):
                    hunk_line = diff_lines[i]
                    if hunk_line.startswith('\\'):
                        i += 1
                        continue
                    prefix = hunk_line[:1]
                    content = hunk_line[1:] if len(hunk_line) > 0 else ""
                    if prefix == ' ':
                        if orig_idx >= len(original_lines) or original_lines[orig_idx] != content:
                            return None
                        new_lines.append(content)
                        orig_idx += 1
                    elif prefix == '-':
                        if orig_idx >= len(original_lines) or original_lines[orig_idx] != content:
                            return None
                        orig_idx += 1
                    elif prefix == '+':
                        new_lines.append(content)
                    else:
                        return None
                    i += 1
                continue
            i += 1

        new_lines.extend(original_lines[orig_idx:])
        result = "\n".join(new_lines)
        if has_trailing_newline:
            result += "\n"
        return result

    max_retries = 2
    success = False

    for attempt in range(max_retries):
        # 创建后台任务发送心跳消息
        stop_heartbeat = False
        async def send_heartbeat():
            nonlocal stop_heartbeat
            dots = 0
            while not stop_heartbeat:
                try:
                    dots = (dots + 1) % 4
                    await websocket.send_json({
                        "type": "log",
                        "data": f"🤖 AI 正在思考{'.' * dots}  (已等待 {dots * 10} 秒)"
                    })
                except RuntimeError:
                    break
                await asyncio.sleep(10)  # 每 10 秒发送一次心跳

        heartbeat_task = asyncio.create_task(send_heartbeat())

        try:
            logger.info(f"LLM 调用开始 (尝试 {attempt + 1}/{max_retries})")
            # 调用 LLM
            response = llm_client.chat([Message(role="user", content=prompt)])
            logger.info(f"LLM 响应收到")

        finally:
            # 停止心跳
            stop_heartbeat = True
            try:
                heartbeat_task.cancel()
            except:
                pass

        try:
            await websocket.send_json({
                "type": "log",
                "data": f"AI 分析完成 (尝试 {attempt + 1}/{max_retries})，正在应用修改..."
            })
        except RuntimeError:
            pass

        # 解析 LLM 响应
        content = response.content.strip()

        # 尝试提取 JSON 并应用修改
        try:
            # 尝试提取 JSON
            json_match = re.search(r'\{[\s\S]*\}', content)
            if json_match:
                json_str = json_match.group(0)
                try:
                    result = json.loads(json_str)
                    patches = result.get("patches", [])
                    create_files = result.get("create_files", [])
                    delete_files = result.get("delete_files", [])
                    files_to_modify = result.get("files_to_modify", [])

                    has_new_flow = bool(patches or create_files or delete_files)
                    if not has_new_flow and not files_to_modify:
                        try:
                            await websocket.send_json({
                                "type": "log",
                                "data": "⚠️ AI 没有生成任何修改，可能需求不够明确"
                            })
                        except RuntimeError:
                            pass
                        break

                    # 应用修改（优先 diff/patch）
                    try:
                        await websocket.send_json({
                            "type": "log",
                            "data": f"📝 开始应用修改，共 {len(patches) + len(create_files) + len(files_to_modify)} 个文件..."
                        })
                    except RuntimeError:
                        pass

                    applied_count = 0
                    total_items = len(patches) + len(create_files) + len(delete_files) + len(files_to_modify)

                    if has_new_flow:
                        for idx, patch_info in enumerate(patches, 1):
                            file_path = patch_info.get("path")
                            diff_text = patch_info.get("diff", "")
                            if not file_path:
                                continue
                            full_path = os.path.join(output_dir, file_path)
                            if not os.path.exists(full_path):
                                logger.warning(f"待修改文件不存在: {file_path}")
                                try:
                                    await websocket.send_json({
                                        "type": "log",
                                        "data": f"⚠️ 文件不存在，跳过: {file_path}"
                                    })
                                except RuntimeError:
                                    pass
                                continue
                            try:
                                with open(full_path, 'r', encoding='utf-8') as f:
                                    original = f.read()
                                new_content = _apply_unified_diff(original, diff_text)
                                if new_content is None:
                                    raise ValueError("diff 应用失败（上下文不匹配）")
                                with open(full_path, 'w', encoding='utf-8') as f:
                                    f.write(new_content)
                                applied_count += 1
                                logger.info(f"已应用补丁: {file_path}")
                                try:
                                    await websocket.send_json({
                                        "type": "log",
                                        "data": f"✓ 已应用补丁: {file_path}"
                                    })
                                except RuntimeError:
                                    pass
                            except Exception as e:
                                logger.error(f"应用补丁失败 {file_path}: {e}")
                                try:
                                    await websocket.send_json({
                                        "type": "log",
                                        "data": f"❌ 补丁应用失败: {file_path} ({e})"
                                    })
                                except RuntimeError:
                                    pass

                        for file_info in create_files:
                            file_path = file_info.get("path")
                            content = file_info.get("content", "")
                            if not file_path:
                                continue
                            full_path = os.path.join(output_dir, file_path)
                            os.makedirs(os.path.dirname(full_path), exist_ok=True)
                            with open(full_path, 'w', encoding='utf-8') as f:
                                f.write(content)
                            applied_count += 1
                            try:
                                await websocket.send_json({
                                    "type": "log",
                                    "data": f"✓ 已创建文件: {file_path}"
                                })
                            except RuntimeError:
                                pass

                        for file_path in delete_files:
                            full_path = os.path.join(output_dir, file_path)
                            if os.path.exists(full_path):
                                try:
                                    os.remove(full_path)
                                    applied_count += 1
                                    await websocket.send_json({
                                        "type": "log",
                                        "data": f"✓ 已删除文件: {file_path}"
                                    })
                                except Exception as e:
                                    logger.error(f"删除文件失败 {file_path}: {e}")
                    else:
                        for idx, file_info in enumerate(files_to_modify, 1):
                            file_path = file_info.get("path")
                            new_content = file_info.get("new_content")

                            if file_path and new_content:
                                full_path = os.path.join(output_dir, file_path)

                                # 确保目录存在
                                os.makedirs(os.path.dirname(full_path), exist_ok=True)

                                # 写入文件
                                with open(full_path, 'w', encoding='utf-8') as f:
                                    f.write(new_content)

                                applied_count += 1
                                logger.info(f"已修改文件 [{idx}/{len(files_to_modify)}]: {file_path}")

                                try:
                                    await websocket.send_json({
                                        "type": "log",
                                        "data": f"✓ [{idx}/{len(files_to_modify)}] 已修改: {file_path}"
                                    })
                                except RuntimeError:
                                    pass

                    if applied_count == 0:
                        try:
                            await websocket.send_json({
                                "type": "log",
                                "data": "⚠️ 未应用任何修改（可能 diff 不匹配）"
                            })
                        except RuntimeError:
                            pass
                    else:
                        logger.info(f"代码修改完成，修改了 {applied_count} 个文件")
                        success = True
                    break

                except json.JSONDecodeError as e:
                    try:
                        await websocket.send_json({
                            "type": "log",
                            "data": f"JSON 解析失败 (尝试 {attempt + 1}/{max_retries}): {e}"
                        })
                    except RuntimeError:
                        pass
                    logger.error(f"JSON 解析失败 (尝试 {attempt + 1}): {e}")
                    if attempt == max_retries - 1:
                        try:
                            await websocket.send_json({
                                "type": "log",
                                "data": f"❌ 所有重试都失败，无法解析 AI 响应"
                            })
                        except RuntimeError:
                            pass
            else:
                try:
                    await websocket.send_json({
                        "type": "log",
                        "data": f"AI 响应格式不正确 (尝试 {attempt + 1}/{max_retries})"
                    })
                except RuntimeError:
                    pass
                if attempt == max_retries - 1:
                    try:
                        await websocket.send_json({
                            "type": "log",
                            "data": "❌ 所有重试都失败，AI 响应中没有找到 JSON"
                        })
                    except RuntimeError:
                        pass

        except Exception as e:
            try:
                await websocket.send_json({
                    "type": "log",
                    "data": f"修改失败 (尝试 {attempt + 1}/{max_retries}): {str(e)}"
                })
            except RuntimeError:
                pass
            logger.error(f"代码修改失败 (尝试 {attempt + 1}): {e}", exc_info=True)

    if not success:
        try:
            await websocket.send_json({
                "type": "message",
                "role": "assistant",
                "content": "⚠️ 代码修改失败。可能原因：\n1. AI 响应格式不正确\n2. 需求描述不够清晰\n\n请尝试更具体地描述您想要的修改。"
            })
        except RuntimeError:
            pass

    return success


async def deploy_project(project_name: str, output_dir: str, websocket: WebSocket, project_id: str, allow_auto_fix: bool = True):
    """部署项目到 Docker"""
    logger.info(f"开始部署项目: name={project_name}, output_dir={output_dir}")

    # 获取任务（在 try 之前）
    task = task_storage.get_task(project_id)

    try:
        try:
            await websocket.send_json({
                "type": "log",
                "data": "🐳 开始 Docker 部署流程..."
            })
        except RuntimeError:
            pass

        try:
            await websocket.send_json({
                "type": "log",
                "data": "🔨 正在构建 Docker 镜像（这可能需要 30-60 秒）..."
            })
        except RuntimeError:
            pass

        logger.info("调用 docker_manager.build_and_run")
        deployment_result = await docker_manager.build_and_run(project_name, output_dir)

        # 处理全栈项目和单体项目的不同返回格式
        if isinstance(deployment_result, dict) and deployment_result.get("type") == "fullstack":
            # 全栈项目
            backend = deployment_result["backend"]
            frontend = deployment_result["frontend"]
            logger.info(f"全栈项目部署成功 - 后端: {backend.port}, 前端: {frontend.port}")

            try:
                await websocket.send_json({
                    "type": "deploy_success",
                    "fullstack": True,
                    "backend_url": backend.url,
                    "backend_port": backend.port,
                    "frontend_url": frontend.url,
                    "frontend_port": frontend.port
                })
            except RuntimeError:
                pass

            try:
                await websocket.send_json({
                    "type": "message",
                    "role": "assistant",
                    "content": f"✅ 全栈应用部署成功！\n📡 后端: http://localhost:{backend.port}\n🌐 前端: http://localhost:{frontend.port}"
                })
            except RuntimeError:
                pass
        else:
            # 单体应用
            container_info = deployment_result
            logger.info(f"部署成功: url={container_info.url}, port={container_info.port}")

            try:
                await websocket.send_json({
                    "type": "deploy_success",
                    "url": container_info.url,
                    "port": container_info.port,
                    "app_kind": container_info.app_kind
                })
            except RuntimeError:
                pass

        # 更新任务状态（如果成功）
        if task:
            task_storage.update_task_status(
                project_id,
                TaskStatus.RUNNING,
                current_phase="运行中",
                progress_percentage=100
            )

    except Exception as e:
        logger.error(f"部署失败: {e}", exc_info=True)
        try:
            await websocket.send_json({
                "type": "deploy_error",
                "error": str(e)
            })
        except RuntimeError:
            pass

        if task:
            task_storage.update_task_status(
                project_id,
                TaskStatus.FAILED,
                error_message=str(e)
            )

        # 通用自动修复：适用于 Python/Node/前端等所有类型
        if allow_auto_fix:
            config = task.config or {"llm_type": "mock"} if task else {"llm_type": "mock"}
            if config.get("llm_type") != "mock":
                try:
                    await websocket.send_json({
                        "type": "message",
                        "role": "assistant",
                        "content": "检测到部署失败，正在自动修复并重试部署..."
                    })
                except RuntimeError:
                    pass

                await modify_project_code(
                    f"修复部署/构建失败。不要重新收集需求，保留现有功能并最小修改修复部署。\n错误信息: {str(e)}",
                    output_dir,
                    websocket,
                    project_id
                )

                # 重试部署（只重试一次，避免循环）
                await deploy_project(project_name, output_dir, websocket, project_id, allow_auto_fix=False)


# ==================== 原有代码 ====================

# 当前运行的任务
active_tasks: Dict[str, Dict] = {}

# 静态文件
app.mount("/static", StaticFiles(directory="static"), name="static")

# 存储执行历史
execution_history: list = []


@app.on_event("startup")
async def startup_event():
    """服务启动时检查未完成的任务"""
    print("\n" + "="*60)
    print("检查未完成的任务...")
    incomplete_tasks = task_storage.get_incomplete_tasks()
    if incomplete_tasks:
        print(f"发现 {len(incomplete_tasks)} 个未完成的任务:")
        for task in incomplete_tasks:
            print(f"  - {task.project_name} ({task.status.value})")
            # 将失败或运行中的任务标记为可恢复
            if task.status == TaskStatus.RUNNING:
                task_storage.update_task_status(
                    task.id,
                    TaskStatus.PAUSED,
                    error_message="服务重启，任务暂停"
                )
    else:
        print("没有未完成的任务")
    print("="*60 + "\n")


class WebSocketLogHandler:
    """捕获 stdout 并通过 WebSocket 发送"""

    def __init__(self, websocket: WebSocket, loop: asyncio.AbstractEventLoop):
        self.websocket = websocket
        self.loop = loop
        self.msg_queue = queue.Queue()
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._process_queue)
        self._thread.start()

    def _process_queue(self):
        """后台线程处理消息队列"""
        while not self._stop_event.is_set():
            try:
                msg = self.msg_queue.get(timeout=0.1)
                # 在主事件循环中执行发送
                asyncio.run_coroutine_threadsafe(
                    self._send_to_websocket(msg),
                    self.loop
                )
            except queue.Empty:
                continue
            except Exception:
                pass

    async def _send_to_websocket(self, message: dict):
        """发送消息到 WebSocket"""
        try:
            await self.websocket.send_json(message)
        except:
            pass

    def send_log(self, message: str):
        """添加日志到队列"""
        self.msg_queue.put({
            "type": "log",
            "data": message,
            "timestamp": datetime.now().isoformat()
        })

    def send_progress(self, event_type: str, data: dict):
        """发送进度更新"""
        self.msg_queue.put({
            "type": "metrics",
            "event": event_type,
            "data": data,
            "timestamp": datetime.now().isoformat()
        })

    def stop(self):
        """停止处理线程"""
        self._stop_event.set()
        self._thread.join(timeout=2)


class WebSocketLoggingHandler(logging.Handler):
    """将 logging 输出转发到 WebSocket"""

    def __init__(self, websocket: WebSocket, loop: asyncio.AbstractEventLoop):
        super().__init__(level=_ws_level)
        self.websocket = websocket
        self.loop = loop
        self.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))
        self._exclude_prefixes = ("uvicorn", "asyncio")

    def filter(self, record: logging.LogRecord) -> bool:
        return not record.name.startswith(self._exclude_prefixes)

    def emit(self, record: logging.LogRecord):
        try:
            message = self.format(record)
            asyncio.run_coroutine_threadsafe(
                self.websocket.send_json({
                    "type": "log",
                    "level": record.levelname.lower(),
                    "data": message,
                    "timestamp": datetime.now().isoformat()
                }),
                self.loop
            )
        except Exception:
            pass

class QueueStdout:
    """将 stdout 重定向到队列"""

    def __init__(self, log_handler: WebSocketLogHandler):
        self.handler = log_handler
        self.buffer = ""
        self.original_stdout = sys.stdout

    def write(self, text: str):
        # 仍然输出到原始控制台
        self.original_stdout.write(text)
        self.original_stdout.flush()

        # 累积到缓冲区
        self.buffer += text
        if '\n' in text:
            lines = self.buffer.split('\n')
            # 保留最后一个不完整的行在缓冲区
            self.buffer = lines[-1]
            # 发送完整的行
            for line in lines[:-1]:
                if line.strip():
                    self.handler.send_log(line)

    def flush(self):
        self.original_stdout.flush()
        if self.buffer.strip():
            self.handler.send_log(self.buffer)
            self.buffer = ""


class ConnectionManager:
    """WebSocket 连接管理"""

    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def send_progress(self, websocket: WebSocket, message: str, step: str = "info"):
        try:
            await websocket.send_json({
                "type": "progress",
                "step": step,
                "data": message,
                "timestamp": datetime.now().isoformat()
            })
        except RuntimeError:
            # WebSocket 已关闭，忽略发送错误
            pass
        except Exception:
            pass


manager = ConnectionManager()


def create_llm_client(config: dict):
    """根据配置创建 LLM 客户端"""
    client_type = config.get("llm_type", "mock")

    if client_type == "mock":
        mock_responses = {
            "规划": json.dumps({
                "project_analysis": {
                    "summary": "Web 生成的项目",
                    "key_features": ["自动生成的功能"],
                    "tech_stack_recommendation": {
                        "backend": "Python + FastAPI",
                        "frontend": "React + TypeScript",
                        "database": "SQLite"
                    }
                },
                "architecture": {
                    "pattern": "分层架构",
                    "components": ["API层", "业务逻辑层", "前端UI层"]
                },
                "tasks": [
                    {
                        "id": "FE-001",
                        "title": "前端项目初始化",
                        "description": "创建 React + TypeScript 项目",
                        "type": "frontend",
                        "dependencies": [],
                        "acceptance_criteria": ["项目可运行", "配置Tailwind"],
                        "output_files": ["package.json", "src/App.tsx"]
                    }
                ],
                "execution_order": [["FE-001"]]
            }),
            "代码": json.dumps({
                "files": [
                    {
                        "path": "package.json",
                        "content": json.dumps({
                            "name": "generated-app",
                            "version": "1.0.0",
                            "scripts": {
                                "start": "node server.js",
                                "dev": "node server.js"
                            },
                            "dependencies": {
                                "express": "^4.18.0"
                            }
                        }, indent=2)
                    },
                    {
                        "path": "server.js",
                        "content": "const express = require('express');\nconst app = express();\nconst port = 12000;\n\napp.get('/', (req, res) => {\n  res.json({ message: 'Hello from generated app!' });\n});\n\napp.listen(port, () => {\n  console.log(`Server running at http://localhost:${port}`);\n});\n"
                    }
                ],
                "description": "Mock 生成的代码"
            }),
            "评估": json.dumps({
                "overall_score": 85,
                "dimension_scores": {
                    "code_quality": 85,
                    "functionality": 85,
                    "test_coverage": 80,
                    "architecture": 85,
                    "consistency": 85
                },
                "decision": "APPROVE",
                "issues": [],
                "feedback": "代码质量良好"
            })
        }
        return MockLLMClient(responses=mock_responses)

    elif client_type == "openai":
        api_key = config.get("api_key") or os.getenv("OPENAI_API_KEY")
        return OpenAIClient(api_key=api_key)

    elif client_type == "anthropic":
        api_key = config.get("api_key") or os.getenv("ANTHROPIC_API_KEY")
        return AnthropicClient(api_key=api_key)

    elif client_type == "third_party":
        return ThirdPartyLLMClient(
            api_key=config.get("api_key", ""),
            base_url=config.get("base_url", ""),
            model=config.get("model", "deepseek-chat")
        )

    return MockLLMClient()


@app.get("/", response_class=HTMLResponse)
async def index():
    """主页面 - 重定向到 Dashboard"""
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/dashboard")


@app.get("/api/history")
async def get_history():
    """获取执行历史"""
    return {"history": execution_history}


@app.get("/api/tasks")
async def get_tasks(status: Optional[str] = None, limit: int = 100):
    """获取任务列表"""
    from task_storage import TaskStatus

    task_status = None
    if status:
        try:
            task_status = TaskStatus(status)
        except ValueError:
            pass

    tasks = task_storage.get_tasks(status=task_status, limit=limit)
    return {
        "tasks": [
            {
                "id": t.id,
                "project_name": t.project_name,
                "status": t.status.value,
                "progress_percentage": t.progress_percentage,
                "current_phase": t.current_phase,
                "created_at": t.created_at,
                "updated_at": t.updated_at,
                "error_message": t.error_message,
                "can_resume": t.status in [TaskStatus.PAUSED, TaskStatus.FAILED]
            }
            for t in tasks
        ]
    }


@app.get("/api/tasks/{task_id}")
async def get_task(task_id: str):
    """获取单个任务详情"""
    task = task_storage.get_task(task_id)
    if not task:
        return {"error": "任务不存在"}, 404

    return {
        "id": task.id,
        "project_name": task.project_name,
        "requirement": task.requirement,
        "config": task.config,
        "status": task.status.value,
        "output_dir": task.output_dir,
        "progress_percentage": task.progress_percentage,
        "current_phase": task.current_phase,
        "metrics": task.metrics,
        "error_message": task.error_message,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
        "can_resume": task.status in [TaskStatus.PAUSED, TaskStatus.FAILED]
    }


@app.post("/api/tasks/{task_id}/resume")
async def resume_task(task_id: str):
    """恢复/重试任务"""
    task = task_storage.get_task(task_id)
    if not task:
        return {"error": "任务不存在"}, 404

    if task.status not in [TaskStatus.PAUSED, TaskStatus.FAILED]:
        return {"error": f"任务状态为 {task.status.value}，无法恢复"}, 400

    # 重置任务状态为 pending，等待 WebSocket 连接来执行
    task_storage.update_task_status(
        task_id,
        TaskStatus.PENDING,
        error_message=None
    )

    return {
        "success": True,
        "message": "任务已重置为待执行状态，请在界面上连接执行",
        "task": {
            "id": task.id,
            "project_name": task.project_name,
            "requirement": task.requirement,
            "config": task.config
        }
    }


@app.delete("/api/tasks/{task_id}")
async def delete_task(task_id: str):
    """删除任务"""
    task = task_storage.get_task(task_id)
    if not task:
        return {"error": "任务不存在"}, 404

    task_storage.delete_task(task_id)
    return {"success": True, "message": "任务已删除"}


@app.get("/api/statistics")
async def get_statistics():
    """获取任务统计"""
    return task_storage.get_statistics()


# ==================== 聊天模式 WebSocket 端点 ====================

# 聊天会话存储
chat_sessions: Dict[str, Dict] = {}


@app.websocket("/ws/chat")
async def chat_websocket_endpoint(websocket: WebSocket):
    """聊天模式 WebSocket 端点"""
    await manager.connect(websocket)
    session_id = id(websocket)

    # 初始化会话
    if session_id not in chat_sessions:
        chat_sessions[session_id] = {
            "current_project": None,
            "messages": []
        }

    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action")

            if action == "chat":
                await handle_chat_message(websocket, data, session_id)
            elif action == "ping":
                await websocket.send_json({"type": "pong"})

    except WebSocketDisconnect:
        manager.disconnect(websocket)
        if session_id in chat_sessions:
            del chat_sessions[session_id]
    except Exception as e:
        try:
            await websocket.send_json({
                "type": "error",
                "data": f"错误: {str(e)}"
            })
        except RuntimeError:
            pass
        manager.disconnect(websocket)


async def handle_chat_message(websocket: WebSocket, data: Dict, session_id: str):
    """处理聊天消息"""
    content = data.get("content", "")
    project_id = data.get("project_id")

    if not content:
        return

    try:
        # 确定项目路径
        session = chat_sessions[session_id]
        if session["current_project"]:
            project_name = session["current_project"]
        else:
            # 新项目
            project_name = f"chat_project_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            session["current_project"] = project_name

            try:
                await websocket.send_json({
                    "type": "project_created",
                    "project_id": project_id or str(session_id),
                    "name": project_name
                })
            except RuntimeError:
                pass

        output_dir = f"./output/{project_name}"
        os.makedirs(output_dir, exist_ok=True)

        # 发送用户消息到聊天
        try:
            await websocket.send_json({
                "type": "message",
                "role": "user",
                "content": content
            })
        except RuntimeError:
            pass

        # 分析需求并生成/修改代码
        try:
            try:
                await websocket.send_json({
                    "type": "status_update",
                    "status": "正在分析需求..."
                })
            except RuntimeError:
                pass

            # 检查项目是否存在
            is_new_project = not os.path.exists(os.path.join(output_dir, "package.json")) and \
                              not os.path.exists(os.path.join(output_dir, "requirements.txt"))

            if is_new_project and ("创建" in content or "build" in content.lower() or "new" in content.lower()):
                # 新建项目
                try:
                    await websocket.send_json({
                        "type": "tool_call",
                        "tool": "generate_project",
                        "input": {"requirement": content}
                    })
                except RuntimeError:
                    pass

                try:
                    await websocket.send_json({
                        "type": "message",
                        "role": "assistant",
                        "content": f"正在根据你的需求生成项目..."
                    })
                except RuntimeError:
                    pass

                # 使用智能体生成项目
                await generate_project_with_agents(content, output_dir, websocket, project_id)

                try:
                    await websocket.send_json({
                        "type": "deploy_start"
                    })
                except RuntimeError:
                    pass

                # 部署项目
                try:
                    deployment_result = await docker_manager.build_and_run(project_name, output_dir)

                    # 处理全栈项目和单体项目的不同返回格式
                    if isinstance(deployment_result, dict) and deployment_result.get("type") == "fullstack":
                        # 全栈项目
                        backend = deployment_result["backend"]
                        frontend = deployment_result["frontend"]

                        try:
                            await websocket.send_json({
                                "type": "deploy_success",
                                "fullstack": True,
                                "backend_url": backend.url,
                                "backend_port": backend.port,
                                "frontend_url": frontend.url,
                                "frontend_port": frontend.port
                            })
                        except RuntimeError:
                            pass

                        try:
                            await websocket.send_json({
                                "type": "message",
                                "role": "assistant",
                                "content": f"✅ 全栈应用部署成功！\n📡 后端 API: http://localhost:{backend.port}\n🌐 前端页面: http://localhost:{frontend.port}"
                            })
                        except RuntimeError:
                            pass
                    else:
                        # 单体应用
                        container_info = deployment_result

                        try:
                            await websocket.send_json({
                                "type": "deploy_success",
                                "url": container_info.url,
                                "port": container_info.port,
                                "app_kind": container_info.app_kind
                            })
                        except RuntimeError:
                            pass

                        try:
                            await websocket.send_json({
                                "type": "message",
                                "role": "assistant",
                                "content": f"✅ 应用已部署成功！\n🔗 访问地址: http://localhost:{container_info.port}"
                            })
                        except RuntimeError:
                            pass

                    try:
                        await websocket.send_json({
                            "type": "message",
                            "role": "assistant",
                            "content": f"✅ 应用已部署成功！端口: {container_info.port}"
                        })
                    except RuntimeError:
                        pass

                except Exception as deploy_error:
                    try:
                        await websocket.send_json({
                            "type": "deploy_error",
                            "error": str(deploy_error)
                        })
                    except RuntimeError:
                        logger.info(f"WebSocket 已关闭，无法发送部署错误: {deploy_error}")

                    try:
                        await websocket.send_json({
                            "type": "message",
                            "role": "assistant",
                            "content": f"❌ 部署失败: {str(deploy_error)}\n\n可能是因为 Docker 未安装或项目配置不正确。"
                        })
                    except RuntimeError:
                        logger.info(f"WebSocket 已关闭，无法发送部署失败消息: {deploy_error}")

            elif not is_new_project:
                # 修改现有项目
                try:
                    await websocket.send_json({
                        "type": "message",
                        "role": "assistant",
                        "content": "正在修改代码..."
                    })
                except RuntimeError:
                    pass

                # 修改代码
                await modify_project_with_agents(content, output_dir, websocket)

                try:
                    await websocket.send_json({
                        "type": "deploy_start"
                    })
                except RuntimeError:
                    pass

                try:
                    container_info = await docker_manager.rebuild_project(project_name, output_dir)

                    try:
                            await websocket.send_json({
                                "type": "deploy_success",
                                "url": container_info.url,
                                "port": container_info.port,
                                "app_kind": container_info.app_kind
                            })
                    except RuntimeError:
                        pass

                    try:
                        await websocket.send_json({
                            "type": "message",
                            "role": "assistant",
                            "content": f"✅ 应用已更新！"
                        })
                    except RuntimeError:
                        pass

                except Exception as deploy_error:
                    try:
                        await websocket.send_json({
                            "type": "deploy_error",
                            "error": str(deploy_error)
                        })
                    except RuntimeError:
                        logger.info(f"WebSocket 已关闭，无法发送部署错误: {deploy_error}")

            else:
                try:
                    await websocket.send_json({
                        "type": "message",
                        "role": "assistant",
                        "content": "我理解你的需求。请使用'创建一个...'来开始新项目。"
                    })
                except RuntimeError:
                    pass

        except Exception as e:
            logger.error(f"处理聊天消息失败: {e}")
            try:
                await websocket.send_json({
                    "type": "message",
                    "role": "assistant",
                    "content": f"处理请求时出错: {str(e)}"
                })
            except RuntimeError:
                logger.info(f"WebSocket 已关闭，无法发送错误消息: {e}")

    except Exception as e:
        try:
            await websocket.send_json({
                "type": "error",
                "data": f"处理消息失败: {str(e)}"
            })
        except RuntimeError:
            logger.info(f"WebSocket 已关闭，无法发送错误消息: {e}")


async def generate_project_with_agents(requirement: str, output_dir: str, websocket: WebSocket, project_id: str = None):
    """使用智能体生成项目"""
    from agent_framework import MultiAgentWorkflow

    try:
        # 获取项目配置，如果没有提供 project_id 则使用默认 Mock 配置
        config = {"llm_type": "mock"}
        if project_id:
            task = task_storage.get_task(project_id)
            if task and task.config:
                config = task.config

        # 使用配置创建 LLM 客户端
        llm = create_llm_client(config)
        effective_catalog = _load_effective_catalog_for_task(task) if project_id and task else catalog_loader.load_effective_catalog()
        project_catalog_path = _get_project_catalog_path_by_task(task) if project_id and task else str(CatalogLoader.resolve_project_catalog_path(output_dir))
        workflow = MultiAgentWorkflow(
            project_name=os.path.basename(output_dir),
            llm_client=llm,
            output_dir=output_dir,
            max_iterations=1,
            catalog=effective_catalog,
            project_catalog_path=project_catalog_path,
            budget_policy=effective_catalog.get("budget_policy", config.get("budget_policy")),
            enable_testing=False,
            enable_bug_fix=False,
            enable_evaluation=False,
            generate_readme=False,
            generate_design_doc=False
        )

        # 运行工作流
        result = workflow.run(requirement)

        return result

    except Exception as e:
        logger.error(f"生成项目失败: {e}")
        raise


async def modify_project_with_agents(modification: str, output_dir: str, websocket: WebSocket):
    """使用智能体修改项目 - 带验证和自我修复的版本"""
    import os
    import re

    try:
        await websocket.send_json({
            "type": "tool_call",
            "tool": "modify_code",
            "input": {"modification": modification}
        })

        # 检测项目类型并获取 LLM 客户端
        llm_client = create_llm_client({"llm_type": "mock"})

        # 构建项目上下文
        context_info = {}
        if os.path.exists(os.path.join(output_dir, "main.py")):
            with open(os.path.join(output_dir, "main.py"), 'r', encoding='utf-8') as f:
                context_info["main.py"] = f.read()
        if os.path.exists(os.path.join(output_dir, "Dockerfile")):
            with open(os.path.join(output_dir, "Dockerfile"), 'r', encoding='utf-8') as f:
                context_info["Dockerfile"] = f.read()
        if os.path.exists(os.path.join(output_dir, "requirements.txt")):
            with open(os.path.join(output_dir, "requirements.txt"), 'r', encoding='utf-8') as f:
                context_info["requirements.txt"] = f.read()

        # 构建上下文字符串
        context_str = "\n\n".join([f"## {file}\n```\n{content[:500]}\n```" for file, content in context_info.items()])

        # 使用自我修复系统
        from agent_framework.core import SelfHealingAgent
        import asyncio

        def progress_callback(message: str):
            """进度回调"""
            logger.info(f"自我修复进度: {message}")
            # 使用 create_task 在后台发送异步消息
            asyncio.create_task(
                websocket.send_json({
                    "type": "message",
                    "role": "assistant",
                    "content": message
                })
            )

        # 创建自我修复 Agent
        healing_agent = SelfHealingAgent(
            llm_client=llm_client,
            project_path=output_dir,
            max_retries=3,
            on_progress=progress_callback
        )

        # 执行带验证的修复
        result = await healing_agent.fix_with_verification(
            problem=modification,
            context=context_str
        )

        # 发送最终结果
        if result == FixResult.SUCCESS:
            try:
                await websocket.send_json({
                    "type": "message",
                    "role": "assistant",
                    "content": "✅ 代码修复成功！已通过所有验证检查。"
                })
            except RuntimeError:
                pass

            # 运行最终验证
            verifier = healing_agent.verifier
            is_valid, errors = verifier.verify_all()

            if is_valid:
                logger.info("最终验证通过")
            else:
                logger.warning(f"最终验证仍有问题: {errors}")

            return {"success": True, "verified": True}

        elif result == FixResult.MAX_RETRIES:
            try:
                await websocket.send_json({
                    "type": "error",
                    "data": "❌ 修复失败：已达到最大重试次数。请检查错误日志并考虑手动修复。"
                })
            except RuntimeError:
                pass

            # 显示验证错误
            verifier = healing_agent.verifier
            is_valid, errors = verifier.verify_all()

            if errors:
                error_msg = "验证错误:\n" + "\n".join(errors[:5])
                try:
                    await websocket.send_json({
                        "type": "message",
                        "role": "assistant",
                        "content": error_msg
                    })
                except RuntimeError:
                    pass

            return {"success": False, "error": "max_retries"}

        else:
            return {"success": False, "error": "unknown"}

    except Exception as e:
        logger.error(f"修改项目失败: {e}", exc_info=True)
        try:
            await websocket.send_json({
                "type": "error",
                "data": f"修改失败: {str(e)}"
            })
        except RuntimeError:
            pass
        return {"success": False, "error": str(e)}


# ==================== Docker 管理 API ====================

@app.get("/api/containers")
async def list_containers():
    """列出所有容器"""
    containers = []
    for project_name, info in docker_manager.containers.items():
        status = await docker_manager.get_container_status(project_name)
        containers.append({
            "project_name": project_name,
            "container_id": info.container_id,
            "status": status.value if status else "unknown",
            "port": info.port,
            "url": info.url
        })
    return {"containers": containers}


@app.post("/api/containers/{project_name}/rebuild")
async def rebuild_container(project_name: str):
    """重新构建容器"""
    from agent_framework import MockLLMClient

    output_dir = f"./output/{project_name}"

    if not os.path.exists(output_dir):
        return {"error": "项目不存在"}, 404

    try:
        container_info = await docker_manager.rebuild_project(project_name, output_dir)
        return {
            "success": True,
            "url": container_info.url,
            "port": container_info.port
        }
    except Exception as e:
        return {"error": str(e)}, 500


@app.delete("/api/containers/{project_name}")
async def stop_container(project_name: str):
    """停止容器"""
    success = await docker_manager.stop_container(project_name)

    if success:
        return {"success": True}
    else:
        return {"error": "停止失败"}, 500


@app.get("/api/containers/{project_name}/logs")
async def get_container_logs(project_name: str, tail: int = 100):
    """获取容器日志"""
    logs = await docker_manager.get_container_logs(project_name, tail)
    return {"logs": logs}


# ==================== 原有 WebSocket 端点 ====================

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket 连接处理"""
    await manager.connect(websocket)

    try:
        # 连接建立后，检查是否有运行中的任务需要恢复监控
        running_tasks = [t for t in task_storage.get_tasks() if t.status == TaskStatus.RUNNING]
        if running_tasks:
            for task in running_tasks:
                # 发送任务信息，前端可以选择恢复监控
                await websocket.send_json({
                    "type": "task_running",
                    "data": {
                        "task_id": task.id,
                        "project_name": task.project_name,
                        "progress_percentage": task.progress_percentage,
                        "current_phase": task.current_phase,
                        "metrics": task.metrics or {}
                    }
                })

        while True:
            data = await websocket.receive_json()
            action = data.get("action")

            if action == "generate":
                await execute_generation(websocket, data)
            elif action == "resume":
                # 恢复已有任务
                task_id = data.get("task_id")
                if task_id:
                    await execute_generation(websocket, data, resume_task_id=task_id)
                else:
                    await websocket.send_json({
                        "type": "error",
                        "data": "缺少 task_id 参数"
                    })
            elif action == "restore_monitoring":
                # 恢复任务的监控显示（刷新后使用）
                task_id = data.get("task_id")
                if task_id:
                    await restore_monitoring(websocket, task_id)
            elif action == "ping":
                await websocket.send_json({"type": "pong"})

    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        # 尝试发送错误消息（如果连接仍然打开）
        try:
            await websocket.send_json({
                "type": "error",
                "data": f"错误: {str(e)}"
            })
        except RuntimeError:
            # WebSocket 已关闭，忽略发送错误
            pass
        manager.disconnect(websocket)


def run_workflow_in_thread(workflow, requirement, log_handler: WebSocketLogHandler, task_id: str = None):
    """在线程中运行工作流，同时捕获 stdout"""
    # 设置回调函数
    def on_progress(event_type, data):
        log_handler.send_progress(event_type, data)

    def on_task_start(task_id, task_type):
        log_handler.send_progress("task_start", {
            "task_id": task_id,
            "task_type": task_type,
            "timestamp": datetime.now().isoformat()
        })

    def on_task_complete(task_id, status, metrics):
        log_handler.send_progress("task_complete", {
            "task_id": task_id,
            "status": status,
            "duration": metrics.get("duration_seconds", 0),
            "timestamp": datetime.now().isoformat()
        })

    def on_token_usage(tokens):
        log_handler.send_progress("token_update", {"tokens": tokens})

    # 保存原始的 on_progress（可能是数据库更新回调）
    original_on_progress = workflow.on_progress

    def combined_on_progress(event_type, data):
        # 调用原始回调（数据库更新）
        if original_on_progress:
            original_on_progress(event_type, data)
        # 调用 WebSocket 发送
        on_progress(event_type, data)

    workflow.on_progress = combined_on_progress
    workflow.on_task_start = on_task_start
    workflow.on_task_complete = on_task_complete
    workflow.on_token_usage = on_token_usage

    # 重定向 stdout
    queue_stdout = QueueStdout(log_handler)
    old_stdout = sys.stdout
    old_stderr = sys.stderr

    try:
        sys.stdout = queue_stdout
        sys.stderr = queue_stdout

        result = workflow.run(requirement)

        # 发送最终指标
        metrics = workflow.get_metrics()
        print(f"[DEBUG] Final metrics phases: {metrics.get('phases', {})}")
        phases_data = {
            name: {
                "duration": data.get("duration_seconds", 0)
            }
            for name, data in metrics.get("phases", {}).items()
        }
        print(f"[DEBUG] Phases data to send: {phases_data}")
        log_handler.send_progress("final_metrics", {
            "total_duration": metrics.get("total_duration", 0),
            "tokens": metrics.get("tokens", {}),
            "phases": phases_data,
            "progress": metrics.get("progress", {})
        })

        return result
    except Exception as e:
        log_handler.send_log(f"错误: {str(e)}")
        raise
    finally:
        # 刷新缓冲区
        queue_stdout.flush()
        # 恢复 stdout
        sys.stdout = old_stdout
        sys.stderr = old_stderr


async def execute_generation(websocket: WebSocket, config: dict, resume_task_id: Optional[str] = None):
    """执行代码生成工作流

    Args:
        websocket: WebSocket 连接
        config: 配置字典
        resume_task_id: 要恢复的任务 ID（可选）
    """
    import uuid

    await manager.send_progress(websocket, "开始初始化...", "init")

    # 创建日志处理器
    loop = asyncio.get_event_loop()
    log_handler = WebSocketLogHandler(websocket, loop)

    task_id = resume_task_id or str(uuid.uuid4())
    task_record = None

    try:
        # 如果是恢复任务，获取现有记录
        if resume_task_id:
            task_record = task_storage.get_task(resume_task_id)
            if task_record:
                await manager.send_progress(websocket, f"恢复任务: {task_record.project_name}", "setup")
                project_name = task_record.project_name
                requirement = task_record.requirement
                output_dir = task_record.output_dir
                config = task_record.config
            else:
                await manager.send_progress(websocket, "任务不存在，创建新任务", "setup")
                resume_task_id = None

        # 如果是新任务，创建记录
        if not resume_task_id:
            project_name = config.get("project_name", "GeneratedProject")
            requirement = config.get("requirement", "")
            output_dir = f"./output/{project_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

            # 创建任务记录
            task_record = task_storage.create_task(
                task_id=task_id,
                project_name=project_name,
                requirement=requirement,
                config=config,
                output_dir=output_dir
            )

        # 更新任务状态为运行中
        task_storage.update_task_status(task_id, TaskStatus.RUNNING)
        active_tasks[task_id] = {
            "websocket": websocket,
            "start_time": datetime.now(),
            "config": config
        }

        await manager.send_progress(websocket, f"项目: {project_name}", "setup")
        await manager.send_progress(websocket, f"输出目录: {output_dir}", "setup")

        # 创建 LLM 客户端
        await manager.send_progress(websocket, f"创建 LLM 客户端: {config.get('llm_type', 'mock')}", "setup")
        llm_client = create_llm_client(config)
        effective_catalog = _load_effective_catalog_for_task(task_record)
        project_catalog_path = _get_project_catalog_path_by_task(task_record)

        workflow = MultiAgentWorkflow(
            project_name=project_name,
            llm_client=llm_client,
            output_dir=output_dir,
            max_iterations=config.get("max_iterations", 2),
            catalog=effective_catalog,
            project_catalog_path=project_catalog_path,
            budget_policy=effective_catalog.get("budget_policy", config.get("budget_policy")),
            enable_testing=config.get("enable_testing", True),
            enable_bug_fix=config.get("enable_bug_fix", True),
            enable_evaluation=config.get("enable_evaluation", True),
            generate_readme=config.get("generate_readme", True),
            generate_design_doc=config.get("generate_design_doc", True)
        )

        # 设置回调函数来更新任务状态
        original_on_progress = workflow.on_progress

        def on_progress_with_storage(event_type, data):
            # 调用原始回调
            if original_on_progress:
                original_on_progress(event_type, data)

            # 更新数据库存储
            if event_type == "phase_start":
                task_storage.update_task_status(
                    task_id,
                    TaskStatus.RUNNING,
                    current_phase=data.get("phase")
                )
            elif event_type == "task_complete":
                if data.get("progress"):
                    task_storage.update_task_status(
                        task_id,
                        TaskStatus.RUNNING,
                        progress_percentage=data["progress"].get("percentage", 0)
                    )
            elif event_type == "token_update":
                if data.get("tokens"):
                    task_storage.update_task_status(
                        task_id,
                        TaskStatus.RUNNING,
                        metrics={"tokens": data["tokens"]}
                    )
            elif event_type == "final_metrics":
                task_storage.update_task_status(
                    task_id,
                    TaskStatus.COMPLETED,
                    metrics=data,
                    progress_percentage=100
                )

        workflow.on_progress = on_progress_with_storage

        # 执行工作流
        await manager.send_progress(websocket, "开始执行工作流...", "start")

        # 在线程池中运行（捕获所有 print 输出）
        result = await loop.run_in_executor(
            None,
            run_workflow_in_thread,
            workflow,
            requirement,
            log_handler
        )

        # 标记任务完成
        if task_id not in active_tasks or active_tasks[task_id].get("status") != "cancelled":
            metrics = workflow.get_metrics()
            task_storage.update_task_status(
                task_id,
                TaskStatus.COMPLETED,
                metrics={
                    "total_duration": metrics.get("total_duration", 0),
                    "tokens": metrics.get("tokens", {}),
                    "phases": {
                        name: {"duration": data.get("duration_seconds", 0)}
                        for name, data in metrics.get("phases", {}).items()
                    }
                },
                progress_percentage=100
            )

        # 发送完成消息（检查连接是否仍然打开）
        try:
            await manager.send_progress(websocket, "执行完成!", "complete")
            await websocket.send_json({
                "type": "result",
                "data": {
                    "task_id": task_id,
                    "project_name": project_name,
                    "output_dir": output_dir,
                    "result": result
                }
            })
        except RuntimeError:
            pass

        # 保存到历史
        execution_history.append({
            "task_id": task_id,
            "project_name": project_name,
            "requirement": requirement,
            "output_dir": output_dir,
            "timestamp": datetime.now().isoformat(),
            "config": config
        })

    except Exception as e:
        error_msg = str(e)
        # 更新任务状态为失败
        task_storage.update_task_status(
            task_id,
            TaskStatus.FAILED,
            error_message=error_msg
        )

        # 发送错误消息（检查连接是否仍然打开）
        try:
            await websocket.send_json({
                "type": "error",
                "data": error_msg,
                "task_id": task_id
            })
        except RuntimeError:
            pass
    finally:
        if task_id in active_tasks:
            del active_tasks[task_id]
        log_handler.stop()


async def restore_monitoring(websocket: WebSocket, task_id: str):
    """恢复任务的监控显示"""
    task = task_storage.get_task(task_id)
    if not task:
        await websocket.send_json({
            "type": "error",
            "data": "任务不存在"
        })
        return

    # 发送任务的基本信息
    await websocket.send_json({
        "type": "task_info",
        "data": {
            "task_id": task.id,
            "project_name": task.project_name,
            "status": task.status.value,
            "progress_percentage": task.progress_percentage,
            "current_phase": task.current_phase,
            "metrics": task.metrics or {}
        }
    })

    # 如果任务已完成，发送最终指标
    if task.status == TaskStatus.COMPLETED and task.metrics:
        await websocket.send_json({
            "type": "metrics",
            "event": "final_metrics",
            "data": {
                "total_duration": task.metrics.get("total_duration", 0),
                "tokens": task.metrics.get("tokens", {}),
                "phases": {
                    name: {"duration": data.get("duration_seconds", 0)}
                    for name, data in (task.metrics.get("phases", {}) or {}).items()
                },
                "progress": {
                    "total_tasks": 1,
                    "completed_tasks": 1,
                    "failed_tasks": 0,
                    "percentage": 100
                }
            }
        })


if __name__ == "__main__":
    print("""
╔══════════════════════════════════════════════════════════════════════╗
║         Multi-Agent Framework Web UI                                 ║
║         多智能体软件开发框架 Web 界面                                ║
╚══════════════════════════════════════════════════════════════════════╝

访问地址: http://localhost:8000
    """)
    uvicorn.run(app, host="0.0.0.0", port=9215)
