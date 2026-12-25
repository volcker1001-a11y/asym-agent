from __future__ import annotations

import json
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class Role(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class FunctionCall(BaseModel):
    name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)


class ToolCall(BaseModel):
    id: str
    type: str = "function"
    function: FunctionCall


class Message(BaseModel):
    role: Role
    content: Optional[str] = None
    tool_calls: Optional[List[ToolCall]] = None
    tool_call_id: Optional[str] = None

    def to_llm_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {"role": self.role.value}
        if self.content is not None:
            d["content"] = self.content
        elif self.role == Role.ASSISTANT and not self.tool_calls:
            d["content"] = ""
        if self.tool_calls:
            d["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": tc.type,
                    "function": {
                        "name": tc.function.name,
                        "arguments": (
                            tc.function.arguments
                            if isinstance(tc.function.arguments, str)
                            else json.dumps(tc.function.arguments, ensure_ascii=False)
                        ),
                    },
                }
                for tc in self.tool_calls
            ]
        if self.tool_call_id:
            d["tool_call_id"] = self.tool_call_id
        return d


class ToolDefinition(BaseModel):
    name: str
    description: str
    parameters: Dict[str, Any]

    def to_openai_schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ModelEndpoint(BaseModel):
    model: str
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    temperature: float = 0.2
    max_tokens: int = 8192
    timeout: float = 120.0


class AgentConfig(BaseModel):
    orchestrator: ModelEndpoint = Field(
        default_factory=lambda: ModelEndpoint(
            model="deepseek-chat",
            base_url="https://api.deepseek.com/v1",
            temperature=0.2,
            max_tokens=8192,
            timeout=120.0,
        )
    )
    worker: ModelEndpoint = Field(
        default_factory=lambda: ModelEndpoint(
            model="qwen2.5-coder:7b",
            base_url="http://localhost:11434/v1",
            temperature=0.1,
            api_key="ollama",
            max_tokens=8192,
            timeout=300.0,
        )
    )
    workspace: str = "."
    max_react_turns: int = 15
    strict_delegation: bool = True
    write_file_max_lines: int = 40
    verify_after_write: bool = True
