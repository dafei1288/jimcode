# 专家目录与模型目录解耦设计（硬切换版）

- 日期：2026-02-13
- 状态：已确认（方案 A）
- 目标：全局默认 + 项目覆盖，YAML 单文件目录，专家拟人化，专家与 LLM 完全解耦
- 迁移策略：**硬切换，不兼容旧项目字段**

---

## 1. 设计目标

1. 专家信息从“ID 选择器”升级为“可展示的人物卡片”（姓名、性格、擅长、工作风格、头像）。
2. LLM 配置与专家配置完全分离；专家通过 `llm_profile_id` 绑定模型模板。
3. 引入目录文件复用机制：全局默认 + 项目覆盖，避免每次重复手工输入。
4. 项目运行仅依赖新目录结构，不再维护旧配置路径。

## 2. 目录文件与加载顺序

### 2.1 存储位置

- 全局目录：`~/.agents/catalog/catalog.yaml`
- 项目目录：`./config/catalog/catalog.yaml`

### 2.2 加载流程

1. 读取全局目录（若不存在则自动生成模板）。
2. 读取项目目录（可选）。
3. 按规则合并得到 `effective_catalog`。

## 3. 合并与覆盖规则（项目优先）

- `llm_profiles`：按 profile id 合并；同名直接由项目覆盖全局。
- `experts`：按 expert id 合并；同名直接由项目覆盖全局。
- `routes`：按 role 合并；项目若提供该 role，整条覆盖。
- `budget_policy`：项目整体覆盖；缺失时继承全局。

## 4. YAML Schema（核心）

```yaml
version: 1

llm_profiles:
  claude_reasoner:
    llm_type: anthropic
    model: claude-3-5-sonnet-20241022
    temperature: 0.2
    max_tokens: 4096

  ollama_qwen_coder:
    llm_type: third_party
    base_url: http://localhost:11434/v1
    api_key: ollama
    model: qwen2.5-coder:14b
    temperature: 0.1
    max_tokens: 4096

experts:
  frontend_zoe:
    name: Zoe
    avatar: /static/avatars/zoe.png
    role: frontend
    personality: 注重体验、沟通友好
    specialties: [react, vite, typescript, ux]
    working_style: 先信息架构后组件拆分
    persona_prompt: 你是前端专家 Zoe...
    llm_profile_id: claude_reasoner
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

## 5. 专家职责覆盖范围

每个职责至少 1-2 人，目录中提供主备候选：

- `project_lead`
- `solution_architect`
- `backend`
- `frontend`
- `test`
- `devops`
- `audit_governor`
- `quality_judge`

## 6. 校验与容错

### 6.1 启动校验

- `routes.*.primary/backup` 必须指向存在的 expert id。
- `experts.*.llm_profile_id` 必须指向存在的 llm profile id。
- 专家必填字段：
  - `name`
  - `role`
  - `personality`
  - `specialties`
  - `working_style`
  - `persona_prompt`
  - `llm_profile_id`
- `avatar` 为可选字段：允许 URL 或 `/static/...` 路径。

### 6.2 运行时容错

- primary 失败切 backup；backup 失败回退内置最小默认专家。
- profile 不可用时可执行降级策略（Audit Governor）。
- avatar 无效时前端回退默认头像。

## 7. API 与 UI 解耦

### 7.1 API 分层

- `GET /api/catalog/effective?project_id=...`
- `GET/PUT /api/catalog/global`
- `GET/PUT /api/projects/{project_id}/catalog`

保留兼容入口（短期）：

- `PUT /api/projects/{project_id}/experts`
- `PUT /api/projects/{project_id}/budget-policy`

### 7.2 UI 分离

- LLM Profiles：管理模型模板
- Experts：管理人物信息与 `llm_profile_id`
- Project Routing：管理主备路由与预算

> 结论：人员配置不再放在 LLM 设置页内。

## 8. 硬切换策略

- 运行路径仅使用 `catalog.yaml` 新规范。
- 旧字段（历史 `expert_selection` 直存结构等）不再作为主路径读取。
- 无目录文件时自动写入模板，确保系统可启动。

## 9. 测试策略

1. 单元测试
   - 目录加载、合并、校验
   - 专家 -> profile 解析
   - 路由主备回退
2. API 测试
   - 全局目录读写
   - 项目目录读写
   - effective 目录结构
3. UI 合同测试
   - 页面字段包含 `avatar`、`llm_profile_id`、角色路由
4. 端到端
   - `full_test.py`
   - `test_project_page.py`

## 10. 预期收益

- 可复用：全局目录一次配置，多项目复用。
- 可展示：专家卡片具备人格和头像，业务可读性提升。
- 可治理：模型与人员解耦，策略切换更加清晰。
- 可维护：统一 schema 与合并规则，降低配置碎片化。
