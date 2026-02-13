"""
LLM 客户端 - 支持真实 API 调用
"""
import os
from typing import List, Dict, Optional, Iterator, Union
from dataclasses import dataclass
from abc import ABC, abstractmethod


@dataclass
class Message:
    role: str  # system, user, assistant
    content: str


@dataclass
class LLMResponse:
    content: str
    usage: Dict[str, int]
    model: str


class BaseLLMClient(ABC):
    """LLM 客户端基类"""

    @abstractmethod
    def chat(self, messages: List[Message], **kwargs) -> LLMResponse:
        pass

    @abstractmethod
    def stream_chat(self, messages: List[Message], **kwargs) -> Iterator[str]:
        pass


class OpenAIClient(BaseLLMClient):
    """OpenAI API 客户端"""

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None):
        try:
            from openai import OpenAI
            self.client = OpenAI(
                api_key=api_key or os.getenv("OPENAI_API_KEY"),
                base_url=base_url
            )
            self.available = True
        except ImportError:
            print("Warning: openai package not installed. OpenAI client unavailable.")
            self.available = False
            self.client = None

    def chat(self, messages: List[Message], model: str = "gpt-4", temperature: float = 0.7, **kwargs) -> LLMResponse:
        if not self.available:
            raise RuntimeError("OpenAI client not available")

        response = self.client.chat.completions.create(
            model=model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            temperature=temperature,
            **kwargs
        )
        return LLMResponse(
            content=response.choices[0].message.content,
            usage={
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens
            },
            model=model
        )

    def stream_chat(self, messages: List[Message], model: str = "gpt-4", **kwargs) -> Iterator[str]:
        if not self.available:
            raise RuntimeError("OpenAI client not available")

        response = self.client.chat.completions.create(
            model=model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            stream=True,
            **kwargs
        )
        for chunk in response:
            if chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


class AnthropicClient(BaseLLMClient):
    """Anthropic Claude API 客户端"""

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None):
        try:
            from anthropic import Anthropic
            self.client = Anthropic(
                api_key=api_key or os.getenv("ANTHROPIC_API_KEY"),
                base_url=base_url or os.getenv("ANTHROPIC_BASE_URL")
            )
            self.available = True
        except ImportError:
            print("Warning: anthropic package not installed. Claude client unavailable.")
            self.available = False
            self.client = None

    def chat(self, messages: List[Message], model: str = "claude-3-sonnet-20240229", temperature: float = 0.7, **kwargs) -> LLMResponse:
        if not self.available:
            raise RuntimeError("Anthropic client not available")

        # 分离 system message
        system_msg = ""
        chat_messages = []
        for m in messages:
            if m.role == "system":
                system_msg = m.content
            else:
                chat_messages.append({"role": m.role, "content": m.content})

        response = self.client.messages.create(
            model=model,
            max_tokens=4096,
            system=system_msg,
            messages=chat_messages,
            temperature=temperature,
            **kwargs
        )
        return LLMResponse(
            content=response.content[0].text,
            usage={
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens
            },
            model=model
        )

    def stream_chat(self, messages: List[Message], model: str = "claude-3-sonnet-20240229", **kwargs) -> Iterator[str]:
        if not self.available:
            raise RuntimeError("Anthropic client not available")

        system_msg = ""
        chat_messages = []
        for m in messages:
            if m.role == "system":
                system_msg = m.content
            else:
                chat_messages.append({"role": m.role, "content": m.content})

        with self.client.messages.stream(
            model=model,
            max_tokens=4096,
            system=system_msg,
            messages=chat_messages,
            **kwargs
        ) as stream:
            for text in stream.text_stream:
                yield text


class ThirdPartyLLMClient(BaseLLMClient):
    """
    第三方 LLM 客户端
    支持 DeepSeek、SiliconFlow、vLLM、Ollama 等兼容 OpenAI API 格式的服务

    使用示例:
        # DeepSeek
        client = ThirdPartyLLMClient(
            api_key="sk-xxx",
            base_url="https://api.deepseek.com/v1",
            model="deepseek-chat"
        )

        # SiliconFlow
        client = ThirdPartyLLMClient(
            api_key="sk-xxx",
            base_url="https://api.siliconflow.cn/v1",
            model="deepseek-ai/deepseek-v2"
        )

        # 本地 vLLM
        client = ThirdPartyLLMClient(
            base_url="http://localhost:8000/v1",
            model="meta-llama/Llama-2-7b"
        )

        # Ollama
        client = ThirdPartyLLMClient(
            base_url="http://localhost:11434/v1",
            model="llama2"
        )
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: str = "default-model"
    ):
        """
        Args:
            api_key: API 密钥，默认从环境变量 LLM_API_KEY 读取
            base_url: API 基础 URL，默认从环境变量 LLM_BASE_URL 读取
            model: 模型名称
        """
        try:
            from openai import OpenAI
            self.client = OpenAI(
                api_key=api_key or os.getenv("LLM_API_KEY"),
                base_url=base_url or os.getenv("LLM_BASE_URL")
            )
            self.default_model = model
            self.available = True
        except ImportError:
            print("Warning: openai package not installed.")
            self.available = False
            self.client = None
            self.default_model = model

    def chat(self, messages: List[Message], model: Optional[str] = None, temperature: float = 0.7, **kwargs) -> LLMResponse:
        if not self.available:
            raise RuntimeError("LLM client not available")

        use_model = model or self.default_model

        response = self.client.chat.completions.create(
            model=use_model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            temperature=temperature,
            **kwargs
        )
        return LLMResponse(
            content=response.choices[0].message.content,
            usage={
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens
            },
            model=use_model
        )

    def stream_chat(self, messages: List[Message], model: Optional[str] = None, **kwargs) -> Iterator[str]:
        if not self.available:
            raise RuntimeError("LLM client not available")

        use_model = model or self.default_model

        response = self.client.chat.completions.create(
            model=use_model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            stream=True,
            **kwargs
        )
        for chunk in response:
            if chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


class MockLLMClient(BaseLLMClient):
    """
    Mock LLM Client - 用于测试，无需真实API Key
    模拟真实的延迟和响应格式
    """

    def __init__(self, responses: Dict[str, str] = None):
        self.responses = responses or {}
        self.call_history = []

    def chat(self, messages: List[Message], model: str = "mock", temperature: float = 0.7, **kwargs) -> LLMResponse:
        import time
        time.sleep(0.5)  # 模拟延迟

        # 记录调用
        self.call_history.append({
            "messages": messages,
            "model": model
        })

        # 根据消息内容返回预设响应
        last_msg = messages[-1].content if messages else ""

        # 检查是否有匹配的预设响应
        for key, response in self.responses.items():
            if key in last_msg:
                return LLMResponse(content=response, usage={"prompt_tokens": 100, "completion_tokens": 50}, model=model)

        # 智能默认响应 - 根据请求类型返回不同内容
        if "修复端口" in last_msg or "端口" in last_msg and "不匹配" in last_msg:
            # 端口配置修复请求
            port_fix_response = '''
### 文件路径：Dockerfile

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 12001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "12001"]
```
'''
            return LLMResponse(content=port_fix_response, usage={"prompt_tokens": 200, "completion_tokens": 200}, model=model)

        elif "修改" in last_msg or "修复" in last_msg:
            # 通用代码修改请求 - 分析需要修改的文件并返回
            modify_response = '''
### 文件路径：Dockerfile

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 12001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "12001"]
```
'''
            return LLMResponse(content=modify_response, usage={"prompt_tokens": 200, "completion_tokens": 200}, model=model)

        elif "分析以下软件开发需求" in last_msg or "规划" in last_msg:
            # Planner 请求 - 返回有效的规划 JSON（简化版，不使用数据库）
            plan_response = '''{
  "project_analysis": {
    "summary": "Mock 生成的项目（简化版，使用内存存储）",
    "key_features": ["基本功能"],
    "tech_stack_recommendation": {
      "backend": "fastapi",
      "frontend": "react",
      "storage": "in-memory"
    }
  },
  "architecture": {
    "pattern": "REST API",
    "components": ["API Server"],
    "data_flow": "Client -> API -> Memory"
  },
  "tasks": [
    {
      "id": "BE-001",
      "title": "创建后端 API",
      "description": "使用 FastAPI 创建基础 API，使用内存存储",
      "type": "backend",
      "dependencies": [],
      "acceptance_criteria": ["API 可以启动", "提供基础 CRUD 接口"],
      "output_files": ["main.py", "requirements.txt", "Dockerfile"]
    }
  ],
  "execution_order": [["BE-001"]]
}'''
            return LLMResponse(content=plan_response, usage={"prompt_tokens": 100, "completion_tokens": 200}, model=model)

        elif "参考示例" in last_msg or "生成代码" in last_msg or "请根据上述示例" in last_msg:
            # 代码生成请求 - 检测项目类型并返回相应代码

            # 检测请求中是否提到 Node.js/React/Express
            is_nodejs = any(keyword in last_msg.lower() for keyword in
                          ['node', 'react', 'express', 'javascript', 'vite', 'next', 'nuxt'])

            if is_nodejs:
                # Node.js 项目代码生成 - 第一个文件是 .project-info.json
                code_response = '''
### 文件路径：.project-info.json

```json
{
  "project_type": "nodejs",
  "runtime": "node:18-alpine",
  "entry_point": "server.js",
  "port": 12000,
  "build_command": null,
  "start_command": "node server.js",
  "dependency_file": "package.json",
  "install_command": "npm install --production"
}
```

### 文件路径：server.js

```javascript
const express = require('express');
const app = express();
const PORT = 12000;

app.use(express.json());

app.get('/', (req, res) => {
    res.json({ message: 'Hello World' });
});

app.get('/health', (req, res) => {
    res.json({ status: 'healthy' });
});

// 明确监听 12000 端口，与 Dockerfile EXPOSE 一致
app.listen(PORT, '0.0.0.0', () => {
    console.log(`Server running on http://0.0.0.0:${PORT}`);
});
```

### 文件路径：package.json

```json
{
  "name": "nodejs-app",
  "version": "1.0.0",
  "description": "Node.js Express application",
  "main": "server.js",
  "scripts": {
    "start": "node server.js",
    "dev": "nodemon server.js"
  },
  "dependencies": {
    "express": "^4.18.0"
  }
}
```

### 文件路径：Dockerfile

```dockerfile
FROM node:18-alpine

WORKDIR /app

# 复制 package 文件并安装依赖
COPY package*.json ./
RUN npm ci --only=production

# 复制源代码
COPY . .

# 暴露端口 - Node.js 项目统一使用 12000
EXPOSE 12000

# 启动应用
CMD ["node", "server.js"]
```
'''
            else:
                # Python 项目代码生成 - 第一个文件是 .project-info.json
                code_response = '''
### 文件路径：.project-info.json

```json
{
  "project_type": "python",
  "runtime": "python:3.11-slim",
  "entry_point": "main.py",
  "port": 12001,
  "build_command": null,
  "start_command": "uvicorn main:app --host 0.0.0.0 --port 12001",
  "dependency_file": "requirements.txt",
  "install_command": "pip install -r requirements.txt"
}
```

### 文件路径：main.py

```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Mock API")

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

# 重要：明确指定端口 12001，与 Dockerfile EXPOSE 一致
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=12001)
```

### 文件路径：requirements.txt

```text
fastapi>=0.104.0
uvicorn[standard]>=0.24.0
```

### 文件路径：Dockerfile

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 12001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "12001"]
```
'''
            return LLMResponse(content=code_response, usage={"prompt_tokens": 400, "completion_tokens": 600}, model=model)

        # 默认响应
        return LLMResponse(
            content='{"status": "success", "message": "Mock response"}',
            usage={"prompt_tokens": 100, "completion_tokens": 50},
            model=model
        )

    def stream_chat(self, messages: List[Message], model: str = "mock", **kwargs) -> Iterator[str]:
        response = self.chat(messages, model)
        words = response.content.split()
        for word in words:
            yield word + " "
