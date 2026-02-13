# 多智能体开发框架（Project Agents）

一个基于 FastAPI + WebSocket 的多智能体软件开发系统，支持从需求到计划、开发、评审、部署的闭环执行。

## 核心特性

- 多角色协作：`project_lead` / `solution_architect` / `backend` / `frontend` / `test` / `devops` / `audit_governor` / `quality_judge`
- 专家拟人化：每位专家支持姓名、头像、性格、擅长方向、工作风格、persona prompt
- LLM 与专家解耦：先定义 `llm_profiles`，再给专家绑定 `llm_profile_id`
- 目录化配置：支持**全局目录 + 项目覆盖目录**，便于复用和按项目定制
- WebSocket 实时反馈：计划生成、执行进度、日志、部署结果实时推送

## 目录结构

```text
agent_framework/
  core/                # 框架核心（LLM 客户端、目录加载、专家路由、策略治理等）
  agents/              # planner/developer/judge 角色实现
  workflow.py          # 多智能体编排入口

web_ui.py              # FastAPI Web UI 服务
task_storage.py        # 任务持久化（SQLite）
templates/             # 前端模板
static/                # 静态资源
config/catalog/        # 项目目录配置模板（catalog.yaml）
output/                # 生成项目产物
```

## Catalog（关键配置模型）

系统以 `catalog` 作为运行时事实来源，结构如下：

```yaml
version: 1
llm_profiles:
  gpt4o_fast:
    llm_type: openai
    model: gpt-4o-mini
    temperature: 0.2
    max_tokens: 4096

experts:
  frontend_zoe:
    name: Zoe
    avatar: /static/avatars/frontend_zoe.png
    role: frontend
    personality: 注重体验、沟通友好
    specialties: [react, vite, typescript, ux]
    working_style: 先信息架构后组件拆分
    persona_prompt: 你是前端专家 Zoe...
    llm_profile_id: gpt4o_fast
    enabled: true

routes:
  frontend:
    primary: frontend_zoe
    backup: frontend_liam

budget_policy:
  mode: balanced
  project_budget_usd: 8.0
  per_task_budget_usd: 0.8
  usd_per_1k_tokens: 0.002
```

### 配置位置与优先级

- 全局目录：`~/.agents/catalog/catalog.yaml`
- 项目目录：`<project_root>/config/catalog/catalog.yaml`
- 合并规则：**project-over-global（同 ID 覆盖）**

## 启动与开发

### 1) 安装依赖

```bash
pip install -r requirements.txt
```

### 2) 启动服务

```bash
python web_ui.py
```

默认地址：`http://localhost:9215`

## 测试

### 单元测试

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

### 烟雾测试（需先启动 `web_ui.py`）

```bash
python full_test.py
python test_project_page.py
```

## 主要 API

### Catalog API

- `GET /api/catalog/effective`
- `GET /api/catalog/global`
- `PUT /api/catalog/global`
- `GET /api/projects/{project_id}/catalog`
- `PUT /api/projects/{project_id}/catalog`
- `GET /api/expert-catalog?project_id=...`

### 项目配置包装 API（兼容前端调用）

- `PUT /api/projects/{project_id}/experts`（写入项目 catalog.routes）
- `PUT /api/projects/{project_id}/budget-policy`（写入项目 catalog.budget_policy）

### 项目与计划

- `GET /api/projects`
- `GET /api/projects/{project_id}`
- `GET /api/projects/{project_id}/plan`
- `POST /api/projects/{project_id}/plan/confirm`
- `POST /api/projects/{project_id}/plan/reject`

## 环境变量

- `OPENAI_API_KEY`
- `ANTHROPIC_API_KEY`
- （如使用第三方兼容 OpenAI 服务）`LLM_API_KEY` / `LLM_BASE_URL`

请勿将密钥写入仓库文件。

## 说明

- 本项目已切换为 catalog 驱动：专家路由与模型绑定以 catalog 为准。
- `output/` 为生成产物目录，不建议作为源码手工维护目录。
