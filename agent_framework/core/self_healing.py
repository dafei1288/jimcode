"""
Agent 自我修复系统

解决 Agent 修改代码总是不成功的问题：
1. 修改后自动验证
2. 执行测试
3. 失败后分析原因
4. 迭代修复直到成功
"""
import os
import re
import subprocess
import asyncio
from typing import Dict, List, Optional, Callable, Tuple
from dataclasses import dataclass
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class FixResult(Enum):
    """修复结果"""
    SUCCESS = "success"
    FAILED = "failed"
    MAX_RETRIES = "max_retries"


@dataclass
class VerificationResult:
    """验证结果"""
    success: bool
    errors: List[str]
    warnings: List[str]
    details: Dict


class CodeVerifier:
    """
    代码验证器 - 检查修改是否正确
    """

    def __init__(self, project_path: str):
        self.project_path = project_path

    def verify_port_consistency(self) -> VerificationResult:
        """验证端口配置一致性"""
        errors = []
        warnings = []
        details = {}

        # 检查 Python 文件中的端口配置
        for py_file in ["main.py", "app.py", "server.py"]:
            py_path = os.path.join(self.project_path, py_file)
            if not os.path.exists(py_path):
                continue

            with open(py_path, 'r', encoding='utf-8') as f:
                content = f.read()

            # 提取代码中的端口配置
            code_ports = re.findall(r'port\s*=\s*(\d+)', content)
            code_ports += re.findall(r'listen\s*\(\s*(\d+)', content)

            # 提取 uvicorn 端口
            uvicorn_ports = re.findall(r'uvicorn.*--port\s+(\d+)', content)
            code_ports.extend(uvicorn_ports)

            # 检查 Dockerfile
            dockerfile_path = os.path.join(self.project_path, "Dockerfile")
            if os.path.exists(dockerfile_path):
                with open(dockerfile_path, 'r') as f:
                    dockerfile = f.read()

                expose_ports = re.findall(r'EXPOSE\s+(\d+)', dockerfile)
                cmd_ports = re.findall(r'--port\s+(\d+)', dockerfile)

                details[f"{py_file}_code_ports"] = code_ports
                details[f"{py_file}_dockerfile_expose"] = expose_ports
                details[f"{py_file}_dockerfile_cmd"] = cmd_ports

                # 验证一致性
                if code_ports and expose_ports:
                    for code_port in code_ports:
                        if str(code_port) not in expose_ports:
                            errors.append(f"端口不一致: {py_file} 使用端口 {code_port}，但 Dockerfile EXPOSE {expose_ports}")

                if cmd_ports and expose_ports:
                    for cmd_port in cmd_ports:
                        if cmd_port not in expose_ports:
                            errors.append(f"端口不一致: Dockerfile CMD 使用端口 {cmd_port}，但 EXPOSE {expose_ports}")

        return VerificationResult(
            success=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            details=details
        )

    def verify_syntax(self) -> VerificationResult:
        """验证代码语法"""
        errors = []
        warnings = []

        # 检查 Python 文件语法
        for py_file in ["main.py", "app.py", "server.py"]:
            py_path = os.path.join(self.project_path, py_file)
            if not os.path.exists(py_path):
                continue

            try:
                result = subprocess.run(
                    ["python", "-m", "py_compile", py_path],
                    capture_output=True,
                    text=True,
                    timeout=10
                )
                if result.returncode != 0:
                    errors.append(f"{py_file} 语法错误: {result.stderr}")
            except Exception as e:
                warnings.append(f"无法验证 {py_file} 语法: {e}")

        # 检查 Node.js 文件语法
        for js_file in ["server.js", "app.js", "index.js"]:
            js_path = os.path.join(self.project_path, js_file)
            if not os.path.exists(js_path):
                continue

            try:
                result = subprocess.run(
                    ["node", "--check", js_path],
                    capture_output=True,
                    text=True,
                    timeout=10
                )
                if result.returncode != 0:
                    errors.append(f"{js_file} 语法错误: {result.stderr}")
            except Exception as e:
                warnings.append(f"无法验证 {js_file} 语法: {e}")

        return VerificationResult(
            success=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            details={}
        )

    def verify_dockerfile(self) -> VerificationResult:
        """验证 Dockerfile 配置"""
        errors = []
        warnings = []
        details = {}

        dockerfile_path = os.path.join(self.project_path, "Dockerfile")
        if not os.path.exists(dockerfile_path):
            errors.append("Dockerfile 不存在")
            return VerificationResult(False, errors, warnings, details)

        with open(dockerfile_path, 'r') as f:
            content = f.read()

        # 检查必要的指令
        if not re.search(r'FROM\s+\S+', content):
            errors.append("Dockerfile 缺少 FROM 指令")

        if not re.search(r'EXPOSE\s+\d+', content):
            errors.append("Dockerfile 缺少 EXPOSE 指令")

        if not re.search(r'CMD\s+\[?', content):
            warnings.append("Dockerfile 缺少 CMD 指令")

        # 检查依赖文件
        if 'COPY requirements.txt' in content:
            req_path = os.path.join(self.project_path, "requirements.txt")
            if not os.path.exists(req_path):
                errors.append("Dockerfile 引用 requirements.txt 但文件不存在")

        if 'COPY package.json' in content:
            pkg_path = os.path.join(self.project_path, "package.json")
            if not os.path.exists(pkg_path):
                errors.append("Dockerfile 引用 package.json 但文件不存在")

        # 检查端口一致性
        expose_match = re.search(r'EXPOSE\s+(\d+)', content)
        cmd_match = re.search(r'--port\s+(\d+)', content)

        if expose_match and cmd_match:
            expose_port = expose_match.group(1)
            cmd_port = cmd_match.group(1)
            if expose_port != cmd_port:
                errors.append(f"Dockerfile 端口不一致: EXPOSE {expose_port} 但 CMD 使用 --port {cmd_port}")

        details["has_from"] = bool(re.search(r'FROM\s+\S+', content))
        details["has_expose"] = bool(expose_match)
        details["has_cmd"] = bool(re.search(r'CMD\s+\[?', content))

        return VerificationResult(
            success=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            details=details
        )

    def verify_all(self) -> Tuple[bool, List[str]]:
        """运行所有验证"""
        all_errors = []

        # 语法验证
        syntax_result = self.verify_syntax()
        all_errors.extend(syntax_result.errors)

        # 端口一致性验证
        port_result = self.verify_port_consistency()
        all_errors.extend(port_result.errors)

        # Dockerfile 验证
        docker_result = self.verify_dockerfile()
        all_errors.extend(docker_result.errors)

        return len(all_errors) == 0, all_errors


class SelfHealingAgent:
    """
    自我修复 Agent

    工作流程：
    1. Agent 修改代码
    2. 验证器检查修改
    3. 如果失败，分析原因
    4. 反馈给 Agent 重新修复
    5. 重复直到成功或达到最大重试次数
    """

    def __init__(
        self,
        llm_client,
        project_path: str,
        max_retries: int = 3,
        on_progress: Optional[Callable] = None
    ):
        self.llm_client = llm_client
        self.project_path = project_path
        self.max_retries = max_retries
        self.on_progress = on_progress
        self.verifier = CodeVerifier(project_path)

    def _report_progress(self, message: str):
        """报告进度"""
        if self.on_progress:
            self.on_progress(message)
        logger.info(f"SelfHealing: {message}")

    async def fix_with_verification(
        self,
        problem: str,
        context: str = ""
    ) -> FixResult:
        """
        带验证的修复流程

        Args:
            problem: 问题描述（错误日志、需求等）
            context: 额外上下文信息

        Returns:
            FixResult: 修复结果
        """
        from .llm_client import Message

        for attempt in range(1, self.max_retries + 1):
            self._report_progress(f"修复尝试 {attempt}/{self.max_retries}")

            # 第一步：让 Agent 修复
            fix_prompt = self._build_fix_prompt(problem, context, attempt)
            response = self.llm_client.chat([
                Message(role="user", content=fix_prompt)
            ])

            # 第二步：应用修复
            modified_files = self._apply_fix(response.content)

            if not modified_files:
                self._report_progress(f"警告：Agent 没有修改任何文件")
                continue

            self._report_progress(f"Agent 修改了 {len(modified_files)} 个文件")

            # 第三步：验证修复
            self._report_progress("验证修复结果...")
            is_valid, errors = self.verifier.verify_all()

            if is_valid:
                self._report_progress("✅ 修复成功！所有验证通过")
                return FixResult.SUCCESS
            else:
                self._report_progress(f"❌ 验证失败: {errors[:3]}")
                # 将验证错误作为新的问题描述
                problem = f"""
上一次修复尝试失败，验证发现以下问题：
{chr(10).join(errors[:5])}

原始问题：
{problem}

请分析这些验证错误并重新修复。
"""

        self._report_progress(f"❌ 达到最大重试次数 ({self.max_retries})，修复失败")
        return FixResult.MAX_RETRIES

    def _build_fix_prompt(self, problem: str, context: str, attempt: int) -> str:
        """构建修复提示词"""
        if attempt == 1:
            return f"""你是代码修复专家。请根据问题描述修复代码。

## 问题描述
{problem}

## 上下文
{context}

## 重要约束（修复后必须满足）

1. **端口配置必须一致**：
   - Python 项目：代码中 port=12001，Dockerfile 中 EXPOSE 12001，CMD 中 --port 12001
   - Node.js 项目：代码中 PORT=12000 或 listen(12000)，Dockerfile 中 EXPOSE 12000

2. **依赖必须完整**：
   - 所有 import 的模块必须在 requirements.txt 或 package.json 中声明
   - 不要使用需要额外配置的依赖（数据库、Redis 等）

3. **Dockerfile 必须完整**：
   - 包含 FROM、EXPOSE、CMD 指令
   - COPY 的依赖文件必须存在

4. **代码语法必须正确**：
   - Python 代码能通过 py_compile 检查
   - JavaScript 代码能通过 node --check 检查

## 输出格式
对于每个修改的文件，使用以下格式：
```
### 文件路径：文件路径

```语言
修改后的完整代码
```
```

请开始修复：
"""
        else:
            return problem  # 重试时使用带有验证错误的问题描述

    def _apply_fix(self, llm_response: str) -> List[str]:
        """应用 Agent 的修复"""
        modified_files = []

        # 解析文件修改
        pattern = r'### 文件路径[：:]\s*(\S+)\s*```(\w*)\n([\s\S]*?)```'
        matches = re.findall(pattern, llm_response)

        if not matches:
            # 尝试另一种格式
            pattern = r'```(\w+)?\s*# (.+?)\n([\s\S]*?)```'
            matches = re.findall(pattern, llm_response)

        for file_path, lang, code in matches:
            full_path = os.path.join(self.project_path, file_path)

            try:
                # 确保目录存在
                os.makedirs(os.path.dirname(full_path), exist_ok=True)

                # 写入修改后的文件
                with open(full_path, 'w', encoding='utf-8') as f:
                    f.write(code.strip())

                modified_files.append(file_path)
                logger.info(f"已修改文件: {file_path}")
            except Exception as e:
                logger.error(f"修改文件失败 {file_path}: {e}")

        return modified_files
