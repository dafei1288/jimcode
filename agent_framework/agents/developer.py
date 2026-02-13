"""
Developer Agent - 动态代码生成（移除硬编码）

使用 Few-Shot Learning 引导 LLM 动态生成代码，而不是使用硬编码模板。
"""
import json
import os
import re
from typing import Dict, List, Optional
from ..core.agent import BaseAgent, AgentConfig
from ..core.task_manager import Task
from ..core.code_generation import (
    DynamicCodeGenerator,
    validate_generated_code,
    FASTAPI_EXAMPLES,
    DOCKERFILE_EXAMPLES,
    REQUIREMENTS_EXAMPLES,
    NETWORKING_RULES,
)


class DynamicDeveloperAgent(BaseAgent):
    """
    动态 Developer Agent

    不再使用硬编码模板，而是：
    1. 使用 Few-Shot 示例引导 LLM
    2. LLM 根据需求动态生成代码
    3. 验证生成的代码质量
    """

    def __init__(self, agent_id: str, specialty: str, llm_client, tool_registry):
        """
        Args:
            specialty: backend | frontend | fullstack | tester | devops
        """
        # 调用父类初始化
        super().__init__(
            agent_id=agent_id,
            role=specialty,
            llm_client=llm_client,
            tool_registry=tool_registry
        )

        self.specialty = specialty
        self.code_generator = DynamicCodeGenerator(llm_client)

        # 根据 specialty 定义默认技术栈
        self.tech_stack_map = {
            "backend": "fastapi",
            "frontend": "react",
            "fullstack": "fastapi",  # 后端默认 FastAPI
        }

    def execute(self, task: Task, context: Dict) -> Dict:
        """
        执行任务 - 实现 BaseAgent 抽象方法

        Args:
            task: 任务对象
            context: 上下文信息（包含 output_dir 等）

        Returns:
            执行结果字典
        """
        output_dir = context.get("output_dir", "./output")
        print(f"[DEBUG] DynamicDeveloperAgent 执行任务: {task.task_type}")

        # 分析项目类型
        project_type = self._analyze_project_type(task)
        target_files = list(task.output_artifacts.values()) if task.output_artifacts else None

        # 使用动态生成器生成代码
        try:
            generated_files = self.code_generator.generate_code(
                requirement=task.description or "",  # Task 使用 description
                project_type=project_type,
                existing_files=None,  # 新建项目
                target_files=target_files
            )

            if not generated_files:
                print("[WARN] LLM 未生成任何文件，回退到手动生成")
                success = self._fallback_generation(task, output_dir, target_files)
                return {"success": success, "files_count": 0}

            if target_files:
                generated_files = self._filter_generated_files(generated_files, target_files)
                if not generated_files:
                    print("[WARN] 生成结果不包含目标文件，回退到手动生成")
                    success = self._fallback_generation(task, output_dir, target_files)
                    return {"success": success, "files_count": 0}

            # 验证生成的代码
            if not target_files:
                is_valid, errors = validate_generated_code(generated_files, project_type)

                if not is_valid:
                    print(f"[WARN] 代码验证失败: {errors}")
                    print("[INFO] 尝试修复...")

                    # 尝试修复
                    generated_files = self._fix_generated_files(generated_files, errors, project_type)

            # 保存文件
            saved_count = 0
            for file_path, content in generated_files.items():
                full_path = os.path.join(output_dir, file_path)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)

                with open(full_path, 'w', encoding='utf-8') as f:
                    f.write(content)

                print(f"[INFO] 生成文件: {file_path}")
                saved_count += 1

            self.log("code_generated", {
                "task_id": task.id,
                "files_count": saved_count,
                "project_type": project_type
            })

            return {
                "success": True,
                "files_generated": saved_count,
                "project_type": project_type
            }

        except Exception as e:
            print(f"[ERROR] 动态生成失败: {e}")
            self.log("error", {"error": str(e)})
            success = self._fallback_generation(task, output_dir, target_files)
            return {"success": success, "files_count": 0}

    def _analyze_project_type(self, task: Task) -> str:
        """分析任务确定项目类型"""
        # Task 使用 description 而不是 requirement
        requirement = (task.description or task.requirement or "").lower()

        # 检查用户明确指定的技术栈
        tech_stack_keywords = {
            "fastapi": "fastapi",
            "flask": "flask",
            "react": "react",
            "vue": "vue",
            "angular": "angular",
            "express": "express",
            "node": "node",
        }

        for keyword, tech in tech_stack_keywords.items():
            if keyword in requirement:
                return tech

        # 根据 specialty 选择默认技术栈
        return self.tech_stack_map.get(self.specialty, "fastapi")

    def _fix_generated_files(
        self,
        files: Dict[str, str],
        errors: List[str],
        project_type: str
    ) -> Dict[str, str]:
        """尝试修复生成的文件"""
        # 检查缺少的关键文件
        fixed_files = files.copy()

        # 缺少 requirements.txt
        if "requirements.txt" not in files and project_type in ["fastapi", "flask", "python"]:
            if project_type == "fastapi":
                fixed_files["requirements.txt"] = """fastapi>=0.104.0
uvicorn[standard]>=0.24.0
pydantic>=2.0.0
"""
            else:
                fixed_files["requirements.txt"] = """Flask>=3.0.0
flask-cors>=4.0.0
"""

        # 缺少 Dockerfile
        if "Dockerfile" not in files:
            # 使用 LLM 生成 Dockerfile
            try:
                dockerfile = self._generate_dockerfile_with_llm(files, project_type)
                fixed_files["Dockerfile"] = dockerfile
            except:
                # 回退到简单 Dockerfile
                fixed_files["Dockerfile"] = self._get_fallback_dockerfile(project_type)

        return fixed_files

    def _generate_dockerfile_with_llm(self, files: Dict[str, str], project_type: str) -> str:
        """使用 LLM 生成 Dockerfile"""
        # 构建提示词
        main_file_content = ""
        for file_path in ["main.py", "app.py", "server.js", "index.js"]:
            if file_path in files:
                main_file_content = files[file_path]
                break

        prompt = f"""## 项目信息

项目类型: {project_type}

主文件内容:
```
{main_file_content[:500]}
```

## Dockerfile 示例

```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 12001

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "12001"]
```

## 任务

请根据项目类型生成对应的 Dockerfile。要求：
1. 使用合适的基础镜像
2. 正确暴露端口
3. 使用正确的启动命令（FastAPI 用 uvicorn，Flask 用 python）
4. 确保在容器内能正常运行

请只返回 Dockerfile 内容，不要其他解释：
"""

        # 使用 Message 对象
        from ..core.llm_client import Message
        response = self.llm.chat([
            Message(role="user", content=prompt)
        ])

        # 提取代码块内容
        match = re.search(r'```(?:dockerfile)?\n([\s\S]*?)```', response.content)
        if match:
            return match.group(1).strip()
        else:
            return response.content.strip()

    def _get_fallback_dockerfile(self, project_type: str) -> str:
        """获取回退 Dockerfile"""
        if project_type in ["fastapi", "python"]:
            return """FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 12001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "12001"]
"""
        elif project_type == "flask":
            return """FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 5000
CMD ["python", "app.py"]
"""
        else:
            return """FROM node:18-alpine
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
EXPOSE 12000
CMD ["npm", "start"]
"""

    def _fallback_generation(self, task: Task, output_dir: str, target_files: Optional[List[str]] = None) -> bool:
        """回退到手动生成"""
        target_section = ""
        if target_files:
            target_list = "\n".join([f"- {path}" for path in target_files])
            target_section = f"""
只允许生成以下文件，不要生成其他文件：
{target_list}
"""

        # 使用简化的提示词直接生成
        prompt = f"""请生成一个完整的项目代码。

需求：{task.description or ""}
类型：{self.specialty}

要求：
1. 生成所有必要文件
2. 包含正确的配置文件（package.json, requirements.txt, Dockerfile 等）
3. 确保代码可以运行
4. Docker 兼容
5. 遵循服务间访问/URL 规范
{target_section}

{NETWORKING_RULES}

输出格式：
```
### 文件：文件路径

```语言
代码
```
```
"""

        try:
            # 使用 Message 对象而不是 plain dict
            from ..core.llm_client import Message
            response = self.llm.chat([
                Message(role="user", content=prompt)
            ])

            # 解析并保存
            return self._parse_and_save(response.content, output_dir, target_files)

        except Exception as e:
            print(f"[ERROR] 回退生成也失败: {e}")
            return False

    def _parse_and_save(self, llm_response: str, output_dir: str, target_files: Optional[List[str]] = None) -> bool:
        """解析 LLM 响应并保存文件"""
        files = self.code_generator._parse_generated_code(llm_response)

        if not files:
            return False
        if target_files:
            files = self._filter_generated_files(files, target_files)
            if not files:
                return False

        for file_path, content in files.items():
            full_path = os.path.join(output_dir, file_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)

            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(content)

            print(f"[INFO] 生成文件: {file_path}")

        return True

    def _filter_generated_files(self, files: Dict[str, str], target_files: List[str]) -> Dict[str, str]:
        """仅保留目标文件"""
        normalized_targets = {os.path.normpath(path): path for path in target_files}
        filtered = {}
        for file_path, content in files.items():
            norm = os.path.normpath(file_path)
            if norm in normalized_targets:
                filtered[normalized_targets[norm]] = content
        missing = [t for t in target_files if os.path.normpath(t) not in filtered]
        if missing:
            print(f"[WARN] 未生成目标文件: {missing}")
        return filtered


# 兼容性：保持原有类名
DeveloperAgent = DynamicDeveloperAgent


# 保留旧的提示词用于参考（不再使用）
BACKEND_DEV_PROMPT = """你是一个专业的后端开发工程师。
使用 Python + FastAPI 或 Flask。

重要：必须生成 Docker 兼容的项目。
FastAPI 项目必须使用 uvicorn 启动。
"""

FRONTEND_DEV_PROMPT = """你是一个专业的前端开发工程师。
使用 React + TypeScript + Vite。

package.json 必须包含 dev, build, preview 脚本。
"""
