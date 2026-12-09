from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable, Dict, List, Optional
import httpx

from .models import FunctionCall, Message, ModelEndpoint, Role, ToolCall, ToolDefinition

logger = logging.getLogger("asym_agent.llm")


class LLMError(Exception):
    """Excepción base para fallos de comunicación con el LLM."""
    pass


class AsyncLLMClient:
    """Cliente asíncrono con soporte de streaming SSE para LLMs compatibles con OpenAI."""

    def __init__(self, endpoint: ModelEndpoint):
        self.endpoint = endpoint
        self.base_url = endpoint.base_url.rstrip("/")
        self.model = endpoint.model
        self.api_key = endpoint.api_key
        self.temperature = endpoint.temperature
        self.max_tokens = endpoint.max_tokens
        self.timeout = endpoint.timeout

    def _build_headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}" if self.api_key else "Bearer local",
        }

    async def _post_chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        retries: int = 3,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/chat/completions"
        headers = self._build_headers()
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        last_err: Optional[Exception] = None
        for attempt in range(retries):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(url, headers=headers, json=payload)
                    resp.raise_for_status()
                    return resp.json()
            except httpx.HTTPStatusError as e:
                last_err = e
                if e.response.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                raise LLMError(f"HTTP {e.response.status_code} desde {url}: {e.response.text}") from e
            except (httpx.ConnectError, httpx.TimeoutException) as e:
                last_err = e
                if attempt < retries - 1:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                raise LLMError(f"Fallo de conexión o timeout con {url}: {e}") from e
            except Exception as e:
                raise LLMError(f"Error inesperado al contactar {url}: {e}") from e

        raise LLMError(f"Reintentos agotados ({retries}) para {url}: {last_err}")

    async def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        """
        Generación directa texto a texto vía streaming SSE (ideal para workers locales como Ollama).
        Al usar streaming, el timeout aplica por inactividad entre tokens y no por duración total.
        """
        url = f"{self.base_url}/chat/completions"
        headers = self._build_headers()
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": True,
        }

        parts: List[str] = []
        try:
            timeout_cfg = httpx.Timeout(connect=15.0, read=self.timeout, write=30.0, pool=15.0)
            async with httpx.AsyncClient(timeout=timeout_cfg) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code >= 400:
                        body = await resp.aread()
                        raise LLMError(f"HTTP {resp.status_code} desde {url}: {body.decode('utf-8', errors='replace')}")
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data: "):
                            continue
                        data_str = line[6:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        txt = delta.get("content")
                        if txt:
                            parts.append(txt)
            return "".join(parts)
        except LLMError:
            raise
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise LLMError(f"Fallo de conexión o timeout con {url}: {e}") from e
        except Exception as e:
            raise LLMError(f"Error inesperado al contactar {url}: {e}") from e

    @staticmethod
    def _parse_tool_calls(raw_tool_calls: Optional[List[Dict[str, Any]]]) -> Optional[List[ToolCall]]:
        if not raw_tool_calls:
            return None
        parsed_tool_calls: List[ToolCall] = []
        for tc in raw_tool_calls:
            tc_id = tc.get("id") or "call_default"
            fn_data = tc.get("function", {})
            fn_name = fn_data.get("name", "")
            raw_args = fn_data.get("arguments", "{}")
            if isinstance(raw_args, str):
                try:
                    parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                except json.JSONDecodeError:
                    parsed_args = {"_raw_malformed": raw_args}
            else:
                parsed_args = raw_args or {}

            parsed_tool_calls.append(
                ToolCall(
                    id=tc_id,
                    function=FunctionCall(name=fn_name, arguments=parsed_args),
                )
            )
        return parsed_tool_calls

    async def chat_react(
        self,
        messages: List[Message],
        tools: List[ToolDefinition],
        on_token: Optional[Callable[[str], None]] = None,
    ) -> Message:
        """
        Paso ReAct con soporte de streaming SSE.
        Si 'on_token' se proporciona, hace streaming token a token y ensambla tool_calls por índice.
        """
        wire_messages = [m.to_llm_dict() for m in messages]
        wire_tools = [t.to_openai_schema() for t in tools] if tools else None

        if on_token is None:
            data = await self._post_chat(wire_messages, tools=wire_tools)
            try:
                choice_msg = data["choices"][0]["message"]
                return Message(
                    role=Role.ASSISTANT,
                    content=choice_msg.get("content"),
                    tool_calls=self._parse_tool_calls(choice_msg.get("tool_calls")),
                )
            except (KeyError, IndexError) as e:
                raise LLMError(f"Estructura inválida en respuesta LLM: {data}") from e

        # Streaming SSE
        url = f"{self.base_url}/chat/completions"
        headers = self._build_headers()
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": wire_messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": True,
        }
        if wire_tools:
            payload["tools"] = wire_tools
            payload["tool_choice"] = "auto"

        content_parts: List[str] = []
        tc_acc: Dict[int, Dict[str, Any]] = {}

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code >= 400:
                        body = await resp.aread()
                        raise LLMError(f"HTTP {resp.status_code} desde {url}: {body.decode('utf-8', errors='replace')}")

                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data: "):
                            continue
                        data_str = line[6:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue

                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}

                        text_delta = delta.get("content")
                        if text_delta:
                            content_parts.append(text_delta)
                            on_token(text_delta)

                        for tc_delta in delta.get("tool_calls") or []:
                            idx = tc_delta.get("index", 0)
                            entry = tc_acc.setdefault(
                                idx,
                                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                            )
                            if tc_delta.get("id"):
                                entry["id"] = tc_delta["id"]
                            fn_delta = tc_delta.get("function") or {}
                            if fn_delta.get("name"):
                                entry["function"]["name"] += fn_delta["name"]
                            if fn_delta.get("arguments"):
                                entry["function"]["arguments"] += fn_delta["arguments"]

        except LLMError:
            raise
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise LLMError(f"Fallo de conexión/timeout en streaming hacia {url}: {e}") from e
        except Exception as e:
            raise LLMError(f"Error inesperado en streaming hacia {url}: {e}") from e

        full_content = "".join(content_parts) if content_parts else None
        raw_tcs = [tc_acc[i] for i in sorted(tc_acc.keys())] if tc_acc else None
        return Message(
            role=Role.ASSISTANT,
            content=full_content,
            tool_calls=self._parse_tool_calls(raw_tcs),
        )
