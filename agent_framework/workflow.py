"""
多智能体工作流编排
实现完整的软件开发流程
"""
import os
import json
from typing import Dict, List, Optional
from datetime import datetime

from .core.llm_client import BaseLLMClient, MockLLMClient
from .core.tools import ToolRegistry, FileTool, CommandTool, CodeCheckerTool
from .core.task_manager import TaskManager, Task, TaskStatus, BugTracker, BugStatus
from .core.agent import BaseAgent
from .core.project_lead import ProjectLead
from .core.audit_governor import AuditGovernor
from .core.expert_registry import ExpertRegistry
from .core.catalog_loader import CatalogLoader
from .core.llm_profile_resolver import apply_profile_to_agent, resolve_expert_profile
from .agents.planner import PlannerAgent
from .agents.developer import DeveloperAgent
from .agents.judge import JudgeAgent


class MultiAgentWorkflow:
    """
    多智能体软件开发工作流

    流程:
    1. Planner 分析需求 → 生成任务树
    2. Developer Agents 并行执行任务
    3. Judge 评估产出 → 决定继续/修改
    4. 迭代直到完成或达到最大迭代次数
    """

    def __init__(
        self,
        project_name: str,
        llm_client: Optional[BaseLLMClient] = None,
        output_dir: str = "./output",
        max_iterations: int = 3,
        expert_selection: Optional[Dict] = None,
        catalog: Optional[Dict] = None,
        project_catalog_path: Optional[str] = None,
        budget_policy: Optional[Dict] = None,
        enable_testing: bool = True,
        enable_bug_fix: bool = True,
        enable_evaluation: bool = True,
        generate_readme: bool = True,
        generate_design_doc: bool = True
    ):
        self.project_name = project_name
        self.output_dir = os.path.abspath(output_dir)
        self.max_iterations = max_iterations

        # 流程控制开关
        self.enable_testing = enable_testing
        self.enable_bug_fix = enable_bug_fix
        self.enable_evaluation = enable_evaluation
        self.generate_readme = generate_readme
        self.generate_design_doc = generate_design_doc

        # LLM 客户端
        self.llm = llm_client or MockLLMClient()

        # 工具注册表
        self.tools = ToolRegistry()
        self._setup_tools()

        # 任务管理器
        self.task_manager = TaskManager()

        # Agents
        self.agents: Dict[str, BaseAgent] = {}
        self._setup_agents()

        # Bug 追踪器
        self.bug_tracker = BugTracker(self.task_manager)
        self.project_lead = ProjectLead()
        self.audit_governor = AuditGovernor(policy=budget_policy or {})
        self.catalog_loader = CatalogLoader()
        self.project_catalog_path = project_catalog_path or str(
            CatalogLoader.resolve_project_catalog_path(self.output_dir)
        )
        self.expert_registry = ExpertRegistry(
            project_catalog_path=self.project_catalog_path,
            effective_catalog=catalog,
            loader=self.catalog_loader,
        )
        self.effective_catalog = self.expert_registry.get_effective_catalog()

        # 执行状态
        self.current_iteration = 0
        default_route = self._build_expert_route()
        self.context = {
            "project_name": project_name,
            "output_dir": self.output_dir,  # Add output_dir to context
            "task_results": {},
            "revision_count": {},
            "bugs_discovered": [],
            "project_lead": {
                "expert_route": default_route,
                "failed_agents": [],
                "active_expert_by_task": {},
            },
            "audit_governor": {
                "last_action": "allow",
                "latest_task_cost_usd": 0.0
            },
            "effective_catalog": self.effective_catalog,
        }

        # 监控指标
        self.metrics = {
            "start_time": None,
            "end_time": None,
            "phases": {},
            "tasks": {},
            "tokens": {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0
            },
            "audit": {
                "last_action": "allow",
                "latest_task_cost_usd": 0.0,
                "total_estimated_cost_usd": 0.0
            },
            "current_phase": None,
            "progress": {
                "total_tasks": 0,
                "completed_tasks": 0,
                "failed_tasks": 0,
                "percentage": 0
            }
        }

        # 回调函数（用于 Web UI 实时更新）
        self.on_progress: Optional[callable] = None
        self.on_task_start: Optional[callable] = None
        self.on_task_complete: Optional[callable] = None
        self.on_token_usage: Optional[callable] = None

        # 确保输出目录存在
        os.makedirs(self.output_dir, exist_ok=True)

    def _collect_project_context(self) -> Dict:
        """收集现有项目上下文，避免规划阶段重复提问技术栈"""
        context: Dict = {
            "output_dir": self.output_dir,
            "exists": os.path.exists(self.output_dir)
        }
        if not os.path.exists(self.output_dir):
            return context

        # 读取 .project-info.json
        project_info_path = os.path.join(self.output_dir, ".project-info.json")
        if os.path.exists(project_info_path):
            try:
                with open(project_info_path, "r", encoding="utf-8") as f:
                    project_info = json.load(f)
                context["project_info"] = {
                    "project_type": project_info.get("project_type"),
                    "frontend_framework": project_info.get("frontend_framework"),
                    "backend_framework": project_info.get("backend_framework"),
                    "entry_point": project_info.get("entry_point"),
                    "start_command": project_info.get("start_command"),
                    "build_command": project_info.get("build_command"),
                    "port": project_info.get("port")
                }
            except Exception:
                pass

        # 读取 package.json
        package_json_path = os.path.join(self.output_dir, "package.json")
        frontend_markers = ["react", "vue", "angular", "next", "nuxt", "vite", "svelte", "preact", "solid", "astro"]
        backend_markers = ["express", "koa", "nest", "fastify", "hapi"]
        if os.path.exists(package_json_path):
            try:
                with open(package_json_path, "r", encoding="utf-8") as f:
                    package = json.load(f)
                dependencies = package.get("dependencies", {}) or {}
                dev_dependencies = package.get("devDependencies", {}) or {}
                all_deps = {**dependencies, **dev_dependencies}
                scripts = package.get("scripts", {}) or {}
                script_text = " ".join([str(v) for v in scripts.values()]).lower()

                frontend_frameworks = [dep for dep in frontend_markers if dep in all_deps]
                backend_frameworks = [dep for dep in backend_markers if dep in all_deps]
                if any(marker in script_text for marker in ["vite", "next", "nuxt", "react-scripts", "astro", "svelte-kit"]):
                    if "vite" not in frontend_frameworks and "vite" in script_text:
                        frontend_frameworks.append("vite")

                context["package_json"] = {
                    "name": package.get("name"),
                    "has_scripts": bool(scripts),
                    "frontend_frameworks": frontend_frameworks,
                    "backend_frameworks": backend_frameworks
                }
            except Exception:
                pass

        # 读取 requirements.txt
        requirements_path = os.path.join(self.output_dir, "requirements.txt")
        if os.path.exists(requirements_path):
            try:
                with open(requirements_path, "r", encoding="utf-8") as f:
                    content = f.read().lower()
                python_framework = None
                if "fastapi" in content:
                    python_framework = "fastapi"
                elif "flask" in content:
                    python_framework = "flask"
                elif "django" in content:
                    python_framework = "django"
                context["requirements"] = {
                    "python_framework": python_framework
                }
            except Exception:
                pass

        # 简单前后端判定
        has_frontend = False
        has_backend = False
        pkg = context.get("package_json", {})
        if pkg.get("frontend_frameworks"):
            has_frontend = True
        if os.path.exists(os.path.join(self.output_dir, "index.html")) and os.path.exists(os.path.join(self.output_dir, "src")):
            has_frontend = True
        if pkg.get("backend_frameworks"):
            has_backend = True
        if context.get("requirements", {}).get("python_framework"):
            has_backend = True
        for entry in ["server.js", "app.js", "index.js", "main.js", "main.py", "app.py"]:
            if os.path.exists(os.path.join(self.output_dir, entry)):
                has_backend = True

        if has_frontend and has_backend:
            context["project_kind"] = "fullstack"
        elif has_frontend:
            context["project_kind"] = "frontend"
        elif has_backend:
            context["project_kind"] = "backend"

        return context

    def _start_phase(self, phase_name: str):
        """开始记录阶段时间"""
        self.metrics["current_phase"] = phase_name
        self.metrics["phases"][phase_name] = {
            "start_time": datetime.now(),
            "end_time": None,
            "duration_seconds": 0
        }
        self._notify_progress("phase_start", {"phase": phase_name})

    def _end_phase(self, phase_name: str):
        """结束记录阶段时间"""
        if phase_name in self.metrics["phases"]:
            phase = self.metrics["phases"][phase_name]
            phase["end_time"] = datetime.now()
            phase["duration_seconds"] = (phase["end_time"] - phase["start_time"]).total_seconds()
            # 发送阶段结束事件，包含耗时信息
            self._notify_progress("phase_end", {
                "phase": phase_name,
                "duration_seconds": phase["duration_seconds"]
            })
        else:
            self._notify_progress("phase_end", {"phase": phase_name})

    def _start_task(self, task_id: str, task_type: str):
        """开始记录任务时间"""
        self.metrics["tasks"][task_id] = {
            "start_time": datetime.now(),
            "end_time": None,
            "duration_seconds": 0,
            "type": task_type,
            "status": "in_progress"
        }
        if self.on_task_start:
            self.on_task_start(task_id, task_type)
        self._notify_progress("task_start", {"task_id": task_id, "task_type": task_type})

    def _end_task(self, task_id: str, status: str = "completed"):
        """结束记录任务时间"""
        if task_id in self.metrics["tasks"]:
            task = self.metrics["tasks"][task_id]
            task["end_time"] = datetime.now()
            task["duration_seconds"] = (task["end_time"] - task["start_time"]).total_seconds()
            task["status"] = status

        # 更新进度
        if status == "completed":
            self.metrics["progress"]["completed_tasks"] += 1
        elif status == "failed":
            self.metrics["progress"]["failed_tasks"] += 1

        # 计算百分比
        total = self.metrics["progress"]["total_tasks"]
        if total > 0:
            self.metrics["progress"]["percentage"] = int(
                (self.metrics["progress"]["completed_tasks"] / total) * 100
            )

        if self.on_task_complete:
            self.on_task_complete(task_id, status, self.metrics["tasks"][task_id])
        self._notify_progress("task_complete", {
            "task_id": task_id,
            "status": status,
            "progress": self.metrics["progress"]
        })

    def add_token_usage(self, prompt_tokens: int, completion_tokens: int):
        """添加 Token 使用统计"""
        new_tokens = prompt_tokens + completion_tokens
        self.metrics["tokens"]["prompt_tokens"] += prompt_tokens
        self.metrics["tokens"]["completion_tokens"] += completion_tokens
        self.metrics["tokens"]["total_tokens"] += new_tokens

        task_cost_usd = self._estimate_token_cost(new_tokens)
        action = self.audit_governor.evaluate_after_usage(task_cost_usd=task_cost_usd)
        self.metrics["audit"]["latest_task_cost_usd"] = round(task_cost_usd, 6)
        self.metrics["audit"]["last_action"] = action
        self.metrics["audit"]["total_estimated_cost_usd"] = round(
            self.metrics["audit"]["total_estimated_cost_usd"] + task_cost_usd,
            6
        )
        self.context["audit_governor"]["last_action"] = action
        self.context["audit_governor"]["latest_task_cost_usd"] = round(task_cost_usd, 6)

        if self.on_token_usage:
            self.on_token_usage(self.metrics["tokens"])
        self._notify_progress("token_update", {"tokens": self.metrics["tokens"]})

    def _estimate_token_cost(self, tokens: int) -> float:
        """按策略估算 token 成本，默认每 1K token 0.002 USD。"""
        policy = self.audit_governor.policy or {}
        per_1k = float(policy.get("usd_per_1k_tokens", 0.002) or 0.002)
        return (max(tokens, 0) / 1000.0) * per_1k

    def _notify_progress(self, event_type: str, data: dict):
        """通知进度更新"""
        if self.on_progress:
            self.on_progress(event_type, data)

    def get_metrics(self) -> dict:
        """获取监控指标"""
        metrics = self.metrics.copy()
        # 计算总耗时
        if metrics["start_time"]:
            if metrics["end_time"]:
                metrics["total_duration"] = (metrics["end_time"] - metrics["start_time"]).total_seconds()
            else:
                metrics["total_duration"] = (datetime.now() - metrics["start_time"]).total_seconds()
        return metrics

    def _setup_tools(self):
        """设置工具"""
        # 文件工具
        file_tool = FileTool(base_path=self.output_dir)
        self.tools.register(file_tool)

        # 命令工具
        cmd_tool = CommandTool(working_dir=self.output_dir)
        self.tools.register(cmd_tool)

        # 代码检查工具
        checker_tool = CodeCheckerTool(file_tool)
        self.tools.register(checker_tool)

    def _setup_agents(self):
        """初始化 Agents"""
        # 创建 Token 上报回调
        def report_token_usage(prompt_tokens: int, completion_tokens: int):
            self.add_token_usage(prompt_tokens, completion_tokens)

        # Planner
        self.agents["planner"] = PlannerAgent(
            "planner-01",
            self.llm,
            self.tools
        )
        self.agents["planner"].on_token_usage = report_token_usage

        # Judge
        self.agents["judge"] = JudgeAgent(
            "judge-01",
            self.llm,
            self.tools
        )
        self.agents["judge"].on_token_usage = report_token_usage

        # Developers (可以并行多个)
        self.agents["backend-01"] = DeveloperAgent(
            "backend-01", "backend", self.llm, self.tools
        )
        self.agents["backend-01"].on_token_usage = report_token_usage

        self.agents["backend-02"] = DeveloperAgent(
            "backend-02", "backend", self.llm, self.tools
        )
        self.agents["backend-02"].on_token_usage = report_token_usage

        self.agents["frontend-01"] = DeveloperAgent(
            "frontend-01", "frontend", self.llm, self.tools
        )
        self.agents["frontend-01"].on_token_usage = report_token_usage

        self.agents["frontend-02"] = DeveloperAgent(
            "frontend-02", "frontend", self.llm, self.tools
        )
        self.agents["frontend-02"].on_token_usage = report_token_usage

        self.agents["tester-01"] = DeveloperAgent(
            "tester-01", "tester", self.llm, self.tools
        )
        self.agents["tester-01"].on_token_usage = report_token_usage

        self.agents["devops-01"] = DeveloperAgent(
            "devops-01", "devops", self.llm, self.tools
        )
        self.agents["devops-01"].on_token_usage = report_token_usage

    def _build_default_expert_route(self) -> Dict[str, Dict[str, Optional[str]]]:
        """基于内置 Agent 构建默认 primary/backup 路由。"""
        return {
            "backend": {
                "primary": "backend-01" if "backend-01" in self.agents else None,
                "backup": "backend-02" if "backend-02" in self.agents else None,
            },
            "frontend": {
                "primary": "frontend-01" if "frontend-01" in self.agents else None,
                "backup": "frontend-02" if "frontend-02" in self.agents else None,
            },
            "test": {
                "primary": "tester-01" if "tester-01" in self.agents else None,
                "backup": None,
            },
            "devops": {
                "primary": "devops-01" if "devops-01" in self.agents else None,
                "backup": None,
            },
        }

    def _build_expert_route(self, expert_selection: Optional[Dict] = None) -> Dict[str, Dict[str, Optional[str]]]:
        """构建项目级专家路由（hard switch: 仅从 catalog 读取）。"""
        _ = expert_selection  # legacy input ignored by design
        project_config = {}
        catalog_roles = list((self.effective_catalog.get("routes") or {}).keys())
        roles = catalog_roles or ["backend", "frontend", "test", "devops"]
        route: Dict[str, Dict[str, Optional[str]]] = {}

        for role in roles:
            resolved = self.expert_registry.resolve_role(role, project_config)
            primary = (resolved.get("primary") or {}).get("id")
            backup = (resolved.get("backup") or {}).get("id")
            route[role] = {"primary": primary, "backup": backup}

        return route

    def run(self, requirement: str, plan_only: bool = False, plan_override: Optional[Dict] = None) -> Dict:
        """
        运行完整开发流程

        Args:
            requirement: 用户需求描述
            plan_only: 仅生成计划，不执行开发
            plan_override: 使用外部传入的计划，跳过规划

        Returns:
            执行结果报告
        """
        self.metrics["start_time"] = datetime.now()
        self.context["requirement"] = requirement
        self.context["project_context"] = self._collect_project_context()

        print(f"\n{'='*60}")
        print(f"[START] 启动多智能体开发: {self.project_name}")
        print(f"{'='*60}\n")

        # Phase 1: 规划
        print("[Phase 1] 需求分析与规划")
        self._start_phase("planning")
        if plan_override:
            plan = plan_override
            self._apply_plan(plan)
        else:
            plan = self._planning_phase(requirement)
        self._end_phase("planning")

        # 如果需要澄清或只生成计划，则提前结束
        if plan_only or (plan and plan.get("needs_clarification")):
            self.metrics["end_time"] = datetime.now()
            return {
                "status": "plan_ready" if not plan.get("needs_clarification") else "needs_clarification",
                "plan": plan,
                "metrics": self.get_metrics()
            }

        # 更新总任务数
        self.metrics["progress"]["total_tasks"] = len([
            t for t in self.task_manager.tasks.values()
            if t.task_type != "design"
        ])
        self._notify_progress("total_tasks", {"total": self.metrics["progress"]["total_tasks"]})

        # Phase 2-4: 开发-评估循环
        self._start_phase("development")
        while self.current_iteration < self.max_iterations:
            self.current_iteration += 1
            print(f"\n{'='*60}")
            print(f"[Iteration {self.current_iteration}/{self.max_iterations}]")
            print(f"{'='*60}\n")

            # Phase 2: 开发
            print("[Phase 2] 并行开发")
            self._development_phase()

            # Phase 2.5: Bug 修复（可选）
            if self.enable_bug_fix:
                has_bugs = self._bug_fix_phase()
                if has_bugs:
                    print("  [BUG-FIX] 修复了开发阶段发现的 Bug")

            # Phase 3: 评估（可选）
            if self.enable_evaluation:
                print("\n[Phase 3]: 质量评估")
                should_continue = self._evaluation_phase()

                # Phase 3.5: Bug 修复（评估发现的问题）
                if self.enable_bug_fix:
                    has_bugs = self._bug_fix_phase()
                    if has_bugs:
                        print("  [BUG-FIX] 修复了评估阶段发现的 Bug")
            else:
                should_continue = False
                print("  [SKIP] 跳过质量评估")

            # 如果没有需要继续的，也没有待修复的 bug，则完成
            if not should_continue and not self._has_active_bugs():
                print(f"\n[OK] 项目完成!")
                break
        self._end_phase("development")

        # 自动生成 docker-compose.yml（全栈项目且不存在时）
        self._maybe_generate_docker_compose()

        # Phase 4: 生成项目文档
        self._start_phase("documentation")
        if self.generate_design_doc:
            print("\n[Phase 4] 生成设计文档")
            self._generate_design_document()

        if self.generate_readme:
            print("\n[Phase 5] 生成项目 README")
            self._generate_readme()
        self._end_phase("documentation")

        # 记录结束时间
        self.metrics["end_time"] = datetime.now()
        total_duration = (self.metrics["end_time"] - self.metrics["start_time"]).total_seconds()
        print(f"\n{'='*60}")
        print(f"[COMPLETE] 项目完成!")
        print(f"           总耗时: {total_duration:.2f} 秒")
        print(f"           Token 消耗: {self.metrics['tokens']['total_tokens']}")
        print(f"{'='*60}\n")

        # 生成报告
        return self._generate_report()

    def _planning_phase(self, requirement: str) -> Dict:
        """规划阶段"""
        # 创建根任务
        root_task = Task(
            id="ROOT",
            title="项目规划",
            description=requirement,
            task_type="design"
        )
        self.task_manager.add_task(root_task)

        # Planner 执行规划
        planner = self.agents["planner"]
        result = planner.execute(root_task, self.context)

        if result["status"] != "success":
            raise RuntimeError("Planning failed")

        plan = result["plan"]

        self._apply_plan(plan)

        # 打印详细任务列表
        print(f"\n规划完成:")
        print(f"  - 任务数: {len(self.task_manager.tasks)}")
        print(f"  - 后端任务: {len(self.task_manager.get_tasks_by_type('backend'))}")
        print(f"  - 前端任务: {len(self.task_manager.get_tasks_by_type('frontend'))}")
        print(f"  - 测试任务: {len(self.task_manager.get_tasks_by_type('test'))}")

        # 打印执行计划
        execution_plan = self.task_manager.calculate_execution_plan()
        print(f"\n  执行计划 (拓扑排序):")
        for layer_idx, layer_tasks in enumerate(execution_plan, 1):
            print(f"    第 {layer_idx} 层 ({len(layer_tasks)} 个任务):")
            for task_id in layer_tasks:
                task = self.task_manager.get_task(task_id)
                if task:
                    deps_str = f" <- 依赖: {', '.join(task.dependencies)}" if task.dependencies else ""
                    print(f"      - {task_id}: {task.title}{deps_str}")

        return plan

    def _apply_plan(self, plan: Dict):
        """应用计划：保存架构并创建任务"""
        if "ROOT" not in self.task_manager.tasks:
            root_task = Task(
                id="ROOT",
                title="项目规划",
                description=self.context.get("requirement", ""),
                task_type="design"
            )
            self.task_manager.add_task(root_task)

        # 保存架构设计
        arch_path = "docs/architecture.md"
        arch_content = f"""# {self.project_name} 架构设计

## 项目分析
{json.dumps(plan.get("project_analysis", {}), indent=2, ensure_ascii=False)}

## 架构
{json.dumps(plan.get("architecture", {}), indent=2, ensure_ascii=False)}

## 技术栈
{json.dumps(plan.get("project_analysis", {}).get("tech_stack_recommendation", {}), indent=2, ensure_ascii=False)}
"""
        self.tools.execute("file", action="write", path=arch_path, content=arch_content)

        # 创建子任务
        for task_data in plan.get("tasks", []):
            task = Task(
                id=task_data["id"],
                title=task_data["title"],
                description=task_data.get("description", ""),
                task_type=task_data.get("type", "backend"),
                dependencies=task_data.get("dependencies", []),
                acceptance_criteria=task_data.get("acceptance_criteria", []),
                contract_file=task_data.get("contract_file")
            )

            # 设置输出文件
            if "output_files" in task_data:
                for i, f in enumerate(task_data["output_files"]):
                    task.output_artifacts[f"file_{i}"] = f

            self.task_manager.add_task(task)

        # 保存任务计划
        self.task_manager.export_to_json(os.path.join(self.output_dir, "tasks.json"))

    def _development_phase(self):
        """开发阶段 - 并行执行任务"""
        from concurrent.futures import ThreadPoolExecutor, as_completed
        import threading

        execution_plan = self.task_manager.calculate_execution_plan()

        # 如果禁用测试，过滤掉测试任务
        if not self.enable_testing:
            filtered_plan = []
            for layer_tasks in execution_plan:
                filtered_layer = [
                    tid for tid in layer_tasks
                    if self.task_manager.get_task(tid).task_type != "test"
                ]
                if filtered_layer:
                    filtered_plan.append(filtered_layer)
            execution_plan = filtered_plan
            print(f"  [TEST] 测试已禁用，跳过测试任务")

        lock = threading.Lock()

        for layer_idx, layer_tasks in enumerate(execution_plan):
            layer_start = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            print(f"\n  [LAYER] [{layer_start}] 执行层 {layer_idx + 1}: {len(layer_tasks)} 个任务")

            # 先打印本层所有任务
            for task_id in layer_tasks:
                task = self.task_manager.get_task(task_id)
                if task:
                    print(f"    - {task_id}: {task.title} [状态: {task.status.name}, 依赖: {task.dependencies}]")

            print(f"    [LAYER] [{layer_start}] 启动并行执行 {len(layer_tasks)} 个任务 (max_workers={len(layer_tasks)})")

            def execute_single_task(task_id):
                import time
                start_time = time.time()
                start_str = datetime.now().strftime("%H:%M:%S.%f")[:-3]

                # 立即打印开始标记
                with lock:
                    print(f"    [START] [{start_str}] {task_id}: 线程启动")

                task = self.task_manager.get_task(task_id)
                if not task or task.status == TaskStatus.COMPLETED:
                    with lock:
                        print(f"    [SKIP] [{start_str}] {task_id}: 任务不存在或已完成")
                    return None, "skipped"

                # 跳过设计类任务（已在规划阶段完成）
                if task.task_type == "design":
                    with lock:
                        print(f"    [SKIP] [{start_str}] {task_id}: 设计类任务跳过 (耗时 0.00s)")
                    self.task_manager.update_status(task_id, TaskStatus.COMPLETED)
                    return task_id, "design_skipped"

                # 分配 Agent
                agent = self._assign_agent(task)
                if not agent:
                    with lock:
                        print(f"    [ERROR] [{start_str}] {task_id}: 无可用 Agent")
                    return task_id, "no_agent"

                # 检查任务状态是否允许分配
                with lock:
                    task = self.task_manager.get_task(task_id)
                    if task.status not in [TaskStatus.READY, TaskStatus.PENDING]:
                        print(f"    [WARN] [{start_str}] {task_id} 状态为 {task.status.name}, 等待依赖完成...")
                        return task_id, "not_ready"

                    print(f"    >>>  [{start_str}] {task_id}: {task.title} -> {agent.agent_id}")
                    print(f"    [EXEC] [{start_str}] {task_id}: 开始执行...")
                    self.task_manager.assign_task(task_id, agent.agent_id)
                    self.task_manager.update_status(task_id, TaskStatus.IN_PROGRESS)

                # 记录任务开始
                self._start_task(task_id, task.task_type)

                try:
                    print(f"    [EXEC] [{start_str}] {task_id}: 调用 Agent.execute...")
                    result = agent.execute(task, self.context)

                    # 打印执行结果摘要
                    elapsed = time.time() - start_time
                    end_str = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    files_created = result.get("files_created", [])
                    status = result.get("status", "unknown")
                    with lock:
                        print(f"    [EXEC] [{end_str}] {task_id}: Agent 执行完成 (耗时 {elapsed:.2f}s)")
                        print(f"           状态={status}, 生成 {len(files_created)} 个文件")
                        if files_created:
                            for f in files_created[:3]:  # 只显示前3个
                                print(f"           - {f}")
                            if len(files_created) > 3:
                                print(f"           ... 还有 {len(files_created)-3} 个文件")

                    with lock:
                        self.context["task_results"][task_id] = result
                        self.task_manager.update_status(
                            task_id,
                            TaskStatus.COMPLETED,
                            result=result
                        )
                        print(f"    [OK] [{end_str}] {task_id}: 任务完成 (总耗时 {elapsed:.2f}s)")

                    # 记录任务完成
                    self._end_task(task_id, "completed")

                    return task_id, "success", result

                except Exception as e:
                    elapsed = time.time() - start_time
                    error_msg = str(e)
                    end_str = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    with lock:
                        print(f"    [ERROR] [{end_str}] {task_id}: 执行异常 - {error_msg[:100]}")
                        print(f"           耗时 {elapsed:.2f}s")
                        self.task_manager.update_status(
                            task_id,
                            TaskStatus.FAILED,
                            error=error_msg
                        )
                    # 记录任务失败
                    self._end_task(task_id, "failed")
                    return task_id, "error", error_msg

            # 并行执行本层任务
            with ThreadPoolExecutor(max_workers=len(layer_tasks)) as executor:
                future_to_task = {
                    executor.submit(execute_single_task, task_id): task_id
                    for task_id in layer_tasks
                }

                for future in as_completed(future_to_task):
                    task_id = future_to_task[future]
                    try:
                        result = future.result()
                        status = result[1] if result else "unknown"

                        if status == "success":
                            print(f"    [OK] {task_id} 完成")
                        elif status == "error":
                            error = result[2] if len(result) > 2 else "Unknown error"
                            print(f"    [FAIL] {task_id} 失败: {error}")
                            # 创建 Bug
                            task = self.task_manager.get_task(task_id)
                            if task:
                                self._create_bug_from_task_failure(task, str(error))
                        elif status == "not_ready":
                            print(f"    [SKIP] {task_id} 依赖未完成")
                        elif status == "no_agent":
                            print(f"    [WARN] 无可用 Agent: {task_id}")

                    except Exception as e:
                        err_str = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                        print(f"    [ERROR] [{err_str}] {task_id} 执行异常: {e}")

            # 本层执行完成后打印总结
            print(f"\n  [SUMMARY] 执行层 {layer_idx + 1} 完成")
            completed_in_layer = sum(1 for tid in layer_tasks
                                     if self.task_manager.get_task(tid).status == TaskStatus.COMPLETED)
            print(f"           - 成功: {completed_in_layer}/{len(layer_tasks)}")

            # 打印生成的文件
            all_files = []
            for tid in layer_tasks:
                task = self.task_manager.get_task(tid)
                if task and task.status == TaskStatus.COMPLETED:
                    result = self.context.get("task_results", {}).get(tid, {})
                    files = result.get("files_created", [])
                    all_files.extend(files)
            if all_files:
                print(f"           - 生成文件: {len(all_files)} 个")
                for f in all_files[:5]:
                    print(f"             • {f}")
                if len(all_files) > 5:
                    print(f"             ... 还有 {len(all_files)-5} 个")

    def _evaluation_phase(self) -> bool:
        """
        评估阶段
        返回: True = 需要继续迭代, False = 完成
        """
        judge = self.agents["judge"]

        # 评估完成的任务
        completed_tasks = self.task_manager.get_tasks_by_status(TaskStatus.COMPLETED)

        needs_revision = False

        for task in completed_tasks:
            # 跳过已评估过的（除非需要重新评估）
            if task.id in self.context.get("evaluated", set()):
                continue

            # Judge 评估
            eval_result = judge.execute(task, {
                **self.context,
                "revision_count": self.context["revision_count"].get(task.id, 0)
            })

            decision = eval_result["decision"]

            if decision["action"] == "APPROVE":
                print(f"  [OK] {task.id}: {decision['message']}")
                self.context.setdefault("evaluated", set()).add(task.id)

            elif decision["action"] in ["REVISION", "REJECT"]:
                print(f"  [REVISION] {task.id}: {decision['message']}")
                needs_revision = True

                # 标记需要修改
                self.task_manager.update_status(task.id, TaskStatus.NEEDS_REVISION)
                self.context["revision_count"][task.id] = \
                    self.context["revision_count"].get(task.id, 0) + 1

                # 获取负责此任务的 agent 进行修改
                agent_id = task.assigned_to
                if agent_id and agent_id in self.agents:
                    agent = self.agents[agent_id]
                    if hasattr(agent, 'revise_code'):
                        agent.revise_code(
                            task,
                            eval_result["evaluation"].get("feedback", ""),
                            self.context
                        )

            elif decision["action"] == "FORCE_APPROVE":
                print(f"  [WARN]  {task.id}: {decision['message']}")
                self.context.setdefault("evaluated", set()).add(task.id)

        # 检查前后端一致性（如果有前后端任务）
        backend_tasks = self.task_manager.get_tasks_by_type("backend")
        frontend_tasks = self.task_manager.get_tasks_by_type("frontend")

        if backend_tasks and frontend_tasks:
            print("\n  检查前后端 API 一致性...")
            # 找到相关的配对进行检查
            for be_task in backend_tasks:
                for fe_task in frontend_tasks:
                    # 简化的配对逻辑：检查是否有共同的契约文件
                    if be_task.contract_file and fe_task.input_artifacts.get("contract") == be_task.contract_file:
                        consistency = judge.evaluate_api_consistency(be_task, fe_task)
                        if not consistency.get("consistent", True):
                            print(f"    [WARN]  {be_task.id} -> {fe_task.id}: API 不一致")
                            needs_revision = True
                        else:
                            print(f"    [OK] {be_task.id} -> {fe_task.id}: API 一致")

        return needs_revision and self.current_iteration < self.max_iterations

    def _create_bug_from_test_failure(self, test_task: Task, test_result: Dict):
        """从测试失败创建 Bug"""
        # 找出相关的实现任务
        related_impl_task = None
        for dep_id in test_task.dependencies:
            dep_task = self.task_manager.get_task(dep_id)
            if dep_task and dep_task.task_type in ["backend", "frontend"]:
                related_impl_task = dep_task
                break

        bug = self.bug_tracker.create_bug(
            title=f"测试失败: {test_task.title}",
            description=f"测试执行失败\n\n错误输出:\n{test_result.get('output', 'N/A')}",
            discovered_by=test_task.assigned_to or "tester",
            related_task_id=related_impl_task.id if related_impl_task else None,
            severity="high" if related_impl_task else "medium",
            reproduction_steps=["运行测试", f"测试任务: {test_task.id}"],
            error_logs=test_result.get('output', '')
        )

        self.context["bugs_discovered"].append(bug.id)

        # 自动分类并创建修复任务
        if related_impl_task:
            agent_id = related_impl_task.assigned_to
            if agent_id:
                fix_task = self.bug_tracker.triage_bug(bug.id, agent_id)
                print(f"    [BUG] 创建 Bug {bug.id} 并分配修复任务 {fix_task.id}")

    def _create_bug_from_task_failure(self, task: Task, error: str):
        """从任务执行失败创建 Bug"""
        bug = self.bug_tracker.create_bug(
            title=f"任务执行失败: {task.title}",
            description=f"任务执行过程中抛出异常\n\n错误:\n{error}",
            discovered_by=task.assigned_to or "system",
            related_task_id=task.id,
            severity="critical",
            reproduction_steps=[f"执行任务: {task.id}"],
            error_logs=error,
            affected_files=list(task.output_artifacts.values())
        )

        self.context["bugs_discovered"].append(bug.id)

        # 分配修复
        if task.assigned_to:
            fix_task = self.bug_tracker.triage_bug(bug.id, task.assigned_to)
            print(f"    [BUG] 创建 Bug {bug.id} 并分配修复任务 {fix_task.id}")

    def _bug_fix_phase(self) -> bool:
        """
        Bug 修复阶段
        执行所有 Bug 修复任务

        Returns:
            True = 有 bug 被修复, False = 没有需要修复的 bug
        """
        open_bugs = self.bug_tracker.get_open_bugs()

        if not open_bugs:
            return False

        print(f"\n[BUG] Bug 修复阶段: {len(open_bugs)} 个待修复")

        # 获取所有修复任务
        fix_tasks = []
        for bug in open_bugs:
            if bug.fix_task_id:
                fix_task = self.task_manager.get_task(bug.fix_task_id)
                if fix_task and fix_task.status in [TaskStatus.PENDING, TaskStatus.READY]:
                    fix_tasks.append((bug, fix_task))

        # 执行修复任务
        for bug, fix_task in fix_tasks:
            agent = self._assign_agent(fix_task)
            if not agent:
                continue

            print(f"    >>>  修复 {bug.id}: {fix_task.title} -> {agent.agent_id}")
            self.bug_tracker.start_fix(bug.id)
            self.task_manager.assign_task(fix_task.id, agent.agent_id)
            self.task_manager.update_status(fix_task.id, TaskStatus.IN_PROGRESS)

            try:
                result = agent.execute(fix_task, self.context)
                self.task_manager.update_status(
                    fix_task.id,
                    TaskStatus.COMPLETED,
                    result=result
                )
                self.bug_tracker.complete_fix(bug.id)

                # 创建验证任务（如果是测试 Agent）
                if agent.role == "tester" or "test" in fix_task.task_type:
                    self.bug_tracker.verify_fix(bug.id, agent.agent_id, passed=True)

                print(f"    [OK] {bug.id} 修复完成")

            except Exception as e:
                self.task_manager.update_status(
                    fix_task.id,
                    TaskStatus.FAILED,
                    error=str(e)
                )
                print(f"    [FAIL] {bug.id} 修复失败: {e}")

        return True

    def _assign_agent(self, task: Task) -> Optional[DeveloperAgent]:
        """为任务分配合适的 Agent"""
        project_lead_ctx = self.context.get("project_lead", {})
        route_cfg = project_lead_ctx.get("expert_route", {})
        failed_agents = set(project_lead_ctx.get("failed_agents", []))
        active_expert_map = project_lead_ctx.setdefault("active_expert_by_task", {})

        fallback_map = {
            "backend": ["backend-01", "backend-02"],
            "frontend": ["frontend-01", "frontend-02"],
            "test": ["tester-01"],
            "devops": ["devops-01"],
        }
        candidates = fallback_map.get(task.task_type, [])

        routed_expert_id = self.project_lead.route_task(
            task.task_type,
            route_cfg,
            failed_agents=failed_agents,
        )
        if routed_expert_id and candidates:
            role_cfg = (route_cfg or {}).get(task.task_type, {}) or {}
            primary = role_cfg.get("primary")
            backup = role_cfg.get("backup")

            if routed_expert_id == primary:
                preferred_agent_id = candidates[0]
            elif routed_expert_id == backup and len(candidates) > 1:
                preferred_agent_id = candidates[1]
            else:
                preferred_agent_id = candidates[0]

            agent = self.agents.get(preferred_agent_id)
            if agent and preferred_agent_id not in failed_agents:
                profile = resolve_expert_profile(self.effective_catalog, routed_expert_id)
                apply_profile_to_agent(agent, profile)
                active_expert_map[task.id] = routed_expert_id
                return agent

        # 回退到固定映射，确保任务仍可继续。
        for agent_id in candidates:
            if agent_id in self.agents and agent_id not in failed_agents:
                return self.agents[agent_id]

        for agent_id in candidates:
            if agent_id in self.agents:
                return self.agents[agent_id]

        return None

    def _generate_report(self) -> Dict:
        """生成项目报告"""
        progress = self.task_manager.get_progress()

        # 统计代码
        total_lines = 0
        file_count = 0

        try:
            for root, dirs, files in os.walk(self.output_dir):
                # 排除 __pycache__ 等
                dirs[:] = [d for d in dirs if not d.startswith('.') and d != '__pycache__']

                for file in files:
                    if file.endswith(('.py', '.ts', '.tsx', '.js', '.jsx', '.yaml', '.yml')):
                        filepath = os.path.join(root, file)
                        try:
                            with open(filepath, 'r', encoding='utf-8') as f:
                                lines = len(f.readlines())
                                total_lines += lines
                                file_count += 1
                        except:
                            pass
        except:
            pass

        # Bug 统计
        bug_stats = self.bug_tracker.get_bug_statistics()

        # 准备监控指标
        metrics_data = self.get_metrics()
        # 转换 datetime 为字符串以便 JSON 序列化
        for phase_name, phase_data in metrics_data.get("phases", {}).items():
            if phase_data.get("start_time"):
                phase_data["start_time"] = phase_data["start_time"].isoformat()
            if phase_data.get("end_time"):
                phase_data["end_time"] = phase_data["end_time"].isoformat()

        for task_id, task_data in metrics_data.get("tasks", {}).items():
            if task_data.get("start_time"):
                task_data["start_time"] = task_data["start_time"].isoformat()
            if task_data.get("end_time"):
                task_data["end_time"] = task_data["end_time"].isoformat()

        report = {
            "project": self.project_name,
            "output_directory": self.output_dir,
            "execution_summary": {
                "iterations": self.current_iteration,
                "max_iterations": self.max_iterations,
                "total_tasks": progress["total"],
                "completed_tasks": progress["completed"],
                "failed_tasks": progress["failed"],
                "progress_percent": f"{progress['progress_percent']:.1f}%"
            },
            "metrics": {
                "total_duration_seconds": metrics_data.get("total_duration", 0),
                "phases": metrics_data.get("phases", {}),
                "task_count": len(metrics_data.get("tasks", {})),
                "tokens": metrics_data.get("tokens", {})
            },
            "code_statistics": {
                "total_files": file_count,
                "total_lines_of_code": total_lines
            },
            "bug_statistics": bug_stats,
            "agents_involved": list(self.agents.keys()),
            "generated_files": self._list_generated_files()
        }

        # 保存报告
        report_path = os.path.join(self.output_dir, "report.json")
        with open(report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

        print(f"\n{'='*60}")
        print("[Report]")
        print(f"{'='*60}")
        print(f"项目: {report['project']}")
        print(f"输出目录: {report['output_directory']}")
        print(f"迭代次数: {report['execution_summary']['iterations']}")
        print(f"任务完成: {report['execution_summary']['completed_tasks']}/{report['execution_summary']['total_tasks']}")
        print(f"代码统计: {report['code_statistics']['total_files']} 文件, {report['code_statistics']['total_lines_of_code']} 行")

        # 时间和 Token 统计
        print(f"\n[Metrics]")
        print(f"  总耗时: {report['metrics']['total_duration_seconds']:.2f} 秒")
        print(f"  Token 消耗: {report['metrics']['tokens'].get('total_tokens', 0):,}")
        print(f"    - Prompt: {report['metrics']['tokens'].get('prompt_tokens', 0):,}")
        print(f"    - Completion: {report['metrics']['tokens'].get('completion_tokens', 0):,}")

        # 阶段耗时
        if report['metrics']['phases']:
            print(f"\n  阶段耗时:")
            for phase_name, phase_data in report['metrics']['phases'].items():
                duration = phase_data.get('duration_seconds', 0)
                print(f"    - {phase_name}: {duration:.2f}s")

        # Bug 统计
        bug_stats = report['bug_statistics']
        if bug_stats['total'] > 0:
            print(f"\n[BUG] Bug 统计:")
            print(f"  总数: {bug_stats['total']} (打开: {bug_stats['open']}, 关闭: {bug_stats['closed']})")
            if bug_stats.get('by_severity'):
                print(f"  严重程度: {bug_stats['by_severity']}")

        print(f"\n报告已保存: {report_path}")

        return report

    def _list_generated_files(self) -> List[str]:
        """列出生成的文件"""
        files = []
        try:
            for root, dirs, filenames in os.walk(self.output_dir):
                dirs[:] = [d for d in dirs if not d.startswith('.') and d != '__pycache__']
                for f in filenames:
                    filepath = os.path.join(root, f)
                    rel_path = os.path.relpath(filepath, self.output_dir)
                    files.append(rel_path)
        except:
            pass
        return files

    def _has_active_bugs(self) -> bool:
        """检查是否有未解决的 Bug"""
        from .core.task_manager import BugStatus
        return any(
            bug.status in [BugStatus.OPEN, BugStatus.TRIAGED, BugStatus.IN_PROGRESS]
            for bug in self.bug_tracker.bugs.values()
        )

    def _maybe_generate_docker_compose(self) -> None:
        """全栈项目且缺少 docker-compose.yml 时自动生成"""
        compose_path = os.path.join(self.output_dir, "docker-compose.yml")
        if os.path.exists(compose_path):
            return

        fullstack = self._detect_fullstack_layout()
        if not fullstack:
            return

        backend_path = fullstack["backend_path"]
        frontend_path = fullstack["frontend_path"]
        backend_type = fullstack["backend_type"]

        backend_container_port = 12001 if backend_type == "python" else 12000
        frontend_container_port = 12000

        backend_host_port = backend_container_port
        frontend_host_port = frontend_container_port
        if backend_host_port == frontend_host_port:
            backend_host_port = 12001 if frontend_host_port != 12001 else 12002

        backend_rel = os.path.relpath(backend_path, self.output_dir).replace("\\", "/")
        frontend_rel = os.path.relpath(frontend_path, self.output_dir).replace("\\", "/")
        if backend_rel == ".":
            backend_rel = "."

        api_url = f"http://backend:{backend_container_port}"

        compose_content = f"""version: "3.9"

services:
  backend:
    build: {backend_rel}
    ports:
      - "{backend_host_port}:{backend_container_port}"
    environment:
      - PORT={backend_container_port}

  frontend:
    build: {frontend_rel}
    ports:
      - "{frontend_host_port}:{frontend_container_port}"
    depends_on:
      - backend
    environment:
      - API_BASE_URL={api_url}
      - VITE_API_BASE_URL={api_url}
      - REACT_APP_API_BASE_URL={api_url}
      - NEXT_PUBLIC_API_BASE_URL={api_url}
"""

        try:
            with open(compose_path, "w", encoding="utf-8") as f:
                f.write(compose_content)
            print(f"[INFO] 已生成 docker-compose.yml: {compose_path}")
        except Exception as e:
            print(f"[WARN] 生成 docker-compose.yml 失败: {e}")

    def _detect_fullstack_layout(self) -> Optional[Dict[str, str]]:
        """检测全栈目录结构，返回 backend_path/frontend_path/backend_type"""
        frontend_path = self._find_frontend_dir(self.output_dir)
        if not frontend_path:
            return None

        backend_info = self._find_backend_dir(self.output_dir)
        if not backend_info:
            return None

        backend_path, backend_type = backend_info
        return {
            "backend_path": backend_path,
            "frontend_path": frontend_path,
            "backend_type": backend_type
        }

    def _find_frontend_dir(self, base_dir: str) -> Optional[str]:
        """查找前端目录（frontend/client/web/ui）"""
        candidates = ["frontend", "client", "web", "ui"]
        for name in candidates:
            path = os.path.join(base_dir, name)
            if os.path.exists(os.path.join(path, "package.json")) and \
               os.path.exists(os.path.join(path, "src")):
                return path
        return None

    def _find_backend_dir(self, base_dir: str) -> Optional[tuple]:
        """查找后端目录，返回 (path, type)"""
        candidates = ["backend", "."]  # backend 子目录或项目根目录
        for name in candidates:
            path = os.path.join(base_dir, name)
            if not os.path.isdir(path):
                continue
            backend_type = self._detect_backend_type(path)
            if backend_type:
                return path, backend_type
        return None

    def _detect_backend_type(self, path: str) -> Optional[str]:
        """检测后端类型：python 或 node"""
        project_info = os.path.join(path, ".project-info.json")
        if os.path.exists(project_info):
            try:
                with open(project_info, "r", encoding="utf-8") as f:
                    info = json.load(f)
                if info.get("project_type") == "python":
                    return "python"
                if info.get("project_type") == "nodejs":
                    return "node"
            except Exception:
                pass

        if os.path.exists(os.path.join(path, "requirements.txt")):
            for entry in ["main.py", "app.py", "server.py"]:
                if os.path.exists(os.path.join(path, entry)):
                    return "python"

        package_json = os.path.join(path, "package.json")
        if os.path.exists(package_json):
            try:
                with open(package_json, "r", encoding="utf-8") as f:
                    package = json.load(f)
                deps = package.get("dependencies", {}) or {}
                if any(dep in deps for dep in ["express", "koa", "fastify", "nest", "hapi"]):
                    return "node"
            except Exception:
                pass
            for entry in ["server.js", "app.js", "index.js", "main.js"]:
                if os.path.exists(os.path.join(path, entry)):
                    return "node"

        return None

    def _generate_design_document(self):
        """生成设计文档"""
        print("  [DOC] 生成设计文档...")

        # 收集项目信息
        tasks_info = []
        for task in self.task_manager.tasks.values():
            tasks_info.append({
                "id": task.id,
                "title": task.title,
                "type": task.task_type,
                "description": task.description,
                "dependencies": task.dependencies,
                "status": task.status.name
            })

        # 生成设计文档
        prompt = f"""基于以下项目信息，生成一份详细的设计文档。

## 项目信息
项目名称: {self.project_name}
原始需求: {self.context.get('requirement', 'N/A')}

## 任务列表
{json.dumps(tasks_info, indent=2, ensure_ascii=False)}

## 要求
1. 描述系统架构和设计思路
2. 说明模块划分和职责
3. 描述数据流和交互流程
4. 说明关键技术选型理由

输出格式为 Markdown，使用中文。
"""

        try:
            planner = self.agents["planner"]
            response = planner.call_llm(prompt, stream=False)

            # 保存设计文档
            design_doc_path = os.path.join(self.output_dir, "docs", "DESIGN.md")
            self.tools.execute("file", action="write", path=design_doc_path, content=response.content)
            print(f"  [DOC] 设计文档已保存: {design_doc_path}")
        except Exception as e:
            print(f"  [WARN] 生成设计文档失败: {e}")

    def _generate_readme(self):
        """生成项目 README"""
        print("  [DOC] 生成项目 README...")

        # 收集文件信息
        files_list = self._list_generated_files()
        file_structure = "\n".join([f"  - {f}" for f in files_list[:20]])
        if len(files_list) > 20:
            file_structure += f"\n  ... 还有 {len(files_list) - 20} 个文件"

        # 统计代码行数
        total_lines = 0
        for root, dirs, files in os.walk(self.output_dir):
            dirs[:] = [d for d in dirs if not d.startswith('.') and d != '__pycache__']
            for file in files:
                if file.endswith(('.py', '.ts', '.tsx', '.js', '.jsx', '.html', '.css')):
                    filepath = os.path.join(root, file)
                    try:
                        with open(filepath, 'r', encoding='utf-8') as f:
                            total_lines += len(f.readlines())
                    except:
                        pass

        # 生成 README
        prompt = f"""基于以下项目信息，生成一份完整的项目 README.md。

## 项目信息
项目名称: {self.project_name}
原始需求: {self.context.get('requirement', 'N/A')}

## 文件结构
{file_structure}

## 代码统计
总代码行数: {total_lines}

## 要求
1. 项目简介和主要功能
2. 技术栈说明
3. 项目结构说明
4. 安装和运行说明（根据文件类型推测）
5. 使用示例
6. 贡献指南（如适用）

输出格式为 Markdown，使用中文。
"""

        try:
            planner = self.agents["planner"]
            response = planner.call_llm(prompt, stream=False)

            # 保存 README
            readme_path = os.path.join(self.output_dir, "README.md")
            self.tools.execute("file", action="write", path=readme_path, content=response.content)
            print(f"  [DOC] README 已保存: {readme_path}")
        except Exception as e:
            print(f"  [WARN] 生成 README 失败: {e}")
