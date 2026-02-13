"""
Agent 基类和通用实现
"""
from abc import ABC, abstractmethod
from typing import List, Dict, Optional, Any
from dataclasses import dataclass
from datetime import datetime
import json

from .llm_client import BaseLLMClient, Message, LLMResponse
from .tools import ToolRegistry, ToolResult
from .task_manager import Task, TaskManager


@dataclass
class AgentConfig:
    """Agent 配置"""
    model: str = "gpt-4"
    temperature: float = 0.7
    max_tokens: int = 4096
    system_prompt: str = ""
    tools: List[str] = None  # 允许使用的工具名称列表


class BaseAgent(ABC):
    """
    Agent 基类
    所有具体 Agent 继承此类
    """

    def __init__(
        self,
        agent_id: str,
        role: str,
        llm_client: BaseLLMClient,
        tool_registry: ToolRegistry,
        config: AgentConfig = None
    ):
        self.agent_id = agent_id
        self.role = role
        self.llm = llm_client
        self.tools = tool_registry
        self.config = config or AgentConfig()

        # 执行记录
        self.work_log: List[Dict] = []
        self.current_task: Optional[Task] = None

        # Token 使用回调（由 Workflow 设置）
        self.on_token_usage: Optional[callable] = None

    def log(self, action: str, details: Dict = None):
        """记录工作日志"""
        entry = {
            "timestamp": datetime.now().isoformat(),
            "agent": self.agent_id,
            "role": self.role,
            "action": action,
            "details": details or {}
        }
        self.work_log.append(entry)
        print(f"[{self.role.upper()}] {self.agent_id}: {action}")

    def call_llm(
        self,
        user_prompt: str,
        system_prompt: str = None,
        json_mode: bool = False,
        stream: bool = True
    ) -> LLMResponse:
        """调用 LLM，支持流式输出"""
        messages = []

        # System prompt
        sys = system_prompt or self.config.system_prompt
        if sys:
            messages.append(Message(role="system", content=sys))

        # User prompt
        messages.append(Message(role="user", content=user_prompt))

        # 打印调用信息
        print(f"      [LLM] 调用模型: {self.config.model}, Prompt: {len(user_prompt)} 字符, Stream: {stream}")

        # 调用
        try:
            if stream and hasattr(self.llm, 'stream_chat'):
                # 流式输出
                print(f"      [LLM] 流式响应: ", end="", flush=True)
                full_content = []
                import sys as sys_module
                for chunk in self.llm.stream_chat(
                    messages=messages,
                    model=self.config.model,
                    temperature=self.config.temperature
                ):
                    full_content.append(chunk)
                    # 实时打印（限制行长度，避免刷屏）
                    if len(chunk) > 0:
                        print(chunk, end="", flush=True)
                        # 每100个字符检查一次是否需要换行
                        if len(''.join(full_content)) % 100 == 0:
                            print("", end="", flush=True)

                print(f"\n      [LLM] 流式完成，总长度: {len(''.join(full_content))} 字符")

                # 估算 token（流式模式下没有准确值）
                prompt_tokens = len(user_prompt) // 4
                completion_tokens = len(''.join(full_content)) // 4

                # 上报 token 使用
                if self.on_token_usage:
                    self.on_token_usage(prompt_tokens, completion_tokens)

                # 构造响应对象
                return LLMResponse(
                    content=''.join(full_content),
                    usage={"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
                    model=self.config.model
                )
            else:
                # 非流式输出
                response = self.llm.chat(
                    messages=messages,
                    model=self.config.model,
                    temperature=self.config.temperature
                )
                print(f"      [LLM] 响应: {len(response.content)} 字符, Tokens: {response.usage}")

                # 上报 token 使用
                if self.on_token_usage and response.usage:
                    prompt_tokens = response.usage.get("prompt_tokens", 0)
                    completion_tokens = response.usage.get("completion_tokens", 0)
                    # 兼容 Anthropic 的字段名
                    if not prompt_tokens and "input_tokens" in response.usage:
                        prompt_tokens = response.usage.get("input_tokens", 0)
                    if not completion_tokens and "output_tokens" in response.usage:
                        completion_tokens = response.usage.get("output_tokens", 0)
                    self.on_token_usage(prompt_tokens, completion_tokens)

                return response
        except Exception as e:
            error_msg = str(e)
            if "model" in error_msg.lower() and ("not exist" in error_msg.lower() or "不存在" in error_msg):
                raise RuntimeError(
                    f"LLM API Error: Model '{self.config.model}' not found. "
                    f"Please check the model name. Common models: gpt-4, gpt-3.5-turbo, "
                    f"claude-3-sonnet, glm-4, deepseek-chat"
                ) from e
            raise

    def call_llm_with_history(
        self,
        messages: List[Message],
        json_mode: bool = False
    ) -> LLMResponse:
        """带历史上下文的 LLM 调用"""
        # 确保第一条是 system
        if not messages or messages[0].role != "system":
            if self.config.system_prompt:
                messages.insert(0, Message(role="system", content=self.config.system_prompt))

        return self.llm.chat(
            messages=messages,
            model=self.config.model,
            temperature=self.config.temperature
        )

    def use_tool(self, tool_name: str, **kwargs) -> ToolResult:
        """使用工具"""
        if self.config.tools and tool_name not in self.config.tools:
            return ToolResult(
                False,
                "",
                f"Tool '{tool_name}' not allowed for this agent"
            )

        self.log(f"Using tool: {tool_name}", kwargs)
        return self.tools.execute(tool_name, **kwargs)

    @abstractmethod
    def execute(self, task: Task, context: Dict) -> Dict:
        """
        执行任务 - 子类必须实现

        Args:
            task: 要执行的任务
            context: 上下文信息（其他任务结果、项目配置等）

        Returns:
            执行结果字典
        """
        pass

    def get_work_summary(self) -> Dict:
        """获取工作摘要"""
        return {
            "agent_id": self.agent_id,
            "role": self.role,
            "tasks_completed": len([l for l in self.work_log if "completed" in l.get("action", "")]),
            "total_actions": len(self.work_log),
            "recent_actions": self.work_log[-5:] if self.work_log else []
        }
