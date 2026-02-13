"""
任务持久化存储模块
支持任务状态保存、恢复和重试
"""
import os
import json
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict
from enum import Enum


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"


@dataclass
class TaskRecord:
    """任务记录"""
    id: str
    project_name: str
    requirement: str
    config: Dict[str, Any]
    status: TaskStatus
    output_dir: str
    created_at: str
    updated_at: str
    completed_at: Optional[str] = None
    error_message: Optional[str] = None
    metrics: Optional[Dict] = None
    current_phase: Optional[str] = None
    progress_percentage: int = 0
    plan: Optional[Dict[str, Any]] = None
    plan_status: str = "none"
    plan_updated_at: Optional[str] = None


class TaskStorage:
    """任务存储管理器"""

    def __init__(self, db_path: str = "./data/tasks.db"):
        self.db_path = db_path
        self._ensure_db()

    def _ensure_db(self):
        """确保数据库和表存在"""
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)

        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    project_name TEXT NOT NULL,
                    requirement TEXT NOT NULL,
                    config TEXT NOT NULL,
                    status TEXT NOT NULL,
                    output_dir TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT,
                    error_message TEXT,
                    metrics TEXT,
                    current_phase TEXT,
                    progress_percentage INTEGER DEFAULT 0,
                    plan TEXT,
                    plan_status TEXT DEFAULT 'none',
                    plan_updated_at TEXT
                )
            """)

            # 兼容已有数据库：缺列就补
            existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}
            if "plan" not in existing_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN plan TEXT")
            if "plan_status" not in existing_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN plan_status TEXT DEFAULT 'none'")
            if "plan_updated_at" not in existing_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN plan_updated_at TEXT")

            # 创建索引
            conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON tasks(status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_project ON tasks(project_name)")
            conn.commit()

    def create_task(self, task_id: str, project_name: str, requirement: str,
                    config: Dict, output_dir: str) -> TaskRecord:
        """创建新任务记录"""
        now = datetime.now().isoformat()
        record = TaskRecord(
            id=task_id,
            project_name=project_name,
            requirement=requirement,
            config=config,
            status=TaskStatus.PENDING,
            output_dir=output_dir,
            created_at=now,
            updated_at=now,
            plan_status="none"
        )

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """INSERT INTO tasks (id, project_name, requirement, config, status,
                    output_dir, created_at, updated_at, progress_percentage, plan, plan_status, plan_updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (record.id, record.project_name, record.requirement,
                 json.dumps(config), record.status.value, record.output_dir,
                 record.created_at, record.updated_at, 0, None, record.plan_status, None)
            )
            conn.commit()

        return record

    def update_task_status(self, task_id: str, status: TaskStatus,
                          error_message: Optional[str] = None,
                          metrics: Optional[Dict] = None,
                          current_phase: Optional[str] = None,
                          progress_percentage: Optional[int] = None):
        """更新任务状态"""
        now = datetime.now().isoformat()
        completed_at = now if status == TaskStatus.COMPLETED else None

        updates = ["status = ?", "updated_at = ?"]
        params = [status.value, now]

        if error_message is not None:
            updates.append("error_message = ?")
            params.append(error_message)

        if metrics is not None:
            updates.append("metrics = ?")
            params.append(json.dumps(metrics))

        if current_phase is not None:
            updates.append("current_phase = ?")
            params.append(current_phase)

        if progress_percentage is not None:
            updates.append("progress_percentage = ?")
            params.append(progress_percentage)

        if completed_at:
            updates.append("completed_at = ?")
            params.append(completed_at)

        params.append(task_id)

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                f"UPDATE tasks SET {', '.join(updates)} WHERE id = ?",
                params
            )
            conn.commit()

    def update_project_name(self, task_id: str, project_name: str):
        """更新项目名称"""
        now = datetime.now().isoformat()

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE tasks SET project_name = ?, updated_at = ? WHERE id = ?",
                (project_name, now, task_id)
            )
            conn.commit()

        # 同时更新内存中的任务对象
        task = self.get_task(task_id)
        if task:
            task.project_name = project_name
            task.updated_at = now

    def update_requirement(self, task_id: str, requirement: str):
        """更新需求描述"""
        now = datetime.now().isoformat()
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE tasks SET requirement = ?, updated_at = ? WHERE id = ?",
                (requirement, now, task_id)
            )
            conn.commit()

        task = self.get_task(task_id)
        if task:
            task.requirement = requirement
            task.updated_at = now

    def update_config(self, task_id: str, config_patch: Dict[str, Any]) -> Optional[TaskRecord]:
        """更新任务配置（浅合并）"""
        task = self.get_task(task_id)
        if not task:
            return None

        now = datetime.now().isoformat()
        merged_config = dict(task.config or {})
        merged_config.update(config_patch or {})

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE tasks SET config = ?, updated_at = ? WHERE id = ?",
                (json.dumps(merged_config, ensure_ascii=False), now, task_id)
            )
            conn.commit()

        task.config = merged_config
        task.updated_at = now
        return task

    def update_plan(self, task_id: str, plan: Dict[str, Any], plan_status: str = "pending"):
        """更新项目计划"""
        now = datetime.now().isoformat()
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE tasks SET plan = ?, plan_status = ?, plan_updated_at = ?, updated_at = ? WHERE id = ?",
                (json.dumps(plan, ensure_ascii=False), plan_status, now, now, task_id)
            )
            conn.commit()

        task = self.get_task(task_id)
        if task:
            task.plan = plan
            task.plan_status = plan_status
            task.plan_updated_at = now
            task.updated_at = now

    def set_plan_status(self, task_id: str, plan_status: str):
        """更新计划状态"""
        now = datetime.now().isoformat()
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE tasks SET plan_status = ?, plan_updated_at = ?, updated_at = ? WHERE id = ?",
                (plan_status, now, now, task_id)
            )
            conn.commit()

        task = self.get_task(task_id)
        if task:
            task.plan_status = plan_status
            task.plan_updated_at = now
            task.updated_at = now

    def get_task(self, task_id: str) -> Optional[TaskRecord]:
        """获取单个任务"""
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ?",
                (task_id,)
            ).fetchone()

            if row:
                return self._row_to_record(row)
            return None

    def get_tasks(self, status: Optional[TaskStatus] = None,
                  limit: int = 100) -> List[TaskRecord]:
        """获取任务列表"""
        with sqlite3.connect(self.db_path) as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY updated_at DESC LIMIT ?",
                    (status.value, limit)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY updated_at DESC LIMIT ?",
                    (limit,)
                ).fetchall()

            return [self._row_to_record(row) for row in rows]

    def get_incomplete_tasks(self) -> List[TaskRecord]:
        """获取未完成的任务（用于服务重启后恢复）"""
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                """SELECT * FROM tasks
                   WHERE status IN (?, ?)
                   ORDER BY updated_at DESC""",
                (TaskStatus.PENDING.value, TaskStatus.RUNNING.value)
            ).fetchall()

            return [self._row_to_record(row) for row in rows]

    def delete_task(self, task_id: str):
        """删除任务"""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            conn.commit()

    def _row_to_record(self, row) -> TaskRecord:
        """将数据库行转换为 TaskRecord"""
        plan_value = None
        plan_status = "none"
        plan_updated_at = None
        if len(row) > 13:
            plan_value = json.loads(row[13]) if row[13] else None
        if len(row) > 14:
            plan_status = row[14] or "none"
        if len(row) > 15:
            plan_updated_at = row[15]

        return TaskRecord(
            id=row[0],
            project_name=row[1],
            requirement=row[2],
            config=json.loads(row[3]),
            status=TaskStatus(row[4]),
            output_dir=row[5],
            created_at=row[6],
            updated_at=row[7],
            completed_at=row[8],
            error_message=row[9],
            metrics=json.loads(row[10]) if row[10] else None,
            current_phase=row[11],
            progress_percentage=row[12],
            plan=plan_value,
            plan_status=plan_status,
            plan_updated_at=plan_updated_at
        )

    def get_statistics(self) -> Dict:
        """获取任务统计信息"""
        with sqlite3.connect(self.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]

            by_status = {}
            for status in TaskStatus:
                count = conn.execute(
                    "SELECT COUNT(*) FROM tasks WHERE status = ?",
                    (status.value,)
                ).fetchone()[0]
                by_status[status.value] = count

            return {
                "total": total,
                "by_status": by_status
            }


# 全局存储实例
task_storage = TaskStorage()
