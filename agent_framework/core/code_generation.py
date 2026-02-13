"""
代码生成系统 - 使用 Few-Shot 示例引导 LLM

不再使用硬编码模板，而是：
1. 提供 few-shot 示例给 LLM
2. LLM 根据需求动态生成代码
3. 验证生成的代码质量
"""
import os
import re
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass

from .llm_client import Message  # Import Message class for LLM calls


@dataclass
class CodeExample:
    """代码示例 - 用于 few-shot learning"""
    description: str
    code: str
    file_path: str
    best_practices: List[str]


# FastAPI Few-Shot 示例
FASTAPI_EXAMPLES = [
    CodeExample(
        description="最小 FastAPI 应用",
        file_path="main.py",
        code="""from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="My API", version="1.0.0")

# CORS 配置 - 允许跨域访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def read_root():
    return {"message": "Hello World"}

@app.get("/health")
def health_check():
    return {"status": "healthy"}

# 重要：应用必须监听 12001 端口，与 Dockerfile EXPOSE 端口一致
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=12001)
""",
        best_practices=[
            "使用 FastAPI 框架",
            "配置 CORS 中间件",
            "添加健康检查端点",
            "返回 JSON 格式数据"
        ]
    ),
    CodeExample(
        description="带路径参数的 API",
        file_path="main.py",
        code="""from fastapi import FastAPI, Path

app = FastAPI()

@app.get("/items/{item_id}")
def read_item(item_id: int):
    return {"item_id": item_id, "name": f"Item {item_id}"}

@app.post("/items")
def create_item(item: dict):
    return {"created": True, "item": item}
""",
        best_practices=[
            "使用路径参数",
            "支持 POST 请求",
            "类型注解提高代码可读性"
        ]
    ),
]

# Node.js Express Few-Shot 示例
NODEJS_EXAMPLES = [
    CodeExample(
        description="Node.js Express 最小应用",
        file_path="server.js",
        code=r"""const express = require('express');
const app = express();
const PORT = 12000;

// 中间件
app.use(express.json());

// 路由
app.get('/', (req, res) => {
    res.json({ message: 'Hello World' });
});

app.get('/health', (req, res) => {
    res.json({ status: 'healthy' });
});

// 重要：明确监听 12000 端口，与 Dockerfile EXPOSE 一致
app.listen(PORT, '0.0.0.0', () => {
    console.log(`Server running on http://0.0.0.0:${PORT}`);
});
""",
        best_practices=[
            "使用 Express 框架",
            "明确指定 PORT = 12000",
            "监听 0.0.0.0 允许外部访问",
            "返回 JSON 格式数据"
        ]
    ),
]

# Dockerfile Few-Shot 示例
DOCKERFILE_EXAMPLES = [
    CodeExample(
        description="Python FastAPI Dockerfile",
        file_path="Dockerfile",
        code="""FROM python:3.11-slim

WORKDIR /app

# 复制依赖文件并安装
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 复制源代码
COPY . .

# 暴露端口
EXPOSE 12001

# 启动命令 - 使用 uvicorn
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "12001"]
""",
        best_practices=[
            "使用官方 Python 基础镜像",
            "先安装依赖再复制代码（利用 Docker 缓存）",
            "使用 uvicorn 启动 FastAPI",
            "暴露正确的端口"
        ]
    ),
    CodeExample(
        description="Node.js Express Dockerfile",
        file_path="Dockerfile",
        code="""FROM node:18-alpine

WORKDIR /app

# 复制 package 文件并安装依赖
COPY package*.json ./
RUN npm ci --only=production

# 复制源代码
COPY . .

# 暴露端口
EXPOSE 12000

# 启动命令
CMD ["node", "server.js"]
""",
        best_practices=[
            "使用 npm ci 而不是 npm install",
            "只安装生产依赖",
            "使用 Alpine 镜像减小体积"
        ]
    ),
    CodeExample(
        description="React + Vite Dockerfile (需要构建)",
        file_path="Dockerfile",
        code="""FROM node:18-alpine as builder

WORKDIR /app

# 复制 package 文件并安装所有依赖（包括 devDependencies）
COPY package*.json ./
RUN npm install

# 复制源代码
COPY . .

# 构建项目
RUN npm run build

# 生产镜像
FROM node:18-alpine

WORKDIR /app

# 只复制生产依赖和构建产物
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/package*.json ./
COPY --from=builder /app/dist ./dist

# 暴露端口 - React 前端统一使用 12000
EXPOSE 12000

# 启动预览服务器 - 明确指定端口 12000
CMD ["npm", "run", "preview", "--host", "0.0.0.0", "--port", "12000"]
""",
        best_practices=[
            "多阶段构建减小镜像体积",
            "builder 阶段安装所有依赖进行构建",
            "生产阶段只复制必要文件",
            "使用 preview 模式提供构建产物"
        ]
    ),
]

# Requirements.txt Few-Shot 示例
REQUIREMENTS_EXAMPLES = [
    CodeExample(
        description="FastAPI 项目依赖",
        file_path="requirements.txt",
        code="""fastapi>=0.104.0
uvicorn[standard]>=0.24.0
pydantic>=2.0.0
""",
        best_practices=[
            "指定最低版本",
            "uvicorn 使用 [standard] 获取完整功能",
            "包含 Pydantic 用于数据验证"
        ]
    ),
    CodeExample(
        description="Flask 项目依赖",
        file_path="requirements.txt",
        code="""Flask>=3.0.0
flask-cors>=4.0.0
""",
        best_practices=[
            "包含 Flask 核心",
            "添加 CORS 支持"
        ]
    ),
]

# 服务间访问/URL 规则（用于提示词）
NETWORKING_RULES = """## 服务间访问/URL 规范（必须遵守）

- 前后端或服务间的调用**不得**硬编码 `localhost`/`127.0.0.1`
- 前端访问后端必须通过可配置 Base URL（环境变量优先）：
  - Vite: `import.meta.env.VITE_API_BASE_URL`
  - CRA: `process.env.REACT_APP_API_BASE_URL`
  - Next.js: `process.env.NEXT_PUBLIC_API_BASE_URL`
  - 通用: `API_BASE_URL`
- 后端端口规则：Python/FastAPI 使用 12001，Node.js 使用 12000
- 若未设置环境变量，默认使用 Docker 友好的地址：
  - `http://host.docker.internal:<后端端口>`
  - 若使用 docker-compose，可使用服务名 `http://backend:<后端端口>` 或 `http://api:<后端端口>`
- 请在 README 或 `.env.example` 中说明如何配置该 Base URL
"""


class DynamicCodeGenerator:
    """
    动态代码生成器

    不使用硬编码模板，而是：
    1. 根据 user需求选择合适的 few-shot 示例
    2. 将示例提供给 LLM
    3. LLM 根据示例和需求生成代码
    4. 验证生成的代码
    """

    def __init__(self, llm_client):
        self.llm_client = llm_client

    def generate_code(
        self,
        requirement: str,
        project_type: str,
        existing_files: Dict[str, str] = None,
        target_files: Optional[List[str]] = None
    ) -> Dict[str, str]:
        """
        动态生成代码

        Args:
            requirement: 用户需求
            project_type: 项目类型 (fastapi, flask, react, express, etc.)
            existing_files: 现有文件（用于修改场景）

        Returns:
            生成的文件路径和内容的字典
        """
        # 选择合适的示例
        examples = self._select_examples(project_type, requirement)

        # 构建提示词
        prompt = self._build_generation_prompt(requirement, project_type, examples, existing_files, target_files)

        # 调用 LLM (使用 Message 对象)
        response = self.llm_client.chat([
            Message(role="user", content=prompt)
        ])

        # 解析并验证代码
        generated_files = self._parse_generated_code(response.content)

        return generated_files

    def _select_examples(self, project_type: str, requirement: str) -> List[CodeExample]:
        """根据项目类型和需求选择合适的示例"""
        examples = []

        if project_type in ["fastapi", "python", "backend"]:
            examples.extend(FASTAPI_EXAMPLES[:1])  # 最小示例
            examples.extend(DOCKERFILE_EXAMPLES[0:1])  # Docker 示例
            examples.extend(REQUIREMENTS_EXAMPLES[0:1])

        elif project_type in ["flask"]:
            examples.extend(FASTAPI_EXAMPLES[0:1])  # 基础 API 结构
            examples.extend(DOCKERFILE_EXAMPLES[0:1])
            examples.extend(REQUIREMENTS_EXAMPLES[1:2])

        elif project_type in ["react", "frontend", "node"]:
            # 添加 Node.js 代码示例
            examples.extend(NODEJS_EXAMPLES[:1])  # Express 代码示例

            # 根据是否需要构建选择 Dockerfile 示例
            if "构建" in requirement or "build" in requirement.lower():
                examples.extend(DOCKERFILE_EXAMPLES[2:3])  # React with build
            else:
                examples.extend(DOCKERFILE_EXAMPLES[1:2])  # Node without build

        return examples

    def _build_generation_prompt(
        self,
        requirement: str,
        project_type: str,
        examples: List[CodeExample],
        existing_files: Dict[str, str] = None,
        target_files: Optional[List[str]] = None
    ) -> str:
        """构建代码生成提示词"""

        # 构建 few-shot 示例部分
        few_shot_section = "## 参考示例\n\n"
        for example in examples[:3]:  # 最多 3 个示例
            few_shot_section += f"### {example.description}\n\n"
            few_shot_section += f"文件: `{example.file_path}`\n\n"
            few_shot_section += f"```{self._get_language(example.file_path)}\n{example.code}\n```\n\n"
            if example.best_practices:
                few_shot_section += "**最佳实践：**\n"
                for practice in example.best_practices:
                    few_shot_section += f"- {practice}\n"
                few_shot_section += "\n"

        target_section = ""
        if target_files:
            target_list = "\n".join([f"- {path}" for path in target_files])
            target_section = f"""## 目标文件清单（必须严格遵守）

只允许生成以下文件，不要生成其他文件：
{target_list}

如果需要创建目录结构，请在这些文件路径中体现。
"""
            if ".project-info.json" not in target_files:
                target_section += "\n注意：本次不需要生成 .project-info.json。\n"

        # 构建完整提示词
        prompt = f"""你是一个专业的{project_type}开发工程师。

{few_shot_section}
## 用户需求

{requirement}

{target_section}

## 任务

请根据上述示例的最佳实践，生成完整的代码。

**重要：你必须生成一个项目元数据文件 `.project-info.json`，这是 Docker 部署的关键配置文件！**

要求：
1. **参考示例的结构和模式** - 使用简单的单文件应用结构
2. **根据实际需求调整功能** - 保持功能简单直接
3. **确保代码可以正常运行** - 避免复杂的依赖和配置
4. **包含所有必要的配置文件** - Dockerfile、requirements.txt/package.json
5. **必须生成 .project-info.json** - 这个文件告诉 Docker 系统如何构建你的项目

## .project-info.json 格式要求

你**必须**生成这个文件，内容格式如下：

**Python/FastAPI 项目示例：**
```json
{{
  "project_type": "python",
  "runtime": "python:3.11-slim",
  "entry_point": "main.py",
  "port": 12001,
  "build_command": null,
  "start_command": "uvicorn main:app --host 0.0.0.0 --port 12001",
  "dependency_file": "requirements.txt",
  "install_command": "pip install -r requirements.txt"
}}
```

**Node.js/Express 项目示例（无需构建）：**
```json
{{
  "project_type": "nodejs",
  "runtime": "node:18-alpine",
  "entry_point": "server.js",
  "port": 12000,
  "build_command": null,
  "start_command": "node server.js",
  "dependency_file": "package.json",
  "install_command": "npm install --production"
}}
```

**React + Vite 项目示例（需要构建）：**
```json
{{
  "project_type": "nodejs",
  "runtime": "node:18-alpine",
  "entry_point": "dist/index.html",
  "port": 12000,
  "build_command": "npm run build",
  "start_command": "vite preview --host 0.0.0.0 --port 12000",
  "dependency_file": "package.json",
  "install_command": "npm install"
}}
```

## 端口配置规则

- Python/FastAPI 项目：代码监听 12001 端口，Dockerfile EXPOSE 12001，.project-info.json port: 12001
- Node.js 项目：代码监听 12000 端口，Dockerfile EXPOSE 12000，.project-info.json port: 12000
- **三者必须完全一致！**

{NETWORKING_RULES}

## 重要约束（避免部署失败）

- **不要使用数据库**（PostgreSQL、MySQL、MongoDB 等）- 使用简单的内存存储或文件存储
- **不要使用复杂的 ORM**（Prisma、SQLAlchemy 等）- 使用简单的字典/列表存储
- **不要使用需要额外配置的服务**（Redis、Elasticsearch 等）
- **所有依赖必须包含在 requirements.txt/package.json 中**
- **代码必须能够直接运行，无需额外的初始化步骤**

如果用户没有明确要求数据库，请使用**内存存储**（Python 用 dict/list，JavaScript 用 array/object）。

## 输出格式

对于每个文件，使用以下格式（**第一个文件必须是 .project-info.json**）：

```
### 文件路径：.project-info.json

```json
{{
  "project_type": "python|nodejs",
  "runtime": "镜像名称",
  "entry_point": "入口文件",
  "port": 12001或12000,
  "build_command": "构建命令或null",
  "start_command": "启动命令",
  "dependency_file": "依赖文件",
  "install_command": "安装命令"
}}
```

### 文件路径：其他文件路径

```语言
代码内容
```
```

请开始生成代码（**记得第一个文件是 .project-info.json**）：
"""
        return prompt

    def _get_language(self, file_path: str) -> str:
        """根据文件路径返回语言标识"""
        ext = file_path.split('.')[-1]
        mapping = {
            'py': 'python',
            'js': 'javascript',
            'ts': 'typescript',
            'tsx': 'typescript',
            'jsx': 'javascript',
            'json': 'json',
            'yaml': 'yaml',
            'yml': 'yaml',
            'sh': 'bash',
            'dockerfile': 'dockerfile',
        }
        return mapping.get(ext.lower(), ext)

    def _parse_generated_code(self, llm_response: str) -> Dict[str, str]:
        """解析 LLM 生成的代码"""
        files = {}

        # 匹配文件块
        # 格式: ### 文件路径：xxx
        # ```语言
        # 代码
        # ```
        pattern = r'### 文件路径[：:]\s*(\S+)\s*```(\w*)\n([\s\S]*?)```'
        matches = re.findall(pattern, llm_response)

        for file_path, lang, code in matches:
            files[file_path] = code.strip()

        # 如果没有匹配到，尝试其他格式
        if not files:
            # 尝试标准代码块格式
            pattern = r'```(\w+)?\s*# (.+?)\n([\s\S]*?)```'
            matches = re.findall(pattern, llm_response)

            for lang, file_path, code in matches:
                files[file_path] = code.strip()

        return files


# 验证生成的代码
def validate_generated_code(files: Dict[str, str], project_type: str) -> Tuple[bool, List[str]]:
    """
    验证生成的代码

    Returns:
        (是否有效, 错误消息列表)
    """
    errors = []

    # 检查是否有必要的文件
    if project_type in ["fastapi", "python", "backend"]:
        if not any(f.endswith('.py') for f in files.keys()):
            errors.append("缺少 Python 主文件")

        # 检查是否有 requirements.txt
        if "requirements.txt" not in files:
            errors.append("缺少 requirements.txt")

        # 检查是否有 Dockerfile
        if "Dockerfile" not in files:
            errors.append("缺少 Dockerfile")

        # 验证 Python 文件内容
        for file_path, content in files.items():
            if file_path.endswith('.py'):
                if "from fastapi import" not in content and "from flask import" not in content:
                    errors.append(f"{file_path}: 未找到 Web 框架导入")

                # 检查是否有 app 定义
                if "app = " not in content:
                    errors.append(f"{file_path}: 未找到 app 定义")

    elif project_type in ["react", "frontend", "node"]:
        if "package.json" not in files:
            errors.append("缺少 package.json")

        # 验证 package.json
        if "package.json" in files:
            import json
            try:
                package = json.loads(files["package.json"])
                scripts = package.get("scripts", {})

                if "start" not in scripts and "preview" not in scripts and "dev" not in scripts:
                    errors.append("package.json 缺少启动脚本")
            except:
                errors.append("package.json 格式错误")

    return (len(errors) == 0, errors)


# 为了向后兼容，保留旧的 API
def apply_template(template_name: str, output_dir: str, customizations: Dict = None) -> bool:
    """
    兼容性函数 - 现在使用动态生成

    这个函数现在使用 DynamicCodeGenerator 替代硬编码模板
    """
    # TODO: 实现动态生成逻辑
    # 暂时返回 False，表示需要使用新的 API
    return False


def get_template(template_name: str):
    """兼容性函数"""
    return None


def list_templates() -> List[Dict[str, str]]:
    """兼容性函数"""
    return [
        {"name": "dynamic", "description": "使用 LLM 动态生成代码"}
    ]
