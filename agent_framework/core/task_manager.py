"""
任务管理器 - 任务调度、依赖解析、状态追踪
"""
from enum import Enum, auto
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Set, Callable, Any
from datetime import datetime
import json


class TaskStatus(Enum):
    PENDING = auto()      # 等待执行
    READY = auto()        # 依赖满足，可以执行
    ASSIGNED = auto()     # 已分配给 Agent
    IN_PROGRESS = auto()  # 正在执行
    COMPLETED = auto()    # 完成
    FAILED = auto()       # 失败
    BLOCKED = auto()      # 依赖未满足
    NEEDS_REVISION = auto()  # 需要修改


class BugStatus(Enum):
    """Bug 状态"""
    OPEN = auto()         # 新发现
    TRIAGED = auto()      # 已分类，待修复
    IN_PROGRESS = auto()  # 正在修复
    FIXED = auto()        # 已修复，待验证
    VERIFIED = auto()     # 验证通过
    CLOSED = auto()       # 关闭
    REOPENED = auto()     # 重新打开


@dataclass
class Task:
    """开发任务"""
    id: str
    title: str
    description: str
    task_type: str  # design | backend | frontend | test | devops | review
    status: TaskStatus = TaskStatus.PENDING

    # 依赖关系
    dependencies: List[str] = field(default_factory=list)  # 依赖的任务ID
    dependents: List[str] = field(default_factory=list)   # 依赖本任务的任务ID

    # 执行相关
    assigned_to: Optional[str] = None  # 分配的 Agent ID
    parent_task_id: Optional[str] = None  # 父任务ID（用于子任务）
    sub_tasks: List[str] = field(default_factory=list)

    # 输入输出
    input_artifacts: Dict[str, str] = field(default_factory=dict)   # 输入文件 {name: path}
    output_artifacts: Dict[str, str] = field(default_factory=dict)  # 输出文件 {name: path}
    contract_file: Optional[str] = None  # API契约文件（前后端协作）

    # 验收标准
    acceptance_criteria: List[str] = field(default_factory=list)

    # 执行记录
    created_at: datetime = field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    execution_result: Optional[Dict] = None
    error_message: Optional[str] = None

    # 元数据
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "type": self.task_type,
            "status": self.status.name,
            "dependencies": self.dependencies,
            "assigned_to": self.assigned_to,
            "contract_file": self.contract_file,
            "input_artifacts": self.input_artifacts,
            "output_artifacts": self.output_artifacts,
            "acceptance_criteria": self.acceptance_criteria,
            "created_at": self.created_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None
        }


@dataclass
class Bug:
    """
    Bug 记录
    用于跟踪和管理 Bug 修复流程
    """
    id: str
    title: str
    description: str
    status: BugStatus = BugStatus.OPEN

    # 分类信息
    severity: str = "medium"  # critical | high | medium | low
    component: str = ""       # 所属组件/模块
    task_type: str = ""       # 对应任务类型 backend | frontend | test

    # 关联关系
    related_task_id: Optional[str] = None  # 发现此bug的原任务
    fix_task_id: Optional[str] = None      # 修复此bug的任务ID

    # 复现信息
    reproduction_steps: List[str] = field(default_factory=list)
    expected_behavior: str = ""
    actual_behavior: str = ""

    # 定位信息
    affected_files: List[str] = field(default_factory=list)
    error_logs: str = ""

    # 时间线
    discovered_at: datetime = field(default_factory=datetime.now)
    triaged_at: Optional[datetime] = None
    fixed_at: Optional[datetime] = None
    verified_at: Optional[datetime] = None

    # 人员
    discovered_by: Optional[str] = None  # Agent ID
    assigned_to: Optional[str] = None    # 修复 Agent ID
    verified_by: Optional[str] = None    # 验证 Agent ID

    def to_dict(self) -> Dict:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "status": self.status.name,
            "severity": self.severity,
            "component": self.component,
            "related_task_id": self.related_task_id,
            "fix_task_id": self.fix_task_id,
            "reproduction_steps": self.reproduction_steps,
            "affected_files": self.affected_files,
            "discovered_at": self.discovered_at.isoformat(),
            "fixed_at": self.fixed_at.isoformat() if self.fixed_at else None
        }


class BugTracker:
    """
    Bug 追踪器
    管理 Bug 的全生命周期：发现 -> 分类 -> 修复 -> 验证
    """

    def __init__(self, task_manager: "TaskManager"):
        self.bugs: Dict[str, Bug] = {}
        self.task_manager = task_manager
        self._id_counter = 0

    def _generate_bug_id(self) -> str:
        """生成 Bug ID"""
        self._id_counter += 1
        return f"BUG-{self._id_counter:04d}"

    def create_bug(
        self,
        title: str,
        description: str,
        discovered_by: str,
        related_task_id: Optional[str] = None,
        severity: str = "medium",
        reproduction_steps: List[str] = None,
        affected_files: List[str] = None,
        error_logs: str = ""
    ) -> Bug:
        """
        创建新的 Bug 记录

        Args:
            title: Bug 标题
            description: 详细描述
            discovered_by: 发现者 Agent ID
            related_task_id: 关联的任务 ID
            severity: 严重程度
            reproduction_steps: 复现步骤
            affected_files: 受影响的文件
            error_logs: 错误日志
        """
        bug = Bug(
            id=self._generate_bug_id(),
            title=title,
            description=description,
            status=BugStatus.OPEN,
            severity=severity,
            discovered_by=discovered_by,
            related_task_id=related_task_id,
            reproduction_steps=reproduction_steps or [],
            affected_files=affected_files or [],
            error_logs=error_logs
        )

        # 从 related_task 推断 task_type 和 component
        if related_task_id:
            task = self.task_manager.get_task(related_task_id)
            if task:
                bug.task_type = task.task_type
                # component 可以从任务标题或输出文件推断
                bug.component = self._infer_component(task)

        self.bugs[bug.id] = bug
        print(f"[BUG] {bug.id}: {title} ({severity})")
        return bug

    def _infer_component(self, task: Task) -> str:
        """从任务推断组件名称"""
        # 简单的启发式推断
        title_lower = task.title.lower()
        if "auth" in title_lower or "login" in title_lower:
            return "authentication"
        elif "api" in title_lower:
            return "api"
        elif "database" in title_lower or "schema" in title_lower:
            return "database"
        elif "ui" in title_lower or "page" in title_lower or "component" in title_lower:
            return "frontend"
        else:
            return task.task_type

    def triage_bug(self, bug_id: str, assigned_to: str) -> Optional[Task]:
        """
        分类 Bug 并创建修复任务

        Args:
            bug_id: Bug ID
            assigned_to: 分配的 Agent ID

        Returns:
            创建的修复任务
        """
        bug = self.bugs.get(bug_id)
        if not bug:
            return None

        bug.status = BugStatus.TRIAGED
        bug.assigned_to = assigned_to
        bug.triaged_at = datetime.now()

        # 创建修复任务
        fix_task = Task(
            id=f"FIX-{bug.id}",
            title=f"[BugFix] {bug.title}",
            description=f"修复 Bug {bug.id}: {bug.description}\n\n复现步骤:\n" +
                       "\n".join(f"{i+1}. {step}" for i, step in enumerate(bug.reproduction_steps)),
            task_type=bug.task_type or "backend",
            acceptance_criteria=[
                f"修复: {bug.description}",
                "添加回归测试" if bug.severity in ["critical", "high"] else "验证修复"
            ]
        )

        # 如果有相关任务，修复任务依赖于该任务的输出
        if bug.related_task_id:
            fix_task.dependencies = [bug.related_task_id]
            # 如果相关任务已完成，修复任务可以立即执行
            related_task = self.task_manager.get_task(bug.related_task_id)
            if related_task and related_task.status == TaskStatus.COMPLETED:
                fix_task.status = TaskStatus.READY

        # 如果知道受影响文件，记录到任务的 input_artifacts
        if bug.affected_files:
            fix_task.input_artifacts["affected_files"] = ",".join(bug.affected_files)

        self.task_manager.add_task(fix_task)
        bug.fix_task_id = fix_task.id

        print(f"[BUG] {bug_id} 已分类，创建修复任务: {fix_task.id}")
        return fix_task

    def start_fix(self, bug_id: str):
        """开始修复"""
        bug = self.bugs.get(bug_id)
        if bug:
            bug.status = BugStatus.IN_PROGRESS

    def complete_fix(self, bug_id: str):
        """
        标记 Bug 已修复
        此时需要验证
        """
        bug = self.bugs.get(bug_id)
        if bug:
            bug.status = BugStatus.FIXED
            bug.fixed_at = datetime.now()

            # 创建验证任务
            verify_task = Task(
                id=f"VERIFY-{bug.id}",
                title=f"[Verify] {bug.title}",
                description=f"验证 Bug {bug.id} 是否已修复",
                task_type="test",
                dependencies=[bug.fix_task_id] if bug.fix_task_id else []
            )
            self.task_manager.add_task(verify_task)

            print(f"[BUG] {bug_id} 已修复，待验证")

    def verify_fix(self, bug_id: str, verified_by: str, passed: bool = True):
        """
        验证修复

        Args:
            bug_id: Bug ID
            verified_by: 验证者 Agent ID
            passed: 是否通过验证
        """
        bug = self.bugs.get(bug_id)
        if not bug:
            return

        bug.verified_by = verified_by
        bug.verified_at = datetime.now()

        if passed:
            bug.status = BugStatus.VERIFIED
            # 短暂状态后自动关闭
            bug.status = BugStatus.CLOSED
            print(f"[BUG] {bug_id} 验证通过，已关闭")
        else:
            bug.status = BugStatus.REOPENED
            print(f"[BUG] {bug_id} 验证失败，重新打开")

    def get_open_bugs(self) -> List[Bug]:
        """获取所有未关闭的 Bug"""
        return [b for b in self.bugs.values()
                if b.status not in [BugStatus.CLOSED, BugStatus.VERIFIED]]

    def get_bugs_by_severity(self, severity: str) -> List[Bug]:
        """按严重程度获取 Bug"""
        return [b for b in self.bugs.values() if b.severity == severity]

    def get_bugs_by_task(self, task_id: str) -> List[Bug]:
        """获取与特定任务相关的所有 Bug"""
        return [b for b in self.bugs.values() if b.related_task_id == task_id]

    def get_bug_statistics(self) -> Dict:
        """获取 Bug 统计信息"""
        stats = {
            "total": len(self.bugs),
            "by_status": {},
            "by_severity": {},
            "open": 0,
            "closed": 0
        }

        for bug in self.bugs.values():
            # 按状态统计
            status_name = bug.status.name
            stats["by_status"][status_name] = stats["by_status"].get(status_name, 0) + 1

            # 按严重程度统计
            stats["by_severity"][bug.severity] = stats["by_severity"].get(bug.severity, 0) + 1

            # 打开/关闭
            if bug.status in [BugStatus.CLOSED, BugStatus.VERIFIED]:
                stats["closed"] += 1
            else:
                stats["open"] += 1

        return stats


class TaskManager:
    """
    任务管理器
    - 管理所有任务的生命周期
    - 解析依赖关系
    - 调度可执行的任务
    """

    def __init__(self):
        self.tasks: Dict[str, Task] = {}
        self._listeners: List[Callable] = []  # 状态变更监听器

    def add_task(self, task: Task) -> Task:
        """添加任务"""
        if task.id in self.tasks:
            raise ValueError(f"Task {task.id} already exists")

        self.tasks[task.id] = task

        # 建立反向依赖关系：将本任务添加到依赖任务的 dependents 列表
        for dep_id in task.dependencies:
            if dep_id in self.tasks:
                if task.id not in self.tasks[dep_id].dependents:
                    self.tasks[dep_id].dependents.append(task.id)

        self._update_task_status(task)
        return task

    def create_subtask(self, parent_id: str, title: str, description: str,
                      task_type: str, **kwargs) -> Task:
        """为父任务创建子任务"""
        parent = self.get_task(parent_id)
        if not parent:
            raise ValueError(f"Parent task {parent_id} not found")

        subtask_id = f"{parent_id}-{len(parent.sub_tasks) + 1}"
        subtask = Task(
            id=subtask_id,
            title=title,
            description=description,
            task_type=task_type,
            parent_task_id=parent_id,
            **kwargs
        )

        self.add_task(subtask)
        parent.sub_tasks.append(subtask_id)

        return subtask

    def get_task(self, task_id: str) -> Optional[Task]:
        """获取任务"""
        return self.tasks.get(task_id)

    def get_ready_tasks(self) -> List[Task]:
        """获取所有可以执行的任务（依赖已满足）"""
        return [t for t in self.tasks.values() if t.status == TaskStatus.READY]

    def get_tasks_by_type(self, task_type: str) -> List[Task]:
        """按类型获取任务"""
        return [t for t in self.tasks.values() if t.task_type == task_type]

    def get_tasks_by_status(self, status: TaskStatus) -> List[Task]:
        """按状态获取任务"""
        return [t for t in self.tasks.values() if t.status == status]

    def _update_task_status(self, task: Task):
        """更新任务状态"""
        old_status = task.status

        if task.status in [TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.IN_PROGRESS]:
            return  # 终态或执行中，不自动变更

        # 检查依赖
        deps_satisfied = all(
            self.tasks.get(dep_id) and self.tasks[dep_id].status == TaskStatus.COMPLETED
            for dep_id in task.dependencies
        )

        if not deps_satisfied:
            task.status = TaskStatus.BLOCKED
        else:
            # 依赖满足，设置为 READY（从 PENDING 或 BLOCKED 都可以）
            if task.status in [TaskStatus.PENDING, TaskStatus.BLOCKED]:
                task.status = TaskStatus.READY

        if old_status != task.status:
            self._notify_status_change(task, old_status)

    def update_status(self, task_id: str, new_status: TaskStatus,
                     result: Dict = None, error: str = None):
        """手动更新任务状态"""
        task = self.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")

        old_status = task.status
        task.status = new_status

        if new_status == TaskStatus.IN_PROGRESS:
            task.started_at = datetime.now()
        elif new_status == TaskStatus.COMPLETED:
            task.completed_at = datetime.now()
            task.execution_result = result
        elif new_status == TaskStatus.FAILED:
            task.error_message = error

        # 通知依赖本任务的其他任务
        for dependent_id in task.dependents:
            dependent = self.get_task(dependent_id)
            if dependent:
                self._update_task_status(dependent)

        self._notify_status_change(task, old_status)

    def assign_task(self, task_id: str, agent_id: str):
        """分配任务给 Agent"""
        task = self.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")

        if task.status not in [TaskStatus.READY, TaskStatus.PENDING]:
            raise ValueError(f"Task {task_id} is not ready for assignment")

        task.assigned_to = agent_id
        task.status = TaskStatus.ASSIGNED

    def add_listener(self, listener: Callable):
        """添加状态变更监听器"""
        self._listeners.append(listener)

    def _notify_status_change(self, task: Task, old_status: TaskStatus):
        """通知状态变更"""
        for listener in self._listeners:
            try:
                listener(task, old_status)
            except Exception as e:
                print(f"Listener error: {e}")

    def calculate_execution_plan(self) -> List[List[str]]:
        """
        计算执行计划（拓扑排序）
        返回: [[并行任务ID列表], [下一层并行任务], ...]
        """
        # Kahn's algorithm
        in_degree = {tid: 0 for tid in self.tasks}
        adj = {tid: [] for tid in self.tasks}

        # 构建图
        for task in self.tasks.values():
            for dep_id in task.dependencies:
                if dep_id in self.tasks:
                    adj[dep_id].append(task.id)
                    in_degree[task.id] += 1

        # 初始化队列（入度为0的节点）
        queue = [tid for tid, deg in in_degree.items() if deg == 0]
        result = []

        while queue:
            # 当前层可以并行的任务
            result.append(queue)
            next_queue = []

            for tid in queue:
                for neighbor in adj[tid]:
                    in_degree[neighbor] -= 1
                    if in_degree[neighbor] == 0:
                        next_queue.append(neighbor)

            queue = next_queue

        return result

    def export_to_json(self, filepath: str):
        """导出任务列表为 JSON"""
        data = {
            "tasks": [t.to_dict() for t in self.tasks.values()],
            "execution_plan": self.calculate_execution_plan()
        }
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def get_progress(self) -> Dict:
        """获取整体进度"""
        total = len(self.tasks)
        completed = len(self.get_tasks_by_status(TaskStatus.COMPLETED))
        failed = len(self.get_tasks_by_status(TaskStatus.FAILED))
        in_progress = len(self.get_tasks_by_status(TaskStatus.IN_PROGRESS))
        ready = len(self.get_tasks_by_status(TaskStatus.READY))
        blocked = len(self.get_tasks_by_status(TaskStatus.BLOCKED))

        return {
            "total": total,
            "completed": completed,
            "failed": failed,
            "in_progress": in_progress,
            "ready": ready,
            "blocked": blocked,
            "progress_percent": (completed / total * 100) if total > 0 else 0
        }
