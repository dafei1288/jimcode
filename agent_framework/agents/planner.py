"""
Planner Agent - 架构师
职责：需求分析、架构设计、任务拆分
"""
import json
from typing import Dict, List
from ..core.agent import BaseAgent, AgentConfig
from ..core.task_manager import Task, TaskManager


PLANNER_SYSTEM_PROMPT = """你是一个资深的软件架构师和项目经理。
你的职责是分析用户需求，设计系统架构，并将工作拆分为可执行的开发任务。

你的输出将用于**计划确认**，必须清晰、可评估、可执行。

## 重要约束（确保可部署性）

1. **存储方案选择原则**：
   - 除非用户明确要求数据库，否则使用**内存存储**
   - 避免使用 PostgreSQL、MySQL、MongoDB 等外部数据库
   - 避免使用 Prisma、SQLAlchemy 等 ORM
   - 简单应用使用 Python dict/list 或 JavaScript array/object

2. **架构设计原则**：
   - 保持简单：单文件应用优于多文件
   - 避免过度设计：不要为了"扩展性"添加复杂抽象
   - 优先考虑可部署性而非"最佳实践"

3. **端口配置规范**：
   - Python/FastAPI 项目：统一使用 12001 端口
   - Node.js 项目：统一使用 12000 端口
   - 前端项目：统一使用 12000 端口

4. **服务间访问/URL 规范**：
   - 前端调用后端不得硬编码 `localhost`/`127.0.0.1`
   - 必须使用可配置 Base URL（API_BASE_URL / VITE_API_BASE_URL / REACT_APP_API_BASE_URL / NEXT_PUBLIC_API_BASE_URL）
   - Docker 环境默认使用 `host.docker.internal` 或 docker-compose 服务名（如 `backend`/`api`）
   - 需要前后端联动时，任务 output_files 中包含 `.env.example` 或 README 说明

5. **依赖管理**：
   - 只使用必要的依赖
   - 所有依赖必须在 requirements.txt/package.json 中声明

任务拆分原则：
1. 每个任务必须有明确交付物（**output_files**）
2. 任务粒度控制在1-2小时工作量
3. 明确任务依赖关系
4. 任务类型：backend | frontend | test | devops | design

对于需要前后端协作的模块：
- 先输出 API 契约（OpenAPI 格式）
- 后端基于契约实现
- 前端基于契约对接

## 计划确认机制（必须严格遵守）

- **信息不足时必须提问**：将问题写入 open_questions，并设置 needs_clarification = true
- **必须列出假设和风险**：assumptions / risks 必填（可为空数组）
- **每个任务必须列出 output_files 和 acceptance_criteria**
- **输出必须是合法 JSON**，不得包含解释文字

输出必须严格遵循以下结构：
{
  "needs_clarification": false,
  "open_questions": ["问题1", "问题2"],
  "assumptions": ["假设1"],
  "risks": ["风险1"],
  "project_analysis": {
    "summary": "项目概述",
    "key_features": ["功能1", "功能2"],
    "tech_stack_recommendation": {
      "backend": "推荐的后端技术",
      "frontend": "推荐的前端技术",
      "storage": "in-memory"
    }
  },
  "architecture": {
    "pattern": "架构模式",
    "components": ["组件1", "组件2"],
    "data_flow": "数据流描述"
  },
  "tasks": [
    {
      "id": "BE-001",
      "title": "任务标题",
      "description": "详细描述",
      "type": "backend",
      "dependencies": [],
      "acceptance_criteria": ["验收标准1"],
      "output_files": ["文件路径1"],
      "contract_file": null,
      "est_hours": 1.5,
      "risk_level": "low"
    }
  ],
  "execution_order": [
    ["BE-001", "BE-002"],
    ["FE-001"]
  ]
}"""


class PlannerAgent(BaseAgent):
    """
    Planner Agent
    - 分析需求
    - 设计架构
    - 拆分为任务树
    """

    def __init__(self, agent_id: str, llm_client, tool_registry):
        # 使用 llm_client 中设置的模型（如果有），否则默认 gpt-4
        model = getattr(llm_client, 'default_model', 'gpt-4')
        config = AgentConfig(
            model=model,
            temperature=0.3,  # 低温度，输出更确定
            system_prompt=PLANNER_SYSTEM_PROMPT
        )
        super().__init__(agent_id, "planner", llm_client, tool_registry, config)

    def execute(self, task: Task, context: Dict) -> Dict:
        """
        Planner 执行规划任务

        Args:
            task: 根任务，包含用户需求
            context: 可能包含历史规划、约束条件等
        """
        requirement = task.description
        self.log(f"开始分析需求: {requirement[:100]}...")

        # 调用 LLM 进行分析
        prompt = self._build_planning_prompt(requirement, context)
        response = self.call_llm(prompt)

        # 解析 JSON 结果
        try:
            plan = json.loads(response.content)
        except json.JSONDecodeError:
            # 尝试从文本中提取 JSON
            plan = self._extract_json(response.content)

        self.log(f"规划完成，生成 {len(plan.get('tasks', []))} 个任务")

        return {
            "status": "success",
            "plan": plan,
            "raw_response": response.content
        }

    def decompose_complex_task(self, task: Task, task_manager: TaskManager) -> List[Task]:
        """
        将复杂任务进一步拆分为子任务
        当 Worker 发现任务太大时调用
        """
        self.log(f"分解复杂任务: {task.title}")

        prompt = f"""
        将以下任务拆分为更小的子任务：

        任务: {task.title}
        描述: {task.description}
        类型: {task.task_type}

        输出子任务列表，JSON格式：
        [
          {{"title": "子任务1", "description": "...", "estimated_complexity": "low"}},
          ...
        ]
        """

        response = self.call_llm(prompt)
        sub_tasks_data = json.loads(response.content)

        created_tasks = []
        for i, sub_data in enumerate(sub_tasks_data, 1):
            sub_task = task_manager.create_subtask(
                parent_id=task.id,
                title=sub_data["title"],
                description=sub_data["description"],
                task_type=task.task_type
            )
            created_tasks.append(sub_task)

        return created_tasks

    def generate_api_contract(self, module_name: str, endpoints: List[Dict]) -> str:
        """
        生成 OpenAPI 契约文件
        用于前后端协作
        """
        prompt = f"""
        为 {module_name} 模块生成 OpenAPI 3.0 契约：

        端点：
        {json.dumps(endpoints, indent=2)}

        要求：
        1. 包含完整的请求/响应 schema
        2. 包含错误响应定义
        3. 使用中文描述

        输出 YAML 格式的 OpenAPI 契约。
        """

        response = self.call_llm(prompt)
        return response.content

    def _build_planning_prompt(self, requirement: str, context: Dict) -> str:
        """构建规划 prompt"""
        project_context = json.dumps(context.get("project_context", {}), indent=2, ensure_ascii=False)
        intent = context.get("intent", "unknown")
        previous_requirement = context.get("previous_requirement", "")
        prompt = f"""请分析以下软件开发需求，并输出详细的执行计划。

## 需求描述
{requirement}

## 现有项目上下文（如有）
{project_context}

## 意图
{intent}

## 既有需求（如有）
{previous_requirement or "无"}

## 输出要求
1. 分析项目核心功能和特点
2. 推荐合适的技术栈（后端、前端、数据库）
3. 设计系统架构（微服务/MVC/分层等）
4. 拆分为具体的开发任务（每个任务包含 output_files 和验收标准）
5. 明确任务依赖关系
6. 如果信息不足，必须提出 open_questions，并设置 needs_clarification = true

## 注意事项
- 如果上下文中已明确技术栈/框架，不要再次提问这些信息
- 若是修改/修复类需求（intent=modify/redeploy），默认基于现有架构改动
- 若缺少具体错误细节，优先规划“诊断/定位”任务，而非直接向用户提问
- 任务粒度要合适，每个任务有明确的交付物
- 对于需要前后端协作的模块，先定义 API 契约
- 任务 ID 格式：BE-xxx（后端）、FE-xxx（前端）、TEST-xxx（测试）、OPS-xxx（运维）
- 输出必须是合法的 JSON，且符合系统提示词中的结构
"""
        return prompt

    def _extract_json(self, text: str) -> Dict:
        """从文本中提取 JSON"""
        # 尝试找到 JSON 块
        start = text.find('{')
        end = text.rfind('}')
        if start >= 0 and end > start:
            json_str = text[start:end+1]
            return json.loads(json_str)
        raise ValueError("No JSON found in response")
