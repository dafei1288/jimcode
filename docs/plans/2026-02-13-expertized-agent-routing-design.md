# 专家化智能体编排设计文档（项目级主备 + 负责人 + 审计）

- 日期: 2026-02-13
- 状态: 已确认
- 适用范围: `project_agents` 当前工程

## 1. 背景与问题

当前系统在智能体编排上以固定角色和硬编码映射为主，存在以下问题：

1. 无法以“专家”维度配置执行能力（例如 React 专家、Java 专家）。
2. 端口、路径、Docker 等公共资源调度分散，冲突时恢复成本高。
3. 修改场景常被迫走全流程规划，导致简单 bug 修复效率低。
4. 缺少成本治理，LLM token 消耗不可控。

## 2. 设计目标

1. 系统内置专家库，项目按需选择专家。
2. 每个角色支持主备专家（primary/backup）。
3. 新增项目负责人（Project Lead），统一调度与资源治理。
4. 新增审计专家（Audit Governor），治理 token 成本并可执行策略动作。
5. 修改流程分级：micro_fix / module_change / system_change，避免不必要全流程重规划。
6. 兼容现有 Web UI 配置与工作流，逐步迁移而非推倒重来。

## 3. 关键决策（已确认）

1. 作用域: 项目级专家选择。
2. 角色策略: 每角色主备专家。
3. 专家来源: 内置默认 + UI 覆盖配置。
4. 项目负责人策略: 混合模式（规则兜底 + LLM建议）。
5. 审计策略: 平衡模式（优先告警/降级/切换，再阻断）。

## 4. 目标架构

```text
Web UI
  -> Project Lead (调度 + 资源计划 + 变更分级)
      -> Planner / Developer / Judge (按专家主备路由)
      -> Audit Governor (调用前预算预检 + 调用后成本治理)
  -> Docker Deploy (读取 resource_plan)
```

## 5. 角色与职责

### 5.1 项目负责人（Project Lead）

- 负责任务调度策略与专家路由。
- 负责公共资源规划：端口、路径、Docker/Compose 策略。
- 负责变更分级（micro/module/system）并决定执行路径。
- 负责升级策略（小修复失败后升级为局部/全量规划）。

### 5.2 审计专家（Audit Governor）

- 维护预算上下文（项目/阶段/任务预算）。
- 计算 token 与成本（按模型单价表）。
- 执行动作: warn -> degrade_model -> switch_expert -> block。
- 在关键动作上与 Project Lead 协同，Audit 规则优先于软建议。

### 5.3 业务专家（示例）

- 解决方案架构师：Jacky（SaaS）、Nadia（高并发/分布式）。
- 前端专家：React Expert、Vue Expert。
- 服务端专家：Java Expert、Python Expert。
- 测试与运维专家可逐步纳入主备体系。

## 6. 数据模型设计

## 6.1 ExpertDefinition

```json
{
  "id": "frontend-react-01",
  "name": "React Expert",
  "role": "frontend",
  "specialties": ["react", "vite", "typescript"],
  "persona_prompt": "你是资深 React 工程师...",
  "default_llm": {
    "llm_type": "openai",
    "model": "gpt-4o-mini",
    "temperature": 0.2
  },
  "enabled": true,
  "is_builtin": true
}
```

### 6.2 ProjectExpertSelection

```json
{
  "project_lead": {"primary": "lead-general-01", "backup": "lead-safe-01"},
  "solution_architect": {"primary": "sa-jacky-01", "backup": "sa-nadia-01"},
  "frontend": {"primary": "frontend-react-01", "backup": "frontend-vue-01"},
  "backend": {"primary": "backend-java-01", "backup": "backend-python-01"},
  "audit_governor": {"primary": "audit-balanced-01", "backup": "audit-safe-01"}
}
```

### 6.3 BudgetPolicy（平衡模式）

```json
{
  "mode": "balanced",
  "project_budget_usd": 8.0,
  "phase_budget_usd": 3.0,
  "per_task_budget_usd": 0.8,
  "actions": ["warn", "degrade_model", "switch_expert", "block"]
}
```

### 6.4 ResourcePlan

```json
{
  "frontend": {"service": "frontend", "port": 13000},
  "backend": {"service": "backend", "port": 13001},
  "env": {
    "VITE_API_BASE_URL": "http://backend:13001",
    "API_BASE_URL": "http://backend:13001"
  },
  "docker": {"compose": true}
}
```

## 7. 关键流程

### 7.1 创建项目

1. 用户选择专家主备与预算策略。
2. Project Lead 生成 `resource_plan` 与 `expert_route`。
3. Audit Governor 进行预算预检（预估成本）。
4. Planner/Developer/Judge 依路由执行。
5. 部署层读取 `resource_plan` 生成或修正 Docker/Compose。

### 7.2 修改项目（分级路由）

- `micro_fix`：
  - 条件：小范围、无接口/资源变更。
  - 路径：直接专家修复 + 定向验证，不进全流程 Planner。
- `module_change`：
  - 条件：模块内中等改动，可能涉及接口。
  - 路径：局部规划 + 局部执行。
- `system_change`：
  - 条件：跨模块或资源策略变更。
  - 路径：全流程规划执行。

### 7.3 自动升级与主备切换

- 连续失败触发升级：micro -> module -> system。
- 主专家失败触发备专家切换。
- 切换事件写入日志与 WebSocket 推送。

## 8. 与现有工程的衔接

1. 替换任务分配硬编码，改为基于 `expert_route` 动态路由。
2. 在调用前后接入审计钩子，复用现有 token 上报能力。
3. Web UI 增加专家选择、预算策略、审计状态展示。
4. 保留现有 `llm_type` 兼容入口，逐步迁移到专家级模型配置。

## 9. 错误处理策略

1. 资源冲突（端口占用）:
   - 由 Project Lead 统一重分配并更新 `resource_plan`。
2. 模型不可用/预算超限:
   - Audit 先降级模型，再切备专家，最后阻断。
3. 修改路径判断不准:
   - 自动升级到更高层级路由并记录原因。

## 10. 测试策略

1. 单元测试:
   - 专家路由选择、主备切换、预算策略动作。
2. 集成测试:
   - create 流程专家配置生效。
   - modify 的 micro_fix 不触发全量规划。
3. 回归测试:
   - 端口冲突恢复、前后端 URL 注入、Docker 部署成功。

## 11. 迭代计划（建议）

- 迭代1: 专家库 + 项目级主备配置 + 动态路由。
- 迭代2: Project Lead 资源计划与端口治理。
- 迭代3: Modify 分级路由 + 自动升级。
- 迭代4: Audit Governor 成本治理闭环。
- 迭代5: UI 管理与可观测性完善。

## 12. 兼容性与迁移

- 老项目若无专家配置，自动回退默认专家组合。
- 保留原有配置字段，新增字段增量启用。
- 提供开关按项目灰度启用新路由。

## 13. 实现落地差异（2026-02-13）

### 13.1 已落地模块与接口

- Core 模块已新增并接入：
  - `expert_registry`（角色主备解析 + 默认回退）
  - `policy_engine`（`micro_fix/module_change/system_change` 分类）
  - `project_lead`（主备路由与失败回退）
  - `audit_governor`（预算动作：allow/warn/degrade/switch/block）
- Web API 已新增：
  - `GET /api/expert-catalog`
  - `PUT /api/projects/{project_id}/experts`
  - `PUT /api/projects/{project_id}/budget-policy`
- Modify 路由已接入影响分级：
  - `micro_fix` 直接修改并部署
  - `module_change` 走 `modify_module` 计划
  - `system_change` 走 `modify` 计划
- 部署层已支持读取 `resource_plan.json`（优先宿主端口 + 运行时环境变量注入）。

### 13.2 已确认延后项

- Docker Compose 场景下对 `resource_plan` 的强约束改写（当前仍以 compose 文件为主）。
- 审计策略尚未接入真实模型价格表（当前为可配置单价估算）。
- UI 暂为基础配置面板，尚未提供独立审计态势可视化。

### 13.3 已知限制

- 专家 ID 若在当前运行时未注册实际开发 Agent，会自动回退默认路由。
- `resource_plan` 的 `container_port` 当前仅做解析，不强制改写现有项目启动命令。
