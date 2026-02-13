"""
工具系统 - Agent 可调用的能力
"""
import os
import subprocess
from abc import ABC, abstractmethod
from typing import Dict, List, Optional
from dataclasses import dataclass


@dataclass
class ToolResult:
    success: bool
    output: str
    error: Optional[str] = None
    data: Optional[Dict] = None


class BaseTool(ABC):
    """工具基类"""

    name: str = ""
    description: str = ""

    @abstractmethod
    def execute(self, **kwargs) -> ToolResult:
        pass


class FileTool(BaseTool):
    """
    文件操作工具
    Agent 可以读写项目文件
    """

    name = "file"
    description = "读写文件，创建目录"

    def __init__(self, base_path: str = "."):
        self.base_path = os.path.abspath(base_path)
        self._ensure_dir(self.base_path)

    def _ensure_dir(self, path: str):
        """确保目录存在"""
        os.makedirs(path, exist_ok=True)

    def _resolve_path(self, filepath: str) -> str:
        """解析路径，确保在 base_path 下"""
        abs_path = os.path.abspath(os.path.join(self.base_path, filepath))
        if not abs_path.startswith(self.base_path):
            raise ValueError(f"Path {filepath} is outside project directory")
        return abs_path

    def execute(self, action: str, path: str, content: str = "") -> ToolResult:
        """
        action: read | write | append | exists | list
        """
        try:
            full_path = self._resolve_path(path)

            if action == "read":
                if not os.path.exists(full_path):
                    return ToolResult(False, "", f"File not found: {path}")
                with open(full_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                return ToolResult(True, content, data={"path": path, "size": len(content)})

            elif action == "write":
                # 确保父目录存在
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, 'w', encoding='utf-8') as f:
                    f.write(content)
                return ToolResult(True, f"Written {len(content)} bytes to {path}", data={"path": path})

            elif action == "append":
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, 'a', encoding='utf-8') as f:
                    f.write(content)
                return ToolResult(True, f"Appended to {path}", data={"path": path})

            elif action == "exists":
                exists = os.path.exists(full_path)
                return ToolResult(True, str(exists), data={"exists": exists, "path": path})

            elif action == "list":
                if os.path.isdir(full_path):
                    files = os.listdir(full_path)
                    return ToolResult(True, "\n".join(files), data={"files": files, "path": path})
                else:
                    return ToolResult(False, "", f"Not a directory: {path}")

            else:
                return ToolResult(False, "", f"Unknown action: {action}")

        except Exception as e:
            return ToolResult(False, "", str(e))

    # 便捷方法
    def read(self, path: str) -> str:
        result = self.execute("read", path)
        if result.success:
            return result.output
        raise FileNotFoundError(result.error)

    def write(self, path: str, content: str):
        result = self.execute("write", path, content)
        if not result.success:
            raise IOError(result.error)

    def exists(self, path: str) -> bool:
        result = self.execute("exists", path)
        return result.data.get("exists", False) if result.success else False

    def list_dir(self, path: str = ".") -> List[str]:
        result = self.execute("list", path)
        return result.data.get("files", []) if result.success else []


class CommandTool(BaseTool):
    """
    命令执行工具
    Agent 可以运行命令、测试代码
    """

    name = "command"
    description = "执行 shell 命令，运行测试"

    def __init__(self, working_dir: str = ".", allowed_commands: List[str] = None):
        self.working_dir = os.path.abspath(working_dir)
        # 默认允许的安全命令
        self.allowed_commands = allowed_commands or [
            "python", "python3", "pytest", "npm", "node",
            "ls", "cat", "grep", "find", "git", "pip", "pip3",
            "mkdir", "touch", "cp", "mv", "rm", "echo"
        ]

    def _is_command_allowed(self, command: str) -> bool:
        """检查命令是否在白名单中"""
        cmd = command.split()[0] if command else ""
        return cmd in self.allowed_commands

    def execute(self, command: str, timeout: int = 60) -> ToolResult:
        """
        执行命令
        """
        if not self._is_command_allowed(command):
            return ToolResult(
                False,
                "",
                f"Command '{command.split()[0]}' not in allowed list"
            )

        try:
            result = subprocess.run(
                command,
                shell=True,
                cwd=self.working_dir,
                capture_output=True,
                text=True,
                timeout=timeout
            )

            success = result.returncode == 0
            output = result.stdout if success else result.stderr

            return ToolResult(
                success=success,
                output=output,
                error=None if success else f"Exit code: {result.returncode}",
                data={
                    "returncode": result.returncode,
                    "stdout": result.stdout,
                    "stderr": result.stderr
                }
            )

        except subprocess.TimeoutExpired:
            return ToolResult(False, "", f"Command timed out after {timeout}s")
        except Exception as e:
            return ToolResult(False, "", str(e))

    # 便捷方法
    def run(self, command: str, timeout: int = 60) -> str:
        """运行命令并返回输出"""
        result = self.execute(command, timeout)
        if result.success:
            return result.output
        raise RuntimeError(f"Command failed: {result.error}\n{result.output}")

    def run_test(self, test_command: str = "pytest") -> Dict:
        """运行测试并返回结果"""
        result = self.execute(test_command, timeout=120)
        return {
            "passed": result.success,
            "output": result.output,
            "error": result.error
        }


class CodeCheckerTool(BaseTool):
    """
    代码检查工具
    检查语法、风格、依赖关系
    """

    name = "code_checker"
    description = "检查代码语法、风格"

    def __init__(self, file_tool: FileTool):
        self.file_tool = file_tool

    def execute(self, action: str, file_path: str) -> ToolResult:
        """
        action: syntax | imports | complexity
        """
        try:
            content = self.file_tool.read(file_path)

            if action == "syntax":
                return self._check_syntax(file_path, content)
            elif action == "imports":
                return self._check_imports(file_path, content)
            elif action == "complexity":
                return self._check_complexity(file_path, content)
            else:
                return ToolResult(False, "", f"Unknown action: {action}")

        except Exception as e:
            return ToolResult(False, "", str(e))

    def _check_syntax(self, filepath: str, content: str) -> ToolResult:
        """检查代码语法"""
        ext = os.path.splitext(filepath)[1].lower()

        if ext == ".py":
            import ast
            try:
                ast.parse(content)
                return ToolResult(True, "Python syntax OK")
            except SyntaxError as e:
                return ToolResult(False, "", f"Syntax error: {e}")

        elif ext in [".ts", ".tsx", ".js", ".jsx"]:
            # 简化的 JS/TS 语法检查
            return ToolResult(True, "JS/TS syntax check skipped (use ESLint for full check)")

        elif ext == ".json":
            import json
            try:
                json.loads(content)
                return ToolResult(True, "JSON syntax OK")
            except json.JSONDecodeError as e:
                return ToolResult(False, "", f"JSON syntax error: {e}")

        elif ext in [".yaml", ".yml"]:
            try:
                import yaml
                yaml.safe_load(content)
                return ToolResult(True, "YAML syntax OK")
            except ImportError:
                return ToolResult(True, "YAML check skipped (pyyaml not installed)")
            except yaml.YAMLError as e:
                return ToolResult(False, "", f"YAML syntax error: {e}")

        elif ext == ".toml":
            try:
                import tomllib
                tomllib.loads(content)
                return ToolResult(True, "TOML syntax OK")
            except ImportError:
                try:
                    import toml
                    toml.loads(content)
                    return ToolResult(True, "TOML syntax OK")
                except ImportError:
                    return ToolResult(True, "TOML check skipped (toml not installed)")
            except Exception as e:
                return ToolResult(False, "", f"TOML syntax error: {e}")

        return ToolResult(True, f"No syntax checker for {ext}")

    def _check_imports(self, filepath: str, content: str) -> ToolResult:
        """分析导入依赖"""
        imports = []

        if filepath.endswith(".py"):
            for line in content.split("\n"):
                if line.startswith("import ") or line.startswith("from "):
                    imports.append(line.strip())

        return ToolResult(
            True,
            f"Found {len(imports)} imports",
            data={"imports": imports}
        )

    def _check_complexity(self, filepath: str, content: str) -> ToolResult:
        """简单的复杂度估算"""
        lines = content.split("\n")
        non_empty = [l for l in lines if l.strip()]

        # 简单启发式
        complexity = "low"
        if len(non_empty) > 100:
            complexity = "medium"
        if len(non_empty) > 300:
            complexity = "high"

        return ToolResult(
            True,
            f"Complexity: {complexity} ({len(non_empty)} lines)",
            data={
                "total_lines": len(lines),
                "code_lines": len(non_empty),
                "complexity": complexity
            }
        )


class ToolRegistry:
    """工具注册表 - 管理所有可用工具"""

    def __init__(self):
        self._tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool):
        """注册工具"""
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[BaseTool]:
        """获取工具"""
        return self._tools.get(name)

    def list_tools(self) -> List[Dict]:
        """列出所有工具"""
        return [
            {"name": t.name, "description": t.description}
            for t in self._tools.values()
        ]

    def execute(self, tool_name: str, **kwargs) -> ToolResult:
        """执行工具"""
        tool = self.get(tool_name)
        if not tool:
            return ToolResult(False, "", f"Tool not found: {tool_name}")
        return tool.execute(**kwargs)
