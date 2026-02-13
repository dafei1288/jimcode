"""
Docker 容器管理模块
用于构建和运行生成的项目
"""
import docker
import docker.errors
import asyncio
import json
import logging
import os
import re
import subprocess
from typing import Dict, Optional, List, Union, Any
from dataclasses import dataclass
from enum import Enum


logger = logging.getLogger(__name__)

DEFAULT_NODE_PORT = 12000
DEFAULT_PYTHON_PORT = 12001
DEFAULT_PORT_RANGE = (12000, 20000)

class ContainerStatus(str, Enum):
    BUILDING = "building"
    RUNNING = "running"
    STOPPED = "stopped"
    ERROR = "error"
    IDLE = "idle"


@dataclass
class ContainerInfo:
    """容器信息"""
    container_id: str
    project_name: str
    status: ContainerStatus
    port: int
    url: str
    logs: List[str] = None
    app_kind: Optional[str] = None

    def __post_init__(self):
        if self.logs is None:
            self.logs = []


class DockerManager:
    """Docker 容器管理器"""

    def __init__(self):
        self.client = None
        self._connection_attempted = False

        # 容器管理
        self.containers: Dict[str, ContainerInfo] = {}
        self.port_range = DEFAULT_PORT_RANGE
        self.used_ports = set()

        # 项目输出目录
        self.output_base = "./output"

        # 初始化时更新已使用的端口列表
        self._update_used_ports_from_existing_containers()

    def _update_used_ports_from_existing_containers(self):
        """从现有容器更新已使用的端口列表"""
        if not self.client:
            return

        try:
            containers = self.client.containers.list(all=True)
            for container in containers:
                ports = container.attrs.get('NetworkSettings', {}).get('Ports', {})
                for port_bindings in ports.values():
                    if not port_bindings:
                        continue
                    for binding in port_bindings:
                        host_port = binding.get('HostPort')
                        if host_port:
                            # 转换为整数存储
                            self.used_ports.add(int(host_port))
            if self.used_ports:
                logger.info(f"检测到已使用的端口: {self.used_ports}")
                print(f"[INFO] 检测到已使用的 Docker 端口: {self.used_ports}")
        except Exception as e:
            logger.warning(f"获取现有容器端口失败: {e}")
    def _connect_docker(self):
        """连接 Docker（带缓存）"""
        if self._connection_attempted and self.client:
            return True

        try:
            print("[DEBUG] 尝试连接 Docker...")
            logger.info("尝试连接 Docker...")

            import docker as docker_module
            print(f"[DEBUG] docker 模块版本: {docker_module.__version__}")

            self.client = docker_module.from_env()
            print("[DEBUG] docker.from_env() 成功")

            # 测试连接
            result = self.client.ping()
            print(f"[DEBUG] Docker ping 结果: {result}")

            self._connection_attempted = True
            logger.info("Docker 连接成功")
            print("[INFO] Docker 连接成功")
            return True
        except ImportError as e:
            print(f"[ERROR] docker 模块未安装: {e}")
            logger.error(f"docker 模块未安装: {e}")
            self._connection_attempted = True
            self.client = None
            return False
        except Exception as e:
            print(f"[ERROR] Docker 连接失败: {e}")
            logger.error(f"Docker 连接失败: {e}")
            self._connection_attempted = True
            self.client = None
            return False

    def ensure_connection(self):
        """确保 Docker 已连接"""
        if not self.client:
            self._connect_docker()
            # 连接成功后更新已使用端口列表
            if self.client:
                self._update_used_ports_from_existing_containers()

        if not self.client:
            raise RuntimeError("Docker 未连接或未安装。请确保 Docker Desktop 已安装并正在运行。")

        return self.client

    def _get_available_port(self, exclude_ports: Optional[set] = None) -> int:
        """获取可用端口（实际检查端口可用性）"""
        if exclude_ports is None:
            exclude_ports = set()
        for port in range(*self.port_range):
            if port in exclude_ports:
                continue
            if port not in self.used_ports and self._is_port_available(port):
                self.used_ports.add(port)
                print(f"[DEBUG] 分配端口: {port}")
                return port
        raise RuntimeError("没有可用端口")

    def _reserve_port(self, exclude_ports: Optional[set] = None, preferred_port: Optional[int] = None):
        """预占用一个可用端口，返回 (port, socket)"""
        if exclude_ports is None:
            exclude_ports = set()
        import socket

        def _try_bind_port(port: int):
            if port in exclude_ports or port in self.used_ports:
                return None
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind(('0.0.0.0', port))
                sock.listen(1)
                self.used_ports.add(port)
                logger.info(f"预占用端口: {port}")
                print(f"[DEBUG] 预占用端口: {port}")
                return port, sock
            except OSError:
                sock.close()
                return None

        if preferred_port:
            bound = _try_bind_port(preferred_port)
            if bound:
                return bound

        for port in range(*self.port_range):
            bound = _try_bind_port(port)
            if bound:
                return bound
        raise RuntimeError("没有可用端口")

    def _release_reserved_port(self, port: Optional[int], sock) -> None:
        """释放预占用端口"""
        if sock:
            try:
                sock.close()
            except Exception:
                pass
        if port is not None:
            self._release_port(port)

    def _release_port(self, port: int):
        """释放端口"""
        self.used_ports.discard(port)

    def _detect_project_type(self, project_path: str) -> str:
        """智能检测项目类型 - 优先读取 .project-info.json（agent 生成的项目元数据）

        这是最可靠的方法，因为 agent 在生成代码时明确知道项目类型。
        """
        import os

        # 优先级 0：读取 .project-info.json（agent 生成的项目元数据）
        # 这是最可靠的方式，因为代码生成时 agent 明确知道项目类型
        project_info_path = os.path.join(project_path, ".project-info.json")
        if os.path.exists(project_info_path):
            try:
                with open(project_info_path, 'r', encoding='utf-8') as f:
                    import json
                    project_info = json.load(f)
                    project_type = project_info.get("project_type", "")
                    if project_type == "nodejs":
                        logger.info("从 .project-info.json 读取到 Node.js 项目")
                        return "node"
                    elif project_type == "python":
                        logger.info("从 .project-info.json 读取到 Python 项目")
                        return "python"
                    else:
                        logger.warning(f".project-info.json 存在但 project_type 未知: {project_type}")
            except Exception as e:
                logger.warning(f"读取 .project-info.json 失败: {e}，继续使用其他检测方法")

        # 优先级 1：检查 package.json（Node.js 项目的强标识）
        # package.json 是 Node.js 项目最可靠的标识，必须优先检查
        if os.path.exists(os.path.join(project_path, "package.json")):
            try:
                with open(os.path.join(project_path, "package.json"), 'r') as f:
                    import json
                    package = json.loads(f.read())
                    # 检查是否有明确的后端框架或前端框架
                    dependencies = package.get("dependencies", {})
                    dev_dependencies = package.get("devDependencies", {})
                    all_deps = {**dependencies, **dev_dependencies}

                    # 明确的 Node.js 后端框架
                    if any(dep in all_deps for dep in ['express', 'koa', 'nest', 'fastify', 'hapi']):
                        logger.info("检测到 Node.js 后端项目（基于 package.json）")
                        # 验证：确保有 JavaScript 入口文件
                        main_file = package.get("main")
                        entry_files = ["server.js", "app.js", "index.js", main_file] if main_file else ["server.js", "app.js", "index.js"]
                        for entry in entry_files:
                            if entry and os.path.exists(os.path.join(project_path, entry)):
                                logger.info(f"验证：找到入口文件 {entry}")
                                return "node"
                        logger.warning("package.json 存在但未找到 JavaScript 入口文件，继续检测...")

                    # 前端框架（React、Vue、Angular、Next、Nuxt、Vite 等）
                    if any(dep in all_deps for dep in ['react', 'vue', 'angular', 'next', 'nuxt', 'vite', 'svelte']):
                        logger.info("检测到 Node.js 前端项目（基于 package.json）")
                        return "node"

                    # 即使没有明确框架，只要有 package.json 且有 main 字段或脚本，也认为是 Node.js 项目
                    if package.get("main") or package.get("scripts"):
                        logger.info("检测到 Node.js 项目（基于 package.json 的 main 或 scripts）")
                        return "node"
            except Exception as e:
                logger.warning(f"解析 package.json 失败: {e}")

        # 优先级 2：检查其他 Node.js 标志文件
        node_files = ["yarn.lock", "package-lock.json", "tsconfig.json", ".npmrc"]
        if any(os.path.exists(os.path.join(project_path, f)) for f in node_files):
            # 验证：确保有 JavaScript 文件
            for js_file in ["server.js", "app.js", "index.js", "main.js"]:
                if os.path.exists(os.path.join(project_path, js_file)):
                    logger.info(f"检测到 Node.js 项目（基于 Node.js 标志文件和 {js_file}）")
                    return "node"

        # 优先级 3：检查 Python 主文件
        python_files = ["main.py", "app.py", "server.py", "manage.py"]
        for py_file in python_files:
            filepath = os.path.join(project_path, py_file)
            if os.path.exists(filepath):
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        content = f.read(500)  # 读更多字符以便更准确判断
                        # 检查是否真的是 Python web 项目
                        if 'from fastapi import' in content or 'import fastapi' in content or \
                           'from flask import' in content or 'import flask' in content or \
                           'from django' in content or 'import django' in content:
                            logger.info(f"检测到 Python Web 项目（基于 {py_file}）")
                            return "python"
                except Exception as e:
                    logger.warning(f"读取 {py_file} 失败: {e}")

        # 优先级 4：检查 requirements.txt（Python 项目的强标识）
        if os.path.exists(os.path.join(project_path, "requirements.txt")):
            try:
                with open(os.path.join(project_path, "requirements.txt"), 'r') as f:
                    content = f.read()
                    # 如果有 Python 依赖，认为是 Python 项目
                    if 'fastapi' in content or 'flask' in content or 'django' in content:
                        logger.info("检测到 Python 项目（基于 requirements.txt）")
                        return "python"
            except:
                pass

        # 优先级 5：检查 Dockerfile 内容来判断
        dockerfile_path = os.path.join(project_path, "Dockerfile")
        if os.path.exists(dockerfile_path):
            try:
                with open(dockerfile_path, 'r') as f:
                    content = f.read()
                    # 检查 Node.js 标识（优先于 Python，因为更容易误判）
                    if 'FROM node' in content and ('npm install' in content or 'npm ci' in content):
                        logger.info("基于 Dockerfile 内容检测到 Node.js 项目")
                        # 验证：确保有 JavaScript 文件
                        for js_file in ["server.js", "app.js", "index.js", "package.json"]:
                            if os.path.exists(os.path.join(project_path, js_file)):
                                logger.info(f"验证：找到 {js_file}")
                                return "node"

                    if 'FROM python' in content or 'pip install' in content:
                        logger.info("基于 Dockerfile 内容检测到 Python 项目")
                        return "python"
            except:
                pass

        # 最后尝试：检查实际存在的代码文件
        js_files = [f for f in os.listdir(project_path) if f.endswith('.js') and not f.startswith('.')]
        py_files = [f for f in os.listdir(project_path) if f.endswith('.py') and not f.startswith('.')]

        if js_files and not py_files:
            logger.info(f"检测到 Node.js 项目（基于 JavaScript 文件：{js_files}）")
            return "node"
        elif py_files and not js_files:
            logger.info(f"检测到 Python 项目（基于 Python 文件：{py_files}）")
            return "python"

        logger.warning(f"无法检测项目类型，路径: {project_path}")
        # 默认返回 unknown，让上层处理
        return "unknown"

    def _validate_node_project(self, project_path: str) -> Optional[str]:
        """验证是否是有效的 Node.js 项目

        Returns:
            None 如果是有效的 Node.js 项目
            错误消息字符串 如果验证失败
        """
        # 检查 package.json
        package_json_path = os.path.join(project_path, "package.json")
        if not os.path.exists(package_json_path):
            return "缺少 package.json"

        # 读取 package.json，判断是否为前端项目
        is_frontend = False
        scripts = {}
        try:
            with open(package_json_path, "r", encoding="utf-8") as f:
                import json
                package = json.load(f)
                scripts = package.get("scripts", {}) or {}
                dependencies = package.get("dependencies", {})
                dev_dependencies = package.get("devDependencies", {})
                all_deps = {**dependencies, **dev_dependencies}
                frontend_markers = ["react", "vue", "angular", "next", "nuxt", "vite", "svelte"]
                is_frontend = any(dep in all_deps for dep in frontend_markers)
        except Exception:
            pass

        if is_frontend:
            # 前端项目不需要 server.js 入口，确保有构建/预览/启动脚本即可
            if any(k in scripts for k in ["dev", "build", "preview", "start"]):
                return None
            return "前端项目缺少可用的脚本（dev/build/preview/start）"

        # 检查是否有 JavaScript 入口文件
        entry_files = ["server.js", "app.js", "index.js", "main.js"]
        has_entry = False
        for entry in entry_files:
            if os.path.exists(os.path.join(project_path, entry)):
                has_entry = True
                break

        if not has_entry:
            return "缺少 JavaScript 入口文件（server.js、app.js、index.js 或 main.js）"

        # 检查是否有 Python 文件（可能是类型误判）
        py_files = [f for f in os.listdir(project_path) if f.endswith('.py') and not f.startswith('.')]
        if py_files:
            # 检查是否是真正的 Python Web 项目
            for py_file in py_files:
                try:
                    with open(os.path.join(project_path, py_file), 'r', encoding='utf-8') as f:
                        content = f.read(500)
                        if 'from fastapi import' in content or 'import flask' in content:
                            return f"检测到 Python Web 文件 {py_file}，可能类型误判"
                except:
                    pass

        return None  # 验证通过

    def _detect_node_app_kind(self, project_path: str) -> str:
        """检测 Node.js 项目属于前端还是后端"""
        package_json_path = os.path.join(project_path, "package.json")
        frontend_markers = ["react", "vue", "angular", "next", "nuxt", "vite", "svelte", "preact", "solid", "astro"]
        backend_markers = ["express", "koa", "nest", "fastify", "hapi"]
        config_files = [
            "vite.config.js", "vite.config.ts",
            "next.config.js", "next.config.mjs",
            "nuxt.config.js", "nuxt.config.ts",
            "angular.json", "svelte.config.js", "astro.config.mjs"
        ]

        # 静态前端优先（即使是 Express 也可能托管前端）
        if os.path.exists(os.path.join(project_path, "public", "index.html")):
            return "frontend"
        if os.path.exists(os.path.join(project_path, "src")) and os.path.exists(os.path.join(project_path, "index.html")):
            return "frontend"
        if os.path.exists(os.path.join(project_path, "public", "index.htm")):
            return "frontend"

        # 依赖/脚本特征
        if os.path.exists(package_json_path):
            try:
                with open(package_json_path, "r", encoding="utf-8") as f:
                    package = json.load(f)
                dependencies = package.get("dependencies", {})
                dev_dependencies = package.get("devDependencies", {})
                all_deps = {**dependencies, **dev_dependencies}
                scripts = package.get("scripts", {}) or {}
                script_text = " ".join([str(v) for v in scripts.values()]).lower()

                if any(dep in all_deps for dep in frontend_markers):
                    return "frontend"
                if any(marker in script_text for marker in ["vite", "next", "nuxt", "react-scripts", "astro", "svelte-kit"]):
                    return "frontend"
                if any(dep in all_deps for dep in backend_markers):
                    return "backend"
            except Exception:
                pass

        # 配置文件与目录结构特征
        if any(os.path.exists(os.path.join(project_path, f)) for f in config_files):
            return "frontend"
        if os.path.exists(os.path.join(project_path, "src")) and os.path.exists(os.path.join(project_path, "index.html")):
            return "frontend"
        if os.path.exists(os.path.join(project_path, "public", "index.html")):
            return "frontend"
        if os.path.exists(os.path.join(project_path, "public", "index.htm")):
            return "frontend"

        # 入口文件偏后端
        for entry in ["server.js", "app.js", "index.js", "main.js"]:
            if os.path.exists(os.path.join(project_path, entry)):
                return "backend"

        return "unknown"

    def _coerce_port(self, value, fallback: int) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return fallback

    def _sanitize_dockerignore(self, project_path: str) -> None:
        """确保 .dockerignore 可被本机默认编码读取（Windows 下避免 gbk 解码错误）"""
        dockerignore = os.path.join(project_path, ".dockerignore")
        if not os.path.exists(dockerignore):
            return
        try:
            with open(dockerignore, 'r', encoding='gbk') as f:
                f.read()
            return
        except UnicodeDecodeError:
            pass
        except Exception as e:
            logger.warning(f"读取 .dockerignore 失败: {e}")
            return

        try:
            with open(dockerignore, 'rb') as f:
                raw = f.read()
            try:
                text = raw.decode('utf-8')
            except UnicodeDecodeError:
                text = raw.decode('latin-1', errors='ignore')
            # 以 gbk 重写，避免 docker-py 默认编码读取失败
            with open(dockerignore, 'w', encoding='gbk', errors='ignore') as f:
                f.write(text.replace('\r\n', '\n'))
            logger.warning("已重写 .dockerignore 编码为 GBK，避免构建失败")
        except Exception as e:
            logger.warning(f"重写 .dockerignore 失败: {e}")

    def _pick_compose_host_port(self, ports: Dict) -> Optional[int]:
        """从端口映射中选择最合适的宿主端口"""
        preferred_ports = {
            80,
            3000,
            5173,
            8080,
            4173,
            4000,
            DEFAULT_NODE_PORT,
            DEFAULT_PYTHON_PORT
        }
        selected_port = None
        for container_port, bindings in ports.items():
            if not bindings:
                continue
            for binding in bindings:
                host_port = binding.get('HostPort')
                if not host_port:
                    continue
                try:
                    host_port_int = int(host_port)
                except ValueError:
                    continue
                if str(container_port).startswith("80") or host_port_int in preferred_ports:
                    return host_port_int
                if selected_port is None:
                    selected_port = host_port_int
        return selected_port

    def _extract_compose_service_infos(self, containers: List) -> List[Dict]:
        """从 compose 容器中提取服务信息"""
        infos = []
        for container in containers:
            labels = container.labels or {}
            service = labels.get("com.docker.compose.service", "")
            ports = container.attrs.get('NetworkSettings', {}).get('Ports', {})
            host_port = self._pick_compose_host_port(ports)
            if not host_port:
                continue
            name_lower = service.lower()
            app_kind = "frontend" if any(k in name_lower for k in ["web", "frontend", "client", "ui", "app"]) else "backend"
            infos.append({
                "container": container,
                "service": service,
                "host_port": host_port,
                "app_kind": app_kind
            })
        return infos

    def _select_primary_compose_container(self, containers: List):
        """从 Docker Compose 容器中选择主要服务"""
        candidates = []
        preferred_ports = {
            80,
            3000,
            5173,
            8080,
            4173,
            4000,
            DEFAULT_NODE_PORT,
            DEFAULT_PYTHON_PORT
        }
        for container in containers:
            labels = container.labels or {}
            service = labels.get("com.docker.compose.service", "")
            ports = container.attrs.get('NetworkSettings', {}).get('Ports', {})
            for container_port, bindings in ports.items():
                if not bindings:
                    continue
                for binding in bindings:
                    host_port = binding.get('HostPort')
                    if not host_port:
                        continue
                    try:
                        host_port_int = int(host_port)
                    except ValueError:
                        continue
                    score = 0
                    name_lower = service.lower()
                    if any(k in name_lower for k in ["web", "frontend", "client", "ui", "app"]):
                        score += 3
                    if str(container_port).startswith("80") or host_port_int in preferred_ports:
                        score += 2
                    candidates.append({
                        "container": container,
                        "service": service,
                        "host_port": host_port_int,
                        "score": score
                    })

        if not candidates:
            return None

        candidates.sort(key=lambda x: x["score"], reverse=True)
        return candidates[0]

    async def _build_and_run_compose(self, project_name: str, project_path: str) -> Union[ContainerInfo, Dict[str, ContainerInfo]]:
        """使用 Docker Compose 构建并运行项目"""
        safe_name = re.sub(r'[^a-zA-Z0-9._-]', '-', project_name).lower()
        safe_name = re.sub(r'-+', '-', safe_name).strip('-')
        if not safe_name:
            safe_name = "app"

        project_path_abs = os.path.abspath(project_path)
        compose_file = os.path.join(project_path_abs, "docker-compose.yml")

        def build_cmd(binary: str):
            return [binary, "compose", "-f", compose_file, "-p", safe_name, "up", "-d", "--build"]

        async def run_cmd(cmd: List[str]):
            return await asyncio.to_thread(
                subprocess.run,
                cmd,
                cwd=project_path_abs,
                capture_output=True,
                text=True
            )

        # 优先使用 docker compose
        result = await run_cmd(build_cmd("docker"))
        if result.returncode != 0:
            # 尝试 docker-compose
            fallback = ["docker-compose", "-f", compose_file, "-p", safe_name, "up", "-d", "--build"]
            result = await run_cmd(fallback)

        if result.returncode != 0:
            error_output = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(f"Docker Compose 启动失败: {error_output}")

        # 获取 compose 相关容器
        containers = self.client.containers.list(
            all=True,
            filters={"label": f"com.docker.compose.project={safe_name}"}
        )
        if not containers:
            raise RuntimeError("Docker Compose 启动成功但未找到容器")

        service_infos = self._extract_compose_service_infos(containers)
        frontend_info = next((info for info in service_infos if info["app_kind"] == "frontend"), None)
        backend_info = next((info for info in service_infos if info["app_kind"] == "backend"), None)
        if frontend_info and backend_info:
            frontend_container = frontend_info["container"]
            backend_container = backend_info["container"]

            frontend_ci = ContainerInfo(
                container_id=frontend_container.id,
                project_name=f"{safe_name}-frontend",
                status=ContainerStatus.RUNNING,
                port=frontend_info["host_port"],
                url=f"http://localhost:{frontend_info['host_port']}",
                app_kind="frontend"
            )
            backend_ci = ContainerInfo(
                container_id=backend_container.id,
                project_name=f"{safe_name}-backend",
                status=ContainerStatus.RUNNING,
                port=backend_info["host_port"],
                url=f"http://localhost:{backend_info['host_port']}",
                app_kind="backend"
            )

            # 记录主要入口（默认前端）
            self.containers[safe_name] = frontend_ci
            self.containers[f"{safe_name}-frontend"] = frontend_ci
            self.containers[f"{safe_name}-backend"] = backend_ci

            logger.info(f"Compose 启动成功(全栈): project={safe_name}, frontend={frontend_info['service']}, backend={backend_info['service']}")
            return {
                "type": "fullstack",
                "backend": backend_ci,
                "frontend": frontend_ci
            }

        selected = self._select_primary_compose_container(containers)
        if not selected:
            raise RuntimeError("无法从 Docker Compose 容器中解析端口")

        container = selected["container"]
        host_port = selected["host_port"]
        service = selected["service"]
        app_kind = "frontend" if any(k in service.lower() for k in ["web", "frontend", "client", "ui"]) else "backend"

        info = ContainerInfo(
            container_id=container.id,
            project_name=safe_name,
            status=ContainerStatus.RUNNING,
            port=host_port,
            url=f"http://localhost:{host_port}",
            app_kind=app_kind
        )

        self.containers[safe_name] = info
        logger.info(f"Compose 启动成功: project={safe_name}, service={service}, port={host_port}")
        return info

    def _validate_python_project(self, project_path: str) -> Optional[str]:
        """验证是否是有效的 Python 项目

        Returns:
            None 如果是有效的 Python 项目
            错误消息字符串 如果验证失败
        """
        # 检查是否有 Python 主文件
        py_files = ["main.py", "app.py", "server.py", "manage.py"]
        has_main = False
        for py_file in py_files:
            if os.path.exists(os.path.join(project_path, py_file)):
                # 验证是真正的 Web 项目
                try:
                    with open(os.path.join(project_path, py_file), 'r', encoding='utf-8') as f:
                        content = f.read(500)
                        if 'from fastapi import' in content or 'import fastapi' in content or \
                           'from flask import' in content or 'import flask' in content or \
                           'from django' in content or 'import django' in content:
                            has_main = True
                            break
                except:
                    pass

        if not has_main:
            return "缺少 Python Web 主文件（main.py、app.py、server.py 或 manage.py）"

        # 检查 requirements.txt
        if not os.path.exists(os.path.join(project_path, "requirements.txt")):
            return "缺少 requirements.txt"

        # 检查是否有 package.json（可能是类型误判）
        package_json_path = os.path.join(project_path, "package.json")
        if os.path.exists(package_json_path):
            try:
                with open(package_json_path, 'r') as f:
                    import json
                    package = json.load(f)
                    dependencies = package.get("dependencies", {})
                    # 检查是否有明确的后端框架
                    if any(dep in dependencies for dep in ['express', 'koa', 'nest', 'fastify']):
                        return "检测到 Node.js 后端框架（express、koa 等），可能类型误判"
            except:
                pass

        return None  # 验证通过

    def _read_project_info(self, project_path: str) -> Optional[Dict]:
        """读取 .project-info.json 项目元数据

        Returns:
            项目信息字典，如果文件不存在或解析失败则返回 None
        """
        import os
        import json

        project_info_path = os.path.join(project_path, ".project-info.json")
        if not os.path.exists(project_info_path):
            return None

        try:
            with open(project_info_path, 'r', encoding='utf-8') as f:
                project_info = json.load(f)
                logger.info(f"成功读取 .project-info.json: {project_info}")
                return project_info
        except Exception as e:
            logger.warning(f"读取 .project-info.json 失败: {e}")
            return None

    def _read_resource_plan(self, project_path: str) -> Dict[str, Any]:
        """读取 resource_plan.json（可选）。"""
        plan_path = os.path.join(project_path, "resource_plan.json")
        if not os.path.exists(plan_path):
            return {}
        try:
            with open(plan_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception as e:
            logger.warning(f"读取 resource_plan.json 失败: {e}")
        return {}

    def _resolve_resource_plan(self, project_path: str, role: str) -> Dict[str, Any]:
        """解析指定角色的资源计划，返回标准化字典。"""
        plan = self._read_resource_plan(project_path)
        role_cfg = {}
        if isinstance(plan.get(role), dict):
            role_cfg = plan.get(role, {})
        elif isinstance(plan.get("default"), dict):
            role_cfg = plan.get("default", {})

        result: Dict[str, Any] = {}
        if "port" in role_cfg:
            port = self._coerce_port(role_cfg.get("port"), 0)
            if port > 0:
                result["port"] = port
        if "container_port" in role_cfg:
            container_port = self._coerce_port(role_cfg.get("container_port"), 0)
            if container_port > 0:
                result["container_port"] = container_port
        env = role_cfg.get("env", {})
        if isinstance(env, dict):
            result["env"] = {
                str(k): str(v)
                for k, v in env.items()
                if v is not None
            }
        else:
            result["env"] = {}
        return result

    def _detect_fullstack_project(self, project_path: str) -> Dict[str, str]:
        """检测是否是全栈项目，返回 {'backend': 'python'|'node', 'frontend': path}

        修复版：优先检查 Node.js 后端，避免误判
        """
        has_backend = False
        backend_type = None
        frontend_path = None

        # 检查前端（优先检查，因为前端目录通常很明显）
        for frontend_dir in ["frontend", "client", "web", "ui"]:
            potential_frontend = os.path.join(project_path, frontend_dir)
            if os.path.exists(potential_frontend):
                # 检查是否有前端特征文件
                if (os.path.exists(os.path.join(potential_frontend, "package.json")) and
                    os.path.exists(os.path.join(potential_frontend, "src"))):
                    frontend_path = potential_frontend
                    logger.info(f"检测到前端目录: {frontend_dir}")
                    break

        # 检查后端（优先检查 Node.js，避免误判）
        # 先检查是否有 Node.js 后端的明确标识
        package_json_path = os.path.join(project_path, "package.json")
        if os.path.exists(package_json_path):
            try:
                with open(package_json_path, 'r') as f:
                    import json
                    package = json.load(f)
                    dependencies = package.get("dependencies", {})
                    # 检查是否有后端框架
                    if any(dep in dependencies for dep in ['express', 'koa', 'nest', 'fastify', 'hapi']):
                        has_backend = True
                        backend_type = "node"
                        logger.info("检测到 Node.js 后端（基于 package.json）")
            except:
                pass

        # 如果不是 Node.js 后端，检查是否有 Node.js 后端文件
        if not has_backend:
            for js_file in ["server.js", "app.js", "index.js"]:
                if os.path.exists(os.path.join(project_path, js_file)):
                    # 验证是真正的后端文件（检查是否包含 express、http 等关键词）
                    try:
                        with open(os.path.join(project_path, js_file), 'r', encoding='utf-8') as f:
                            content = f.read(500)
                            if any(keyword in content for keyword in ['express', 'http.createServer', 'app.listen', 'server.']):
                                has_backend = True
                                backend_type = "node"
                                logger.info(f"检测到 Node.js 后端（基于 {js_file}）")
                                break
                    except:
                        pass

        # 最后检查 Python 后端
        if not has_backend:
            for py_file in ["main.py", "app.py", "server.py"]:
                if os.path.exists(os.path.join(project_path, py_file)):
                    has_backend = True
                    backend_type = "python"
                    logger.info(f"检测到 Python 后端（基于 {py_file}）")
                    break

        if has_backend and frontend_path:
            return {"backend": backend_type, "frontend": frontend_path}
        return None

    async def build_and_run(self, project_name: str, project_path: str) -> Union[ContainerInfo, Dict[str, ContainerInfo]]:
        """构建并运行项目 - 支持全栈项目

        Returns:
            - 单体应用: ContainerInfo
            - 全栈应用: {"type": "fullstack", "backend": ContainerInfo, "frontend": ContainerInfo}
        """
        # 确保连接
        self.ensure_connection()

        logger.info(f"开始构建项目: {project_name}, 路径: {project_path}")
        print(f"[INFO] 开始构建项目: {project_name}")

        # 如果存在 docker-compose.yml，优先使用 Docker Compose 启动
        compose_file = os.path.join(project_path, "docker-compose.yml")
        if os.path.exists(compose_file):
            logger.info("检测到 docker-compose.yml，使用 Docker Compose 部署")
            print("[INFO] 检测到 docker-compose.yml，使用 Docker Compose 部署")
            return await self._build_and_run_compose(project_name, project_path)

        # 诊断信息：列出项目目录中的文件
        try:
            files = os.listdir(project_path)
            logger.info(f"项目目录内容: {files}")
            print(f"[DEBUG] 项目目录: {', '.join(files[:20])}")  # 只显示前20个文件
        except Exception as e:
            logger.warning(f"无法列出项目目录: {e}")

        # 检查是否是全栈项目
        fullstack_info = self._detect_fullstack_project(project_path)

        if fullstack_info:
            print(f"[INFO] 检测到全栈项目，分别构建前后端...")
            logger.info(f"全栈项目: backend={fullstack_info['backend']}, frontend={fullstack_info['frontend']}")

            # 构建后端
            backend_container = await self._build_single_service(
                f"{project_name}-backend",
                project_path,
                fullstack_info['backend'],
                service_role="backend",
                resource_plan_root=project_path
            )

            # 构建前端
            frontend_container = await self._build_single_service(
                f"{project_name}-frontend",
                fullstack_info['frontend'],
                "node",
                service_role="frontend",
                resource_plan_root=project_path
            )

            return {
                "type": "fullstack",
                "backend": backend_container,
                "frontend": frontend_container
            }

        # 单体应用
        project_type = self._detect_project_type(project_path)
        logger.info(f"检测到的项目类型: {project_type}")
        print(f"[DEBUG] 检测到的项目类型: {project_type}")

        if project_type == "unknown":
            # 无法检测项目类型，提供详细的诊断信息
            error_details = []
            error_details.append(f"项目路径: {project_path}")

            # 检查各种标识文件
            if os.path.exists(os.path.join(project_path, "package.json")):
                error_details.append("✓ 存在 package.json")
            else:
                error_details.append("✗ 不存在 package.json")

            if os.path.exists(os.path.join(project_path, "requirements.txt")):
                error_details.append("✓ 存在 requirements.txt")
            else:
                error_details.append("✗ 不存在 requirements.txt")

            if os.path.exists(os.path.join(project_path, "Dockerfile")):
                error_details.append("✓ 存在 Dockerfile")
            else:
                error_details.append("✗ 不存在 Dockerfile")

            # 列出代码文件
            js_files = [f for f in os.listdir(project_path) if f.endswith('.js')]
            py_files = [f for f in os.listdir(project_path) if f.endswith('.py')]
            if js_files:
                error_details.append(f"JavaScript 文件: {', '.join(js_files)}")
            if py_files:
                error_details.append(f"Python 文件: {', '.join(py_files)}")

            raise RuntimeError(f"无法检测项目类型。\n诊断信息:\n" + "\n".join(error_details))

        if project_type == "node":
            return await self._build_node_project(project_name, project_path, resource_plan_root=project_path)
        elif project_type == "python":
            return await self._build_python_project(project_name, project_path, resource_plan_root=project_path)
        else:
            raise RuntimeError(f"不支持的项目类型: {project_type}")

    async def _build_single_service(
        self,
        service_name: str,
        service_path: str,
        service_type: str,
        service_role: Optional[str] = None,
        resource_plan_root: Optional[str] = None
    ):
        """构建单个服务（前后端通用）"""
        if service_type == "node":
            return await self._build_node_project(
                service_name,
                service_path,
                service_role=service_role,
                resource_plan_root=resource_plan_root or service_path
            )
        elif service_type == "python":
            return await self._build_python_project(
                service_name,
                service_path,
                service_role=service_role,
                resource_plan_root=resource_plan_root or service_path
            )
        else:
            raise RuntimeError(f"不支持的服务类型: {service_type}")

    async def _build_node_project(
        self,
        project_name: str,
        project_path: str,
        service_role: Optional[str] = None,
        resource_plan_root: Optional[str] = None
    ) -> ContainerInfo:
        """构建 Node.js 项目 - 优先使用 .project-info.json 中的配置"""
        # 读取项目元数据（如果存在）
        project_info = self._read_project_info(project_path)
        app_kind = self._detect_node_app_kind(project_path)
        role = service_role or (app_kind if app_kind in {"frontend", "backend"} else "default")
        resource_plan = self._resolve_resource_plan(resource_plan_root or project_path, role)
        resource_env = resource_plan.get("env", {})

        if project_info:
            project_info = dict(project_info)
            if resource_plan.get("container_port"):
                project_info["port"] = resource_plan["container_port"]
            logger.info(f"使用 .project-info.json 配置: {project_info}")
            print(f"[INFO] 使用项目元数据配置: project_type={project_info.get('project_type')}, port={project_info.get('port')}")
        else:
            logger.info("未找到 .project-info.json，使用默认配置")
            print("[INFO] 未找到项目元数据文件，使用默认配置")
        container_port = self._coerce_port(
            project_info.get("port") if project_info else None,
            DEFAULT_NODE_PORT
        )

        # 验证：确保这真的是一个 Node.js 项目
        validation_error = self._validate_node_project(project_path)
        if validation_error:
            logger.error(f"Node.js 项目验证失败: {validation_error}")
            raise RuntimeError(f"这不是一个有效的 Node.js 项目: {validation_error}")

        # 清理项目名称，用于 Docker 标签和容器名称
        # 只保留字母、数字、下划线、连字符和点
        import re
        import socket
        safe_name = re.sub(r'[^a-zA-Z0-9._-]', '-', project_name).lower()
        # 确保不以连字符开头或结尾，且没有连续的连字符
        safe_name = re.sub(r'-+', '-', safe_name).strip('-')
        # 如果为空，使用默认名称
        if not safe_name:
            safe_name = "app"

        container_name = f"app-{safe_name}"

        # 清理可能存在的同名容器
        await self._cleanup_existing_container(container_name)

        # 根据 .project-info.json 配置 Dockerfile 和启动脚本
        if project_info:
            self._configure_node_project_from_info(project_path, project_info)
        else:
            # 确保 package.json 有 start 脚本（回退方案）
            self._ensure_node_start_script(project_path)

        # 创建 Dockerfile（如果不存在）
        dockerfile_path = os.path.join(project_path, "Dockerfile")
        if not os.path.exists(dockerfile_path):
            self._create_node_dockerfile(project_path)
        if app_kind != "unknown":
            logger.info(f"检测到 Node.js 项目类型: {app_kind}")

        # 获取可用端口（带重试机制）
        max_retries = 10
        port = None
        last_error = None
        attempted_ports = set()
        reserved_socket = None
        preferred_host_port = resource_plan.get("port")

        for attempt in range(max_retries):
            selected_new_port = False
            if port is None:
                preferred = preferred_host_port if preferred_host_port and preferred_host_port not in attempted_ports else None
                port, reserved_socket = self._reserve_port(exclude_ports=attempted_ports, preferred_port=preferred)
                attempted_ports.add(port)
                selected_new_port = True

            if selected_new_port:
                print(f"[DEBUG] 尝试使用端口: {port} (第 {attempt + 1}/{max_retries} 次)")
                logger.info(f"尝试使用端口: {port} (第 {attempt + 1}/{max_retries} 次)")

            try:
                # 尝试构建和运行
                return await self._build_and_run_node(
                    safe_name,
                    container_name,
                    project_path,
                    container_port,
                    port,
                    reserved_socket,
                    app_kind=app_kind,
                    env_vars=resource_env
                )
            except Exception as e:
                last_error = e
                error_str = str(e)

                # 分析错误类型并尝试自动修复
                fix_result = await self._analyze_and_fix_error(e, project_path, "node", attempt + 1)

                if fix_result == "retry":
                    # 修复成功，重试
                    logger.info(f"错误已修复，重新尝试构建...")
                    print(f"[INFO] 错误已修复，重新尝试构建...")
                    continue
                elif fix_result == "skip_port_error":
                    # 端口错误，尝试下一个端口
                    if "port is already allocated" in error_str or "already allocated" in error_str:
                        occupied_port = port
                        self._release_reserved_port(port, reserved_socket)
                        port = None
                        reserved_socket = None
                        logger.warning(f"端口 {occupied_port} 被占用，尝试下一个端口...")
                        print(f"[WARN] 端口 {occupied_port} 被占用，尝试下一个端口...")
                        await asyncio.sleep(0.5)
                        continue
                else:
                    # 无法修复的错误
                    self._release_reserved_port(port, reserved_socket)
                    logger.error(f"构建失败（端口 {port}）: {e}")
                    print(f"[ERROR] 构建失败（端口 {port}）: {e}")
                    raise RuntimeError(f"构建失败: {e}") from e

        # 所有重试都失败了
        error_msg = f"无法找到可用端口（尝试了 {max_retries} 次），最后错误: {last_error}"
        logger.error(error_msg)
        print(f"[ERROR] {error_msg}")
        self._release_reserved_port(port, reserved_socket)
        raise RuntimeError(error_msg)

    async def _build_and_run_node(
        self,
        safe_name: str,
        container_name: str,
        project_path: str,
        container_port: int,
        port: int,
        reserved_socket=None,
        app_kind: Optional[str] = None,
        env_vars: Optional[Dict[str, str]] = None
    ) -> ContainerInfo:
        """实际构建和运行 Node.js 容器"""
        logger.info(f"构建 Node.js 项目 -> 镜像: {safe_name}, 端口: {port}")
        print(f"[INFO] 构建镜像: {safe_name}:latest")

        self._sanitize_dockerignore(project_path)

        image, build_logs = self.client.images.build(
            path=project_path,
            tag=f"{safe_name}:latest",
            rm=True
        )

        # 运行容器
        if reserved_socket:
            try:
                reserved_socket.close()
            except Exception:
                pass
        try:
            container = self.client.containers.run(
                image,
                name=container_name,
                ports={f"{container_port}/tcp": port},
                environment=env_vars or None,
                detach=True,
                auto_remove=False
            )
        except docker.errors.APIError as e:
            error_str = str(e)
            if e.status_code == 409 and "already in use" in error_str:
                logger.warning(f"容器名冲突，尝试清理后重试: {container_name}")
                print(f"[WARN] 容器名冲突，尝试清理后重试: {container_name}")
                await self._cleanup_existing_container(container_name)
                container = self.client.containers.run(
                    image,
                    name=container_name,
                    ports={f"{container_port}/tcp": port},
                    environment=env_vars or None,
                    detach=True,
                    auto_remove=False
                )
            else:
                raise

        info = ContainerInfo(
            container_id=container.id,
            project_name=safe_name,
            status=ContainerStatus.RUNNING,
            port=port,
            url=f"http://localhost:{port}",
            app_kind=app_kind
        )

        self.containers[safe_name] = info
        logger.info(f"容器启动成功: {container_name} 端口: {port}")
        return info

    async def _cleanup_existing_container(self, container_name: str):
        """清理可能存在的同名容器，并释放其端口"""
        try:
            existing = self.client.containers.get(container_name)
            if existing:
                logger.info(f"发现已存在的容器: {container_name}，正在删除...")
                # 获取容器使用的端口
                ports = existing.attrs.get('NetworkSettings', {}).get('Ports', {})
                for port_bindings in ports.values():
                    for binding in port_bindings:
                        host_port = binding.get('HostPort')
                        if host_port:
                            # 确保转换为整数
                            port_int = int(host_port)
                            logger.info(f"释放端口: {port_int}")
                            self._release_port(port_int)

                existing.remove(force=True)
                # 等待 Docker 完全释放端口
                import asyncio
                await asyncio.sleep(1)
                logger.info(f"已删除旧容器: {container_name}")
                print(f"[INFO] 已删除旧容器: {container_name}")
        except Exception as e:
            # 容器不存在或其他错误，忽略
            logger.debug(f"清理容器时出错（可忽略）: {e}")

    async def _analyze_and_fix_error(self, error: Exception, project_path: str, project_type: str, attempt: int) -> str:
        """
        分析错误并尝试自动修复

        Returns:
            "retry" - 修复成功，应该重试
            "skip_port_error" - 跳过端口错误
            "give_up" - 无法修复，应该放弃
        """
        error_str = str(error)
        error_type = self._classify_error(error_str)

        logger.info(f"分析错误类型: {error_type}")
        print(f"[DEBUG] 错误类型: {error_type}")

        # 如果是端口相关错误，跳过端口检查
        if "port is already allocated" in error_str or "already allocated" in error_str:
            return "skip_port_error"

        # Docker 构建错误
        if "BuildError" in type(error).__name__ or "build" in error_str.lower():
            return await self._fix_build_error(error_str, project_path, project_type, attempt)

        # 项目类型不匹配错误
        if "pip install" in error_str and project_type == "node":
            return await self._fix_project_type_mismatch(project_path, "node", "python")

        if "npm install" in error_str and project_type == "python":
            return await self._fix_project_type_mismatch(project_path, "python", "node")

        # 依赖安装错误
        if "pip install" in error_str or "npm install" in error_str:
            return await self._fix_dependency_error(error_str, project_path, project_type, attempt)

        # 其他错误，尝试次数过多则放弃
        if attempt >= 5:
            logger.warning(f"已尝试 {attempt} 次，请求人工介入")
            print(f"[WARN] 已尝试 {attempt} 次修复，请求人工介入")
            return "give_up"

        return "give_up"

    def _classify_error(self, error_str: str) -> str:
        """分类错误类型"""
        if "port" in error_str.lower():
            return "port_error"
        elif "pip install" in error_str or "npm install" in error_str:
            return "dependency_error"
        elif "BuildError" in error_str or "build" in error_str.lower():
            return "build_error"
        elif "command not found" in error_str:
            return "command_error"
        elif "file not found" in error_str:
            return "file_error"
        else:
            return "unknown_error"

    async def _fix_build_error(self, error_str: str, project_path: str, project_type: str, attempt: int) -> str:
        """修复 Docker 构建错误"""
        logger.info(f"尝试修复 Docker 构建错误: {error_str[:100]}")

        # 检查是否是项目类型不匹配
        if "pip install" in error_str and project_type == "node":
            logger.warning("检测到项目类型不匹配：Node.js 项目中执行 pip install")
            return await self._fix_project_type_mismatch(project_path, "node", "python")

        if "npm install" in error_str and project_type == "python":
            logger.warning("检测到项目类型不匹配：Python 项目中执行 npm install")
            return await self._fix_project_type_mismatch(project_path, "python", "node")

        # 尝试重新生成 Dockerfile
        try:
            if project_type == "node":
                self._create_node_dockerfile(project_path)
            else:
                self._create_python_dockerfile(project_path)
            logger.info("已重新生成 Dockerfile")
            return "retry"
        except Exception as e:
            logger.error(f"重新生成 Dockerfile 失败: {e}")
            return "give_up"

    async def _fix_project_type_mismatch(self, project_path: str, detected_type: str, actual_type: str) -> str:
        """修复项目类型不匹配"""
        logger.warning(f"项目类型不匹配：检测为 {detected_type}，实际应该是 {actual_type}")

        # 重新检测项目类型
        correct_type = self._detect_project_type(project_path)
        logger.info(f"重新检测项目类型: {correct_type}")

        if correct_type == actual_type:
            # 类型检测正确，直接用正确的类型构建
            logger.info(f"使用正确的项目类型 {actual_type} 重新构建")
            return "retry"
        else:
            logger.error(f"无法确定正确的项目类型")
            return "give_up"

    async def _fix_dependency_error(self, error_str: str, project_path: str, project_type: str, attempt: int) -> str:
        """修复依赖安装错误"""
        logger.info(f"尝试修复依赖安装错误")

        # 检查是否缺少依赖文件
        if project_type == "python":
            req_file = os.path.join(project_path, "requirements.txt")
            if not os.path.exists(req_file):
                logger.info("创建 requirements.txt")
                with open(req_file, 'w') as f:
                    f.write("fastapi>=0.104.0\nuvicorn[standard]>=0.24.0\n")
                return "retry"

        elif project_type == "node":
            package_file = os.path.join(project_path, "package.json")
            if not os.path.exists(package_file):
                logger.info("创建 package.json")
                import json
                with open(package_file, 'w') as f:
                    json.dump({
                        "name": "app",
                        "version": "1.0.0",
                        "scripts": {"start": "node server.js"},
                        "dependencies": {"express": "^4.18.0"}
                    }, f)
                return "retry"

        # 如果依赖文件存在但安装失败，可能是网络问题或版本冲突
        if attempt >= 3:
            logger.warning("依赖安装多次失败，可能需要人工检查依赖版本")
            print("[WARN] 依赖安装多次失败，建议检查依赖版本兼容性")
            return "give_up"

        return "retry"

    def _is_port_available(self, port: int) -> bool:
        """检查端口是否可用"""
        import socket
        try:
            # 先检查 socket 绑定
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(('0.0.0.0', port))
                s.close()

            # 再检查 Docker 容器是否也在使用这个端口
            try:
                containers = self.client.containers.list(all=True)
                for container in containers:
                    ports = container.attrs.get('NetworkSettings', {}).get('Ports', {})
                    for port_binding in ports.values():
                        for binding in port_binding:
                            host_port = binding.get('HostPort')
                            # 转换为整数比较
                            if host_port and int(host_port) == port:
                                print(f"[DEBUG] 端口 {port} 被 Docker 容器 {container.name} 使用")
                                return False
            except:
                pass

            return True
        except OSError:
            print(f"[DEBUG] 端口 {port} socket 绑定失败")
            return False

    async def _build_python_project(
        self,
        project_name: str,
        project_path: str,
        service_role: Optional[str] = None,
        resource_plan_root: Optional[str] = None
    ) -> ContainerInfo:
        """构建 Python 项目 - 优先使用 .project-info.json 中的配置"""
        # 读取项目元数据（如果存在）
        project_info = self._read_project_info(project_path)
        role = service_role or "backend"
        resource_plan = self._resolve_resource_plan(resource_plan_root or project_path, role)
        resource_env = resource_plan.get("env", {})

        if project_info:
            project_info = dict(project_info)
            if resource_plan.get("container_port"):
                project_info["port"] = resource_plan["container_port"]
            logger.info(f"使用 .project-info.json 配置: {project_info}")
            print(f"[INFO] 使用项目元数据配置: project_type={project_info.get('project_type')}, port={project_info.get('port')}")
        else:
            logger.info("未找到 .project-info.json，使用默认配置")
            print("[INFO] 未找到项目元数据文件，使用默认配置")
        container_port = self._coerce_port(
            project_info.get("port") if project_info else None,
            DEFAULT_PYTHON_PORT
        )

        # 验证：确保这真的是一个 Python 项目
        validation_error = self._validate_python_project(project_path)
        if validation_error:
            logger.error(f"Python 项目验证失败: {validation_error}")
            raise RuntimeError(f"这不是一个有效的 Python 项目: {validation_error}")

        # 清理项目名称
        import re
        safe_name = re.sub(r'[^a-zA-Z0-9._-]', '-', project_name).lower()
        safe_name = re.sub(r'-+', '-', safe_name).strip('-')
        if not safe_name:
            safe_name = "app"

        container_name = f"app-{safe_name}"

        # 清理可能存在的同名容器
        await self._cleanup_existing_container(container_name)

        # 根据 .project-info.json 配置 Dockerfile（回退到自动检测）
        if project_info:
            self._configure_python_project_from_info(project_path, project_info)
        else:
            # 创建 Dockerfile（回退方案）
            dockerfile_path = os.path.join(project_path, "Dockerfile")
            if not os.path.exists(dockerfile_path):
                self._create_python_dockerfile(project_path)

        # 获取可用端口（带重试机制）
        max_retries = 10
        port = None
        last_error = None
        attempted_ports = set()
        reserved_socket = None
        preferred_host_port = resource_plan.get("port")
        for attempt in range(max_retries):
            selected_new_port = False
            if port is None:
                preferred = preferred_host_port if preferred_host_port and preferred_host_port not in attempted_ports else None
                port, reserved_socket = self._reserve_port(exclude_ports=attempted_ports, preferred_port=preferred)
                attempted_ports.add(port)
                selected_new_port = True

            if selected_new_port:
                print(f"[DEBUG] 尝试使用端口: {port} (第 {attempt + 1}/{max_retries} 次)")
                logger.info(f"尝试使用端口: {port} (第 {attempt + 1}/{max_retries} 次)")

            try:
                # 尝试构建和运行
                return await self._build_and_run_python(
                    safe_name,
                    container_name,
                    project_path,
                    container_port,
                    port,
                    reserved_socket,
                    env_vars=resource_env
                )
            except Exception as e:
                last_error = e
                error_str = str(e)

                # 分析错误类型并尝试自动修复
                fix_result = await self._analyze_and_fix_error(e, project_path, "python", attempt + 1)

                if fix_result == "retry":
                    # 修复成功，重试
                    logger.info(f"错误已修复，重新尝试构建...")
                    print(f"[INFO] 错误已修复，重新尝试构建...")
                    continue
                elif fix_result == "skip_port_error":
                    # 端口错误，尝试下一个端口
                    if "port is already allocated" in error_str or "already allocated" in error_str:
                        occupied_port = port
                        self._release_reserved_port(port, reserved_socket)
                        port = None
                        reserved_socket = None
                        logger.warning(f"端口 {occupied_port} 被占用，尝试下一个端口...")
                        print(f"[WARN] 端口 {occupied_port} 被占用，尝试下一个端口...")
                        await asyncio.sleep(0.5)
                        continue
                else:
                    # 无法修复的错误
                    self._release_reserved_port(port, reserved_socket)
                    logger.error(f"构建失败（端口 {port}）: {e}")
                    print(f"[ERROR] 构建失败（端口 {port}）: {e}")
                    raise RuntimeError(f"构建失败: {e}") from e

        # 所有重试都失败了
        error_msg = f"无法找到可用端口（尝试了 {max_retries} 次），最后错误: {last_error}"
        logger.error(error_msg)
        print(f"[ERROR] {error_msg}")
        self._release_reserved_port(port, reserved_socket)
        raise RuntimeError(error_msg)

    async def _build_and_run_python(
        self,
        safe_name: str,
        container_name: str,
        project_path: str,
        container_port: int,
        port: int,
        reserved_socket=None,
        env_vars: Optional[Dict[str, str]] = None
    ) -> ContainerInfo:
        """实际构建和运行 Python 容器"""
        logger.info(f"构建 Python 项目 -> 镜像: {safe_name}, 端口: {port}")
        print(f"[INFO] 构建镜像: {safe_name}:latest")

        self._sanitize_dockerignore(project_path)

        image, build_logs = self.client.images.build(
            path=project_path,
            tag=f"{safe_name}:latest",
            rm=True
        )

        # 运行容器
        if reserved_socket:
            try:
                reserved_socket.close()
            except Exception:
                pass
        try:
            container = self.client.containers.run(
                image,
                name=container_name,
                ports={f"{container_port}/tcp": port},
                environment=env_vars or None,
                detach=True,
                auto_remove=False
            )
        except docker.errors.APIError as e:
            error_str = str(e)
            if e.status_code == 409 and "already in use" in error_str:
                logger.warning(f"容器名冲突，尝试清理后重试: {container_name}")
                print(f"[WARN] 容器名冲突，尝试清理后重试: {container_name}")
                await self._cleanup_existing_container(container_name)
                container = self.client.containers.run(
                    image,
                    name=container_name,
                    ports={f"{container_port}/tcp": port},
                    environment=env_vars or None,
                    detach=True,
                    auto_remove=False
                )
            else:
                raise

        info = ContainerInfo(
            container_id=container.id,
            project_name=safe_name,
            status=ContainerStatus.RUNNING,
            port=port,
            url=f"http://localhost:{port}",
            app_kind="backend"
        )

        self.containers[safe_name] = info
        logger.info(f"容器启动成功: {container_name} 端口: {port}")
        return info

    def _ensure_node_start_script(self, project_path: str):
        """确保 Node.js 项目有 start 脚本，并明确指定端口 12000"""
        package_json_path = os.path.join(project_path, "package.json")
        if not os.path.exists(package_json_path):
            logger.warning(f"package.json 不存在: {package_json_path}")
            return False

        try:
            with open(package_json_path, 'r', encoding='utf-8') as f:
                package = json.load(f)

            # 检查是否有 start 脚本
            scripts = package.get("scripts", {})
            if "start" not in scripts:
                logger.info(f"package.json 缺少 start 脚本，尝试自动添加...")

                # 尝试推断启动命令（明确指定端口 12000）
                start_command = None
                main_file = package.get("main")

                if main_file and os.path.exists(os.path.join(project_path, main_file)):
                    # Express 或其他 Node.js 应用，确保监听 12000 端口
                    start_command = f"node {main_file}"
                elif os.path.exists(os.path.join(project_path, "server.js")):
                    start_command = "node server.js"
                elif os.path.exists(os.path.join(project_path, "index.js")):
                    start_command = "node index.js"
                elif os.path.exists(os.path.join(project_path, "app.js")):
                    start_command = "node app.js"
                elif "dev" in scripts:
                    # 如果有 dev 脚本，尝试推断 start
                    dev_cmd = scripts["dev"]
                    if "vite" in dev_cmd:
                        # Vite preview 必须明确指定端口 12000
                        start_command = "vite preview --host 0.0.0.0 --port 12000"
                    elif "next" in dev_cmd:
                        start_command = "next start -p 12000"
                    elif "nuxt" in dev_cmd:
                        start_command = "nuxt start --port 12000"
                        # webpack dev server 模式
                        start_command = dev_cmd.replace("dev", "start")
                else:
                    # 默认使用 node index.js 或 node server.js
                    if os.path.exists(os.path.join(project_path, "index.js")):
                        start_command = "node index.js"
                    elif os.path.exists(os.path.join(project_path, "server.js")):
                        start_command = "node server.js"
                    else:
                        start_command = "node index.js"

                if start_command:
                    if "scripts" not in package:
                        package["scripts"] = {}
                    package["scripts"]["start"] = start_command

                    # 写回文件
                    with open(package_json_path, 'w', encoding='utf-8') as f:
                        json.dump(package, f, indent=2, ensure_ascii=False)

                    logger.info(f"已添加 start 脚本: {start_command}")
                    print(f"[INFO] 已添加 start 脚本到 package.json: {start_command}")
                    return True
                else:
                    logger.warning(f"无法推断 start 命令")
                    return False
            else:
                logger.info(f"package.json 已包含 start 脚本: {scripts['start']}")
                return True

        except Exception as e:
            logger.error(f"处理 package.json 失败: {e}")
            return False

    def _configure_node_project_from_info(self, project_path: str, project_info: Dict):
        """根据 .project-info.json 配置 Node.js 项目

        这是更可靠的方式，因为配置来自代码生成时的明确意图。
        """
        entry_point = project_info.get("entry_point", "server.js")
        port = self._coerce_port(project_info.get("port"), DEFAULT_NODE_PORT)
        start_command = project_info.get("start_command", "node server.js")
        build_command = project_info.get("build_command")
        runtime = project_info.get("runtime", "node:18-alpine")

        logger.info(f"配置 Node.js 项目: entry={entry_point}, port={port}, start={start_command}, build={build_command}")

        # 1. 更新 package.json 的 start 脚本
        package_json_path = os.path.join(project_path, "package.json")
        if os.path.exists(package_json_path):
            try:
                with open(package_json_path, 'r', encoding='utf-8') as f:
                    package = json.load(f)

                # 确保 scripts.start 存在且使用正确的命令
                if "scripts" not in package:
                    package["scripts"] = {}

                # 优先使用 .project-info.json 中的 start_command
                # 但对于 npm start，我们需要提取实际命令
                if start_command.startswith("node "):
                    package["scripts"]["start"] = start_command
                elif "vite preview" in start_command:
                    package["scripts"]["start"] = start_command
                elif "next start" in start_command:
                    package["scripts"]["start"] = start_command
                elif "nuxt start" in start_command:
                    package["scripts"]["start"] = start_command
                else:
                    package["scripts"]["start"] = start_command

                # 写回文件
                with open(package_json_path, 'w', encoding='utf-8') as f:
                    json.dump(package, f, indent=2, ensure_ascii=False)

                logger.info(f"已更新 package.json start 脚本: {start_command}")
                print(f"[INFO] 已更新 package.json start 脚本: {start_command}")
            except Exception as e:
                logger.error(f"更新 package.json 失败: {e}")

        # 2. 生成/更新 Dockerfile（基于项目元数据）
        dockerfile_path = os.path.join(project_path, "Dockerfile")
        if build_command:
            # 需要构建的项目（如 React + Vite）
            dockerfile = f"""FROM {runtime}

WORKDIR /app

# 先复制 package 文件以利用 Docker 缓存
COPY package*.json ./
RUN npm install

# 复制源代码
COPY . .

# 构建项目
RUN {build_command}

# 设置环境变量，防止在容器内尝试打开浏览器
ENV BROWSER=none

# 暴露端口 - 来自 .project-info.json
EXPOSE {port}

# 启动应用 - 使用 npm start
CMD ["npm", "start"]
"""
        else:
            # 不需要构建的项目（如纯 Node.js 后端）
            dockerfile = f"""FROM {runtime}

WORKDIR /app

# 复制 package 文件并安装依赖
COPY package*.json ./
RUN npm install

# 复制源代码
COPY . .

# 暴露端口 - 来自 .project-info.json
EXPOSE {port}

# 启动应用
CMD ["npm", "start"]
"""

        with open(dockerfile_path, "w") as f:
            f.write(dockerfile)

        logger.info(f"已根据 .project-info.json 生成 Dockerfile（port={port}）")
        print(f"[INFO] 已根据项目元数据生成 Dockerfile（端口 {port}）")

    def _configure_python_project_from_info(self, project_path: str, project_info: Dict):
        """根据 .project-info.json 配置 Python 项目

        这是更可靠的方式，因为配置来自代码生成时的明确意图。
        """
        entry_point = project_info.get("entry_point", "main.py")
        port = self._coerce_port(project_info.get("port"), DEFAULT_PYTHON_PORT)
        start_command = project_info.get("start_command", "")
        runtime = project_info.get("runtime", "python:3.11-slim")

        logger.info(f"配置 Python 项目: entry={entry_point}, port={port}, start={start_command}")

        # 生成 Dockerfile（基于项目元数据）
        dockerfile = f"""FROM {runtime}

WORKDIR /app

# 复制依赖文件并安装
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 复制源代码
COPY . .

# 暴露端口 - 来自 .project-info.json
EXPOSE {port}

# 启动命令 - 来自 .project-info.json
CMD ["{start_command}"]
"""

        dockerfile_path = os.path.join(project_path, "Dockerfile")
        with open(dockerfile_path, "w") as f:
            f.write(dockerfile)

        logger.info(f"已根据 .project-info.json 生成 Dockerfile（port={port}）")
        print(f"[INFO] 已根据项目元数据生成 Dockerfile（端口 {port}，启动命令: {start_command}）")

    def _create_node_dockerfile(self, project_path: str):
        """创建 Node.js Dockerfile - 智能检测并处理构建"""
        # 先检查 package.json 是否有 build 脚本
        has_build = False
        package_json_path = os.path.join(project_path, "package.json")
        if os.path.exists(package_json_path):
            try:
                with open(package_json_path, 'r', encoding='utf-8') as f:
                    package = json.load(f)
                    scripts = package.get("scripts", {})
                    has_build = "build" in scripts
            except:
                pass

        if has_build:
            # 需要构建的项目（如 React + Vite）
            # 重要：使用 npm start 启动，_ensure_node_start_script 会确保添加正确的 start 脚本
            dockerfile = """FROM node:18-alpine

WORKDIR /app

# 先复制 package 文件以利用 Docker 缓存
COPY package*.json ./
RUN npm install

# 复制源代码
COPY . .

# 构建项目
RUN npm run build

# 设置环境变量，防止在容器内尝试打开浏览器
ENV BROWSER=none

# 暴露端口 - Node.js 项目统一使用 12000
EXPOSE 12000

# 启动应用 - 使用 npm start，_ensure_node_start_script 会确保脚本正确配置端口
CMD ["npm", "start"]
"""
        else:
            # 不需要构建的项目（如纯 Node.js 后端）
            dockerfile = """FROM node:18-alpine

WORKDIR /app

# 复制 package 文件并安装依赖
COPY package*.json ./
RUN npm install

# 复制源代码
COPY . .

# 暴露端口
EXPOSE 12000

# 启动应用
CMD ["npm", "start"]
"""
        with open(os.path.join(project_path, "Dockerfile"), "w") as f:
            f.write(dockerfile)

    def _create_python_dockerfile(self, project_path: str):
        """创建 Python Dockerfile - 智能判断启动方式"""
        # 先检测项目特点
        has_fastapi = False
        has_flask = False
        main_file = None

        # 检查 .py 文件内容来判断框架
        for filename in ['main.py', 'app.py', 'server.py']:
            filepath = os.path.join(project_path, filename)
            if os.path.exists(filepath):
                main_file = filename
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        content = f.read()
                        if 'from fastapi import' in content or 'import fastapi' in content:
                            has_fastapi = True
                        elif 'from flask import' in content or 'import flask' in content:
                            has_flask = True
                        break
                except:
                    pass

        # 生成对应的 CMD
        if has_fastapi:
            # FastAPI 使用 uvicorn
            app_name = main_file.replace('.py', '')
            cmd = f'CMD ["uvicorn", "{app_name}:app", "--host", "0.0.0.0", "--port", "12001"]'
            logger.info(f"检测到 FastAPI 项目，使用 uvicorn 启动: {app_name}")
        elif main_file:
            # 其他 Python 项目直接运行
            cmd = f'CMD ["python", "{main_file}"]'
            logger.info(f"检测到 Python 项目，直接运行: {main_file}")
        else:
            # 默认尝试 main.py
            cmd = 'CMD ["python", "main.py"]'
            logger.info("使用默认启动命令: python main.py")

        dockerfile = f"""FROM python:3.11-slim

WORKDIR /app

# 复制依赖文件并安装
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt || echo "No requirements.txt"

# 复制源代码
COPY . .

# 暴露端口
EXPOSE 12001

{cmd}
"""
        with open(os.path.join(project_path, "Dockerfile"), "w") as f:
            f.write(dockerfile)

    async def stop_container(self, project_name: str) -> bool:
        """停止容器"""
        if project_name not in self.containers:
            return False

        info = self.containers[project_name]

        try:
            container = self.client.containers.get(info.container_id)
            container.stop()
            container.remove()

            self._release_port(info.port)
            del self.containers[project_name]

            logger.info(f"容器已停止: {project_name}")
            return True

        except Exception as e:
            logger.error(f"停止容器失败: {e}")
            return False

    async def get_container_logs(self, project_name: str, tail: int = 100) -> List[str]:
        """获取容器日志"""
        if project_name not in self.containers:
            return []

        info = self.containers[project_name]

        try:
            container = self.client.containers.get(info.container_id)
            logs = container.logs(tail=tail, timestamps=True).decode('utf-8')
            return logs.split('\n')[-tail:]
        except Exception as e:
            logger.error(f"获取日志失败: {e}")
            return []

    async def get_container_status(self, project_name: str) -> Optional[ContainerStatus]:
        """获取容器状态"""
        if project_name not in self.containers:
            return None

        info = self.containers[project_name]

        try:
            container = self.client.containers.get(info.container_id)
            container.reload()

            if container.status == "running":
                return ContainerStatus.RUNNING
            else:
                return ContainerStatus.STOPPED

        except Exception as e:
            logger.error(f"获取状态失败: {e}")
            return ContainerStatus.ERROR

    async def rebuild_project(self, project_name: str, project_path: str) -> ContainerInfo:
        """重新构建项目"""
        # 先停止旧容器
        await self.stop_container(project_name)

        # 重新构建
        return await self.build_and_run(project_name, project_path)

    def cleanup_all(self):
        """清理所有容器"""
        for project_name in list(self.containers.keys()):
            asyncio.create_task(self.stop_container(project_name))


# 全局实例
docker_manager = DockerManager()
