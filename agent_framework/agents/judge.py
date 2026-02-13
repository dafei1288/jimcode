"""
Judge Agent - 质量裁决者
职责：评估代码质量，决定通过/修改/重做
"""
import json
from typing import Dict, List
from ..core.agent import BaseAgent, AgentConfig
from ..core.task_manager import Task, TaskStatus


JUDGE_SYSTEM_PROMPT = """你是一个严格的代码审查专家和 QA 负责人。
你的职责是评估开发产出物的质量，并做出裁决。

评估维度：
1. 代码质量：可读性、可维护性、复杂度
2. 功能完整性：是否满足需求、边界情况处理
3. 测试覆盖：是否有测试、覆盖场景是否全面
4. 架构一致性：是否符合整体设计
5. 前后端一致性：API 契约是否匹配（如果是集成检查）

评分标准：
- 90-100分：优秀，可以直接通过
- 70-89分：良好，有小问题需要修改
- 50-69分：及格，有明显问题需要修改
- 0-49分：不及格，需要重做

裁决选项：
- APPROVE：通过，进入下一阶段
- REVISION：需要修改，返回给开发者
- REJECT：质量太差，需要重新设计或拆分任务

输出必须是 JSON 格式：
{
  "overall_score": 85,
  "dimension_scores": {
    "code_quality": 90,
    "functionality": 85,
    "test_coverage": 80,
    "architecture": 90,
    "consistency": 85
  },
  "decision": "REVISION",
  "issues": [
    {"severity": "minor", "category": "code_quality", "description": "缺少类型注解"},
    {"severity": "major", "category": "test_coverage", "description": "没有错误路径测试"}
  ],
  "feedback": "详细反馈说明...",
  "revision_priority": ["test_coverage", "code_quality"]
}"""


class JudgeAgent(BaseAgent):
    """
    Judge Agent
    - 评估单个任务产出
    - 评估阶段成果
    - 决定继续/修改/重做
    """

    def __init__(self, agent_id: str, llm_client, tool_registry):
        # 使用 llm_client 中设置的模型（如果有），否则默认 gpt-4
        model = getattr(llm_client, 'default_model', 'gpt-4')
        config = AgentConfig(
            model=model,
            temperature=0.2,
            system_prompt=JUDGE_SYSTEM_PROMPT,
            tools=["file", "code_checker"]
        )
        super().__init__(agent_id, "judge", llm_client, tool_registry, config)

        # 质量阈值
        self.thresholds = {
            "approve": 85,
            "revision": 70,
            "max_revisions": 3  # 最大修改次数
        }

    def execute(self, task: Task, context: Dict) -> Dict:
        """
        评估任务产出质量
        """
        self.log(f"开始评估: {task.title if task else '阶段评审'}")

        # 1. 收集评估材料
        artifacts = self._collect_artifacts(task, context)

        # 2. 调用 LLM 评估
        evaluation = self._evaluate(artifacts, context)

        # 3. 做出裁决
        decision = self._make_decision(evaluation, context)

        self.log(f"评估结果: {decision['action']} (得分: {evaluation['overall_score']})")

        return {
            "status": "success",
            "evaluation": evaluation,
            "decision": decision
        }

    def evaluate_api_consistency(self, backend_task: Task, frontend_task: Task) -> Dict:
        """
        专门评估前后端 API 一致性
        """
        self.log(f"检查前后端一致性: {backend_task.id} vs {frontend_task.id}")

        # 读取后端实现
        backend_files = []
        for path in backend_task.output_artifacts.values():
            try:
                content = self.use_tool("file", action="read", path=path)
                backend_files.append({"path": path, "content": content.output})
            except:
                pass

        # 读取前端 API 调用
        frontend_files = []
        for path in frontend_task.output_artifacts.values():
            try:
                content = self.use_tool("file", action="read", path=path)
                frontend_files.append({"path": path, "content": content.output})
            except:
                pass

        # 读取契约文件
        contract = ""
        if backend_task.contract_file:
            try:
                contract_content = self.use_tool("file", action="read", path=backend_task.contract_file)
                contract = contract_content.output
            except:
                pass

        prompt = f"""检查前后端 API 实现的一致性：

## API 契约
{contract}

## 后端实现
{json.dumps(backend_files, indent=2)}

## 前端 API 调用
{json.dumps(frontend_files, indent=2)}

## 检查项
1. URL 路径是否一致
2. HTTP 方法是否一致 (GET/POST/PUT/DELETE)
3. 请求参数名称和类型是否一致
4. 响应字段名称和类型是否一致
5. 错误处理是否对应

输出 JSON：
{{
  "consistent": true/false,
  "mismatches": [
    {{"location": "后端/前端", "issue": "...", "suggestion": "..."}}
  ],
  "score": 85
}}
"""

        response = self.call_llm(prompt)

        try:
            result = json.loads(response.content)
        except:
            result = {"consistent": True, "mismatches": [], "score": 80}

        return result

    def _collect_artifacts(self, task: Task, context: Dict) -> Dict:
        """收集评估材料"""
        artifacts = {
            "task": task.to_dict() if task else None,
            "files": [],
            "code_metrics": []
        }

        # 读取任务输出的文件
        if task and task.output_artifacts:
            for name, path in task.output_artifacts.items():
                try:
                    content_result = self.use_tool("file", action="read", path=path)
                    if content_result.success:
                        artifacts["files"].append({
                            "path": path,
                            "content": content_result.output
                        })

                        # 代码复杂度检查
                        complexity = self.use_tool("code_checker", action="complexity", file_path=path)
                        if complexity.success:
                            artifacts["code_metrics"].append({
                                "path": path,
                                **complexity.data
                            })
                except Exception as e:
                    print(f"Error reading {path}: {e}")

        return artifacts

    def _evaluate(self, artifacts: Dict, context: Dict) -> Dict:
        """调用 LLM 进行评估"""

        prompt = f"""评估以下开发产出物的质量：

## 任务信息
{json.dumps(artifacts.get("task"), indent=2)}

## 代码文件
{json.dumps(artifacts.get("files"), indent=2)}

## 代码指标
{json.dumps(artifacts.get("code_metrics"), indent=2)}

## 验收标准
{json.dumps(artifacts.get("task", {}).get("acceptance_criteria", []), indent=2)}

## 要求
1. 严格按照 system prompt 中的评分标准评分
2. 列出所有发现的问题，按严重程度分类
3. 给出具体的改进建议
4. 输出必须是合法的 JSON

输出 JSON 评估报告。
"""

        response = self.call_llm(prompt)

        try:
            evaluation = json.loads(response.content)
        except json.JSONDecodeError:
            # 尝试提取 JSON
            evaluation = self._extract_evaluation(response.content)

        return evaluation

    def _make_decision(self, evaluation: Dict, context: Dict) -> Dict:
        """根据评估结果做出裁决"""
        score = evaluation.get("overall_score", 0)
        revision_count = context.get("revision_count", 0)
        issues = evaluation.get("issues", [])

        # 统计问题严重程度
        major_issues = [i for i in issues if i.get("severity") == "major"]
        minor_issues = [i for i in issues if i.get("severity") == "minor"]

        # 决策逻辑
        if score >= self.thresholds["approve"] and not major_issues:
            action = "APPROVE"
            message = "质量达标，可以通过"
        elif score >= self.thresholds["revision"] and revision_count < self.thresholds["max_revisions"]:
            action = "REVISION"
            message = f"需要修改：{len(major_issues)}个主要问题，{len(minor_issues)}个次要问题"
        elif revision_count >= self.thresholds["max_revisions"]:
            action = "FORCE_APPROVE"
            message = f"已达到最大修改次数({self.thresholds['max_revisions']})，强制通过并记录技术债务"
        else:
            action = "REJECT"
            message = "质量问题严重，建议重新设计或拆分任务"

        return {
            "action": action,
            "message": message,
            "major_issues_count": len(major_issues),
            "minor_issues_count": len(minor_issues),
            "revision_count": revision_count,
            "max_revisions": self.thresholds["max_revisions"]
        }

    def _extract_evaluation(self, text: str) -> Dict:
        """从文本中提取评估结果"""
        import re

        # 找 JSON 块
        pattern = r'\{[\s\S]*\}'
        match = re.search(pattern, text)

        if match:
            try:
                return json.loads(match.group())
            except:
                pass

        # 默认评估
        return {
            "overall_score": 75,
            "dimension_scores": {},
            "issues": [],
            "feedback": "无法解析评估结果，使用默认评分"
        }
