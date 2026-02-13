"""
Multi-Agent Framework for Software Development
基于 Cursor Scaling Agents 架构
"""

from .core.llm_client import (
    BaseLLMClient,
    OpenAIClient,
    AnthropicClient,
    ThirdPartyLLMClient,
    MockLLMClient,
    Message,
    LLMResponse
)
from .core.tools import (
    ToolRegistry,
    FileTool,
    CommandTool,
    CodeCheckerTool,
    ToolResult
)
from .core.task_manager import TaskManager, Task, TaskStatus, Bug, BugStatus, BugTracker
from .core.agent import BaseAgent, AgentConfig
from .agents.planner import PlannerAgent
from .agents.developer import DeveloperAgent
from .agents.judge import JudgeAgent
from .workflow import MultiAgentWorkflow

__version__ = "0.1.0"
__all__ = [
    # LLM Clients
    "BaseLLMClient",
    "OpenAIClient",
    "AnthropicClient",
    "ThirdPartyLLMClient",
    "MockLLMClient",
    "Message",
    "LLMResponse",
    # Tools
    "ToolRegistry",
    "FileTool",
    "CommandTool",
    "CodeCheckerTool",
    "ToolResult",
    # Task Management
    "TaskManager",
    "Task",
    "TaskStatus",
    "Bug",
    "BugStatus",
    "BugTracker",
    # Agents
    "BaseAgent",
    "AgentConfig",
    "PlannerAgent",
    "DeveloperAgent",
    "JudgeAgent",
    # Workflow
    "MultiAgentWorkflow",
]
