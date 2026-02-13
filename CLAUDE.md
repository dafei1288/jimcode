# CLAUDE.md

本文件为 Claude Code (claude.ai/code) 提供在本仓库中工作的指导。

## 项目概述

这是一个**多智能体软件开发框架**（Multi-Agent Software Development Framework），基于 Cursor 的 "Scaling Agents" 架构。它编排多个 LLM 智能体，自动化完成从需求到生产就绪代码的完整软件开发生命周期。

### 文件结构

```
agent_framework/        # 框架核心代码
├── core/              # 核心组件
│   ├── agent.py       # Agent 基类
│   ├── llm_client.py  # LLM 客户端
│   ├── task_manager.py # 任务管理
│   └── tools.py       # 工具集
├── agents/            # 智能体实现
│   ├── planner.py     # 架构师
│   ├── developer.py   # 开发者
│   └── judge.py       # 评审员
└── workflow.py        # 工作流编排

templates/             # Web UI 模板
static/                # Web UI 静态文件
web_ui.py             # Web 界面入口
demo.py               # 命令行演示
task_storage.py       # 任务持久化存储
requirements.txt      # Python 依赖
data/                 # 数据目录（SQLite 数据库）
```

## 架构

该框架实现了 3 智能体编排模式：

1. **Planner 智能体** (`agent_framework/agents/planner.py`)：架构设计和任务分解
2. **Developer 智能体** (`agent_framework/agents/developer.py`)：后端/前端/测试任务的代码生成
3. **Judge 智能体** (`agent_framework/agents/judge.py`)：代码审查和质量评估

### 核心组件

- **Workflow** (`agent_framework/workflow.py`)：`MultiAgentWorkflow` 编排整个开发流程
- **Task Manager** (`agent_framework/core/task_manager.py`)：处理任务依赖、执行计划和 Bug 跟踪
- **LLM Clients** (`agent_framework/core/llm_client.py`)：支持 OpenAI、Anthropic、第三方（DeepSeek、SiliconFlow、Ollama）和 Mock 客户端
- **Tools** (`agent_framework/core/tools.py`)：文件操作、命令执行和代码检查

### 工作流程

1. Planner 分析需求 → 生成带依赖关系的任务树
2. Developer 智能体并行执行任务（遵守依赖关系）
3. Judge 评估产出 → 决定通过/修改/拒绝
4. 迭代直到完成或达到最大迭代次数

## 运行框架

### Web UI 界面（推荐）

```bash
# 安装依赖（首次运行）
pip install -r requirements.txt

# 启动 Web 服务
python web_ui.py

# 访问 http://localhost:9215
```

Web UI 功能：
- **项目配置**：填写项目需求和配置参数
- **LLM 选择**：支持 Mock/OpenAI/Anthropic/第三方 LLM
- **实时监控**：
  - 任务进度条和百分比
  - 运行时间计时器
  - Token 消耗统计（Prompt/Completion/Total）
  - 各阶段耗时详情
- **执行日志**：实时显示智能体输出
- **任务历史**：持久化存储所有任务，支持恢复/重试

界面布局：
- 左侧：项目配置表单
- 右侧：执行监控面板（进度、时间、Token）
- 底部：执行日志 + 任务历史

### 任务持久化与恢复

任务数据保存在 SQLite 数据库（`./data/tasks.db`），支持以下场景：

1. **服务重启恢复**：启动时自动检查未完成任务，标记为可恢复状态
2. **出错重试**：失败的任务可点击"恢复/重试"按钮重新执行
3. **任务历史**：查看所有历史任务，包括状态、进度、错误信息

API 端点：
- `GET /api/tasks` - 获取任务列表
- `GET /api/tasks/{id}` - 获取任务详情
- `POST /api/tasks/{id}/resume` - 恢复/重试任务
- `DELETE /api/tasks/{id}` - 删除任务记录
- `GET /api/statistics` - 获取任务统计

### 演示脚本

```bash
# 使用 Mock LLM 运行（无需 API 密钥，用于测试框架逻辑）
python demo.py

# 使用 OpenAI API 运行（需要 OPENAI_API_KEY 环境变量）
export OPENAI_API_KEY='your-key'
# 取消 demo.py 中 demo_with_openai() 的注释
python demo.py

# 使用第三方 LLM 运行（DeepSeek、SiliconFlow、Ollama、GLM-4.7）
# 在 demo_with_third_party_llm() 函数中配置
python demo.py
```

### 编程方式使用框架

```python
from agent_framework import MultiAgentWorkflow, ThirdPartyLLMClient

llm = ThirdPartyLLMClient(
    api_key="your-key",
    base_url="https://api.deepseek.com/v1",
    model="deepseek-chat"
)

workflow = MultiAgentWorkflow(
    project_name="My App",
    llm_client=llm,
    output_dir="./output/my_app",
    max_iterations=3,
    enable_testing=True,       # 启用测试执行
    enable_bug_fix=True,       # 启用自动 Bug 修复
    enable_evaluation=True,    # 启用质量评估
    generate_readme=True,      # 生成 README.md
    generate_design_doc=True   # 生成 DESIGN.md
)

result = workflow.run("使用 React 和 FastAPI 构建一个待办事项应用")
```

## 输出结构

生成的项目位于 `output/<project_name>/` 目录下，包含：
- 完整的源代码（按功能/层级组织）
- 构建配置文件（package.json、tsconfig.json 等）
- 测试文件和示例测试
- 文档（README.md、DESIGN.md、architecture.md）

## 关键配置

### 流程控制选项

创建 `MultiAgentWorkflow` 时，以下标志控制流水线：

- `enable_testing`：代码生成后运行测试
- `enable_bug_fix`：根据测试失败自动创建和修复 Bug
- `enable_evaluation`：运行 Judge 智能体进行质量评估
- `generate_readme`：生成项目 README
- `generate_design_doc`：生成设计文档

快速开发模式（跳过测试/评估）：

```python
workflow = MultiAgentWorkflow(
    project_name="Quick App",
    llm_client=llm,
    output_dir="./output/quick_app",
    max_iterations=1,
    enable_testing=False,
    enable_bug_fix=False,
    enable_evaluation=False,
    generate_readme=True,
    generate_design_doc=False
)
```

## 任务类型

框架支持以下任务类型：
- `backend`：Python/FastAPI 或 Node.js/Express 开发
- `frontend`：React + TypeScript + TailwindCSS 开发
- `test`：单元测试和集成测试
- `devops`：部署配置
- `design`：API 契约和文档

## 智能体系统提示词

每个智能体在其 respective 文件中定义了特定的系统提示词：
- Planner：`PLANNER_SYSTEM_PROMPT` 位于 `agents/planner.py`
- 后端开发：`BACKEND_DEV_PROMPT` 位于 `agents/developer.py`
- 前端开发：`FRONTEND_DEV_PROMPT` 位于 `agents/developer.py`
- Judge：`JUDGE_SYSTEM_PROMPT` 位于 `agents/judge.py`

修改这些提示词可以改变智能体行为和编码标准。
