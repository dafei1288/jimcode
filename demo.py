"""
多智能体软件开发框架 Demo

演示如何使用 MultiAgentFramework 完成一个真实的软件开发任务。
"""
import os
import sys

# 添加框架到路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent_framework import (
    MultiAgentWorkflow,
    MockLLMClient,
    OpenAIClient,
    AnthropicClient,
    ThirdPartyLLMClient
)


def demo_with_mock():
    """
    使用 Mock LLM 运行 Demo（无需 API Key，用于测试框架逻辑）
    """
    print("=" * 70)
    print("Demo 1: 使用 Mock LLM（测试框架逻辑）")
    print("=" * 70)

    # 预设一些 Mock 响应
    mock_responses = {
        "规划": """{
  "project_analysis": {
    "summary": "待办事项管理应用",
    "key_features": ["用户认证", "创建/编辑/删除待办", "状态管理"],
    "tech_stack_recommendation": {
      "backend": "Python + FastAPI",
      "frontend": "React + TypeScript",
      "database": "SQLite"
    }
  },
  "architecture": {
    "pattern": "分层架构",
    "components": ["API层", "业务逻辑层", "数据访问层", "前端UI层"]
  },
  "tasks": [
    {
      "id": "BE-001",
      "title": "设计数据库Schema",
      "description": "设计用户表和待办事项表",
      "type": "backend",
      "dependencies": [],
      "acceptance_criteria": ["包含User模型", "包含Todo模型", "设置外键关系"],
      "output_files": ["models.py"]
    },
    {
      "id": "BE-002",
      "title": "实现认证API",
      "description": "实现用户注册和登录接口，输出API契约",
      "type": "backend",
      "dependencies": ["BE-001"],
      "contract_file": "contracts/auth_api.yaml",
      "acceptance_criteria": ["POST /auth/register", "POST /auth/login", "返回JWT"]
    },
    {
      "id": "BE-003",
      "title": "实现Todo CRUD API",
      "description": "实现待办事项的增删改查",
      "type": "backend",
      "dependencies": ["BE-002"],
      "contract_file": "contracts/todo_api.yaml",
      "acceptance_criteria": ["CRUD操作", "JWT验证"]
    },
    {
      "id": "FE-001",
      "title": "搭建前端项目",
      "description": "初始化React+TypeScript项目",
      "type": "frontend",
      "dependencies": [],
      "acceptance_criteria": ["项目可运行", "配置Tailwind"]
    },
    {
      "id": "FE-002",
      "title": "实现登录页面",
      "description": "使用Auth API契约实现登录",
      "type": "frontend",
      "dependencies": ["FE-001", "BE-002"],
      "acceptance_criteria": ["表单验证", "调用登录API", "存储Token"]
    },
    {
      "id": "FE-003",
      "title": "实现Todo列表页面",
      "description": "展示和操作待办事项",
      "type": "frontend",
      "dependencies": ["FE-002", "BE-003"],
      "acceptance_criteria": ["列表展示", "新增/编辑/删除"]
    },
    {
      "id": "TEST-001",
      "title": "后端API测试",
      "description": "为后端API编写单元测试",
      "type": "test",
      "dependencies": ["BE-003"],
      "acceptance_criteria": ["覆盖率>80%"]
    }
  ],
  "execution_order": [
    ["BE-001", "FE-001"],
    ["BE-002"],
    ["BE-003", "FE-002"],
    ["FE-003"],
    ["TEST-001"]
  ]
}""",
        "代码": """{
  "files": [
    {
      "path": "models.py",
      "content": "from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey\nfrom sqlalchemy.orm import relationship\nfrom datetime import datetime\nfrom database import Base\n\nclass User(Base):\n    __tablename__ = 'users'\n    \n    id = Column(Integer, primary_key=True, index=True)\n    email = Column(String, unique=True, index=True)\n    hashed_password = Column(String)\n    created_at = Column(DateTime, default=datetime.utcnow)\n    \n    todos = relationship('Todo', back_populates='owner')\n\nclass Todo(Base):\n    __tablename__ = 'todos'\n    \n    id = Column(Integer, primary_key=True, index=True)\n    title = Column(String, index=True)\n    description = Column(String)\n    completed = Column(Boolean, default=False)\n    created_at = Column(DateTime, default=datetime.utcnow)\n    owner_id = Column(Integer, ForeignKey('users.id'))\n    \n    owner = relationship('User', back_populates='todos')"
    }
  ],
  "description": "实现了User和Todo模型，包含基本字段和关系"
}""",
        "评估": """{
  "overall_score": 88,
  "dimension_scores": {
    "code_quality": 90,
    "functionality": 85,
    "test_coverage": 80,
    "architecture": 90,
    "consistency": 90
  },
  "decision": "APPROVE",
  "issues": [
    {"severity": "minor", "category": "test_coverage", "description": "可以增加边界情况测试"}
  ],
  "feedback": "代码质量良好，架构清晰，建议补充更多测试用例"
}"""
    }

    # 创建 Mock LLM 客户端
    mock_llm = MockLLMClient(responses=mock_responses)

    # 创建工作流
    workflow = MultiAgentWorkflow(
        project_name="Todo App",
        llm_client=mock_llm,
        output_dir="./output/todo_app_mock",
        max_iterations=2
    )

    # 运行
    requirement = """
    开发一个待办事项管理应用，包含：
    1. 用户注册和登录（JWT认证）
    2. 创建、查看、编辑、删除待办事项
    3. 标记待办完成状态
    4. 前端使用 React + TypeScript
    5. 后端使用 Python + FastAPI
    """

    result = workflow.run(requirement)

    print("\n" + "=" * 70)
    print("Mock Demo 完成!")
    print("=" * 70)

    return result


def demo_with_openai():
    """
    使用 OpenAI API 运行 Demo（需要 API Key）
    """
    print("\n" + "=" * 70)
    print("Demo 2: 使用 OpenAI API（需要 OPENAI_API_KEY）")
    print("=" * 70)

    # 检查 API Key
    if not os.getenv("OPENAI_API_KEY"):
        print("⚠️  未设置 OPENAI_API_KEY 环境变量")
        print("请设置环境变量后再运行: export OPENAI_API_KEY='your-key'")
        return None

    # 创建 OpenAI 客户端
    try:
        llm = OpenAIClient()
    except Exception as e:
        print(f"创建 OpenAI 客户端失败: {e}")
        return None

    # 创建工作流
    workflow = MultiAgentWorkflow(
        project_name="Real Todo App",
        llm_client=llm,
        output_dir="./output/todo_app_real",
        max_iterations=2
    )

    # 运行（相同的用户需求）
    requirement = """
    开发一个待办事项管理应用，包含：
    1. 用户注册和登录（JWT认证）
    2. 创建、查看、编辑、删除待办事项
    3. 标记待办完成状态
    4. 前端使用 React + TypeScript + TailwindCSS
    5. 后端使用 Python + FastAPI + SQLAlchemy
    6. 包含单元测试
    """

    result = workflow.run(requirement)

    print("\n" + "=" * 70)
    print("OpenAI Demo 完成!")
    print("=" * 70)

    return result


def demo_with_third_party_llm():
    """
    使用第三方 LLM 运行 Demo
    支持 DeepSeek, SiliconFlow, vLLM, Ollama 等
    """
    print("\n" + "=" * 70)
    print("Demo 3: 使用第三方 LLM (DeepSeek/SiliconFlow/vLLM/Ollama)")
    print("=" * 70)

    from agent_framework import ThirdPartyLLMClient

    # 示例 1: DeepSeek
    # llm = ThirdPartyLLMClient(
    #     api_key="sk-your-deepseek-key",
    #     base_url="https://api.deepseek.com/v1",
    #     model="deepseek-chat"
    # )

    # 示例 2: SiliconFlow
    # llm = ThirdPartyLLMClient(
    #     api_key="sk-your-siliconflow-key",
    #     base_url="https://api.siliconflow.cn/v1",
    #     model="deepseek-ai/deepseek-v2"
    # )

    # 示例 3: 本地 Ollama
    # llm = ThirdPartyLLMClient(
    #     api_key="ollama",  # Ollama 不需要 API key，但需要填点什么
    #     base_url="http://localhost:11434/v1",
    #     model="llama3.1:latest"  # 或其他你拉取的模型
    # )

    # llm = ThirdPartyLLMClient(
    #     api_key="348b3ef2-0283-4b36-8ce5-26414af7bb29",
    #     base_url="http://ark.cn-beijing.volces.com/api/v3",
    #     model="ep-20260112192502-cz26b"
    # )
    # 智谱AI GLM-4.7 - 使用 Coding API 端点
    # 文档: https://docs.bigmodel.cn/cn/coding-plan/tool/others
    llm = ThirdPartyLLMClient(
        api_key="a8a3d92ab83b49c4815f866ea9958434.bfvZfSKB94pMb71a",
        base_url="https://open.bigmodel.cn/api/coding/paas/v4",
        model="GLM-4.7"  # 注意: 必须使用大写，可选: GLM-4.6, GLM-4.5-air
    )

    # 创建工作流 - 使用流程控制参数
    workflow = MultiAgentWorkflow(
        project_name="Todo App (Third Party LLM)",
        llm_client=llm,
        output_dir="./output/todo_app_third_party",
        max_iterations=2,
        # 流程控制选项:
        enable_testing=True,        # 启用测试流程
        enable_bug_fix=True,        # 启用Bug修复
        enable_evaluation=True,     # 启用质量评估
        generate_readme=True,       # 生成README
        generate_design_doc=True    # 生成设计文档
        # 如果要快速开发跳过测试和评估:
        # enable_testing=False,
        # enable_bug_fix=False,
        # enable_evaluation=False,
    )

    # 运行
    requirement = """
    开发一个极简的待办事项应用：
    1. 使用纯 HTML + JavaScript (无需框架)
    2. 使用 LocalStorage 存储数据
    3. 支持添加、删除、标记完成
    4. 界面简洁美观
    """

    result = workflow.run(requirement)

    print("\n" + "=" * 70)
    print("第三方 LLM Demo 完成!")
    print("=" * 70)

    return result


def demo_quick_mode():
    """
    快速模式演示 - 跳过测试和评估，只生成代码
    """
    print("\n" + "=" * 70)
    print("Demo 快速模式: 跳过测试和评估")
    print("=" * 70)

    from agent_framework import ThirdPartyLLMClient

    llm = ThirdPartyLLMClient(
        api_key="a8a3d92ab83b49c4815f866ea9958434.bfvZfSKB94pMb71a",
        base_url="https://open.bigmodel.cn/api/coding/paas/v4",
        model="GLM-4.7"
    )

    # 快速模式：跳过测试和评估
    workflow = MultiAgentWorkflow(
        project_name="Quick Todo App",
        llm_client=llm,
        output_dir="./output/quick_todo",
        max_iterations=1,
        enable_testing=False,       # 跳过测试
        enable_bug_fix=False,       # 跳过Bug修复
        enable_evaluation=False,    # 跳过评估
        generate_readme=True,       # 仍然生成README
        generate_design_doc=False   # 跳过设计文档
    )

    requirement = """
    开发一个极简的待办事项应用：
    1. 使用纯 HTML + JavaScript (无需框架)
    2. 使用 LocalStorage 存储数据
    3. 支持添加、删除、标记完成
    4. 界面简洁美观
    """

    result = workflow.run(requirement)

    print("\n" + "=" * 70)
    print("快速模式 Demo 完成!")
    print("=" * 70)

    return result


def demo_task_only():
    """
    演示单独使用 TaskManager 和 Agent
    """
    print("\n" + "=" * 70)
    print("Demo 4: 单独使用 TaskManager")
    print("=" * 70)

    from agent_framework import TaskManager, Task, TaskStatus

    # 创建任务管理器
    tm = TaskManager()

    # 添加任务
    tm.add_task(Task(
        id="TASK-001",
        title="设计数据库",
        description="设计用户和订单表",
        task_type="backend",
        status=TaskStatus.READY
    ))

    tm.add_task(Task(
        id="TASK-002",
        title="实现登录API",
        description="实现JWT登录",
        task_type="backend",
        dependencies=["TASK-001"]
    ))

    tm.add_task(Task(
        id="TASK-003",
        title="实现前端登录页",
        description="React登录页面",
        task_type="frontend",
        dependencies=["TASK-002"]
    ))

    # 计算执行计划
    plan = tm.calculate_execution_plan()
    print("\n执行计划（拓扑排序）:")
    for i, layer in enumerate(plan, 1):
        print(f"  层 {i}: {layer}")

    # 获取进度
    progress = tm.get_progress()
    print(f"\n当前进度:")
    print(f"  总任务: {progress['total']}")
    print(f"  已完成: {progress['completed']}")
    print(f"  就绪: {progress['ready']}")
    print(f"  阻塞: {progress['blocked']}")

    return tm


def main():
    """主入口"""
    print("""
╔══════════════════════════════════════════════════════════════════════╗
║         Multi-Agent Software Development Framework Demo              ║
║                    多智能体软件开发框架演示                          ║
╚══════════════════════════════════════════════════════════════════════╝

基于 Cursor "Scaling Agents" 架构：
- Planner-Agent: 需求分析 → 架构设计 → 任务拆分
- Worker-Agents: 并行开发（前后端分离，契约先行）
- Judge-Agent: 质量评估 → 裁决（通过/修改/重做）
""")

    # 运行 Mock Demo（测试框架）
    # demo_with_mock()

    # 运行单独组件 Demo
    # demo_task_only()

    # 运行第三方 LLM Demo（如果配置了本地 Ollama）
    demo_with_third_party_llm()

    # 如果有 API Key，运行真实 Demo
    # demo_with_openai()

    print("\n" + "=" * 70)
    print("所有 Demo 完成!")
    print("=" * 70)
    print("""
使用说明:

1. 使用 Mock LLM（无需 API Key，测试框架逻辑）:
   python demo.py

2. 使用 OpenAI API（需要 API Key）:
   export OPENAI_API_KEY='your-key'
   # 然后取消 demo_with_openai() 的注释

3. 使用第三方 LLM（DeepSeek/SiliconFlow/vLLM/Ollama）:

   from agent_framework import ThirdPartyLLMClient

   # DeepSeek
   llm = ThirdPartyLLMClient(
       api_key="sk-your-key",
       base_url="https://api.deepseek.com/v1",
       model="deepseek-chat"
   )

   # SiliconFlow
   llm = ThirdPartyLLMClient(
       api_key="sk-your-key",
       base_url="https://api.siliconflow.cn/v1",
       model="deepseek-ai/deepseek-v2"
   )

   # 本地 Ollama
   llm = ThirdPartyLLMClient(
       base_url="http://localhost:11434/v1",
       model="llama3.1"
   )

4. Bug 修复流程:

   框架自动处理:
   - 测试失败 -> 自动创建 Bug -> 分配修复任务 -> 验证
   - 任务执行失败 -> 自动创建 Bug -> 分配修复任务

   手动创建 Bug:
   from agent_framework import BugTracker, BugStatus

   bug_tracker = BugTracker(task_manager)
   bug = bug_tracker.create_bug(
       title="登录失败",
       description="输入正确密码后无法登录",
       discovered_by="tester-01",
       severity="high"
   )
   fix_task = bug_tracker.triage_bug(bug.id, assigned_to="backend-01")
""")


if __name__ == "__main__":
    main()
