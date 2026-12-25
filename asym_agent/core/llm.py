from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable, Dict, List, Optional
import httpx

from .models import FunctionCall, Message, ModelEndpoint, Role, ToolCall, ToolDefinition

logger = logging.getLogger("asym_agent.llm")


_RETRYABLE_STATUS_CODES = (429, 500, 502, 503, 504)
_RETRYABLE_TRANSPORT_ERRORS = (
    httpx.ConnectError,
    httpx.TimeoutException,
    httpx.RemoteProtocolError,
    httpx.ReadError,
)


class LLMError(Exception):
    """Excepción base para fallos de comunicación con el LLM."""
    pass


class LLMTruncationError(LLMError):
    """El modelo alcanzó el límite de max_tokens; conserva el texto parcial recibido."""

    def __init__(self, message: str, partial_text: str = ""):
        super().__init__(message)
        self.partial_text = partial_text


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
        self._shared_client: Optional[httpx.AsyncClient] = None
        self.usage_stats: Dict[str, int] = {
            "requests": 0,
            "retries": 0,
            "prompt_tokens": 0,
            "cached_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }

    def _record_usage(self, payload_obj: Any) -> None:
        if not isinstance(payload_obj, dict):
            return
        usage = payload_obj.get("usage")
        if not isinstance(usage, dict):
            return
        self.usage_stats["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        details = usage.get("prompt_tokens_details")
        cached = 0
        if isinstance(details, dict) and details.get("cached_tokens") is not None:
            cached = int(details.get("cached_tokens") or 0)
        elif usage.get("prompt_cache_hit_tokens") is not None:
            cached = int(usage.get("prompt_cache_hit_tokens") or 0)
        self.usage_stats["cached_tokens"] += cached
        self.usage_stats["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        self.usage_stats["total_tokens"] += int(usage.get("total_tokens") or 0)

    @staticmethod
    def _create_async_client(timeout: Any) -> httpx.AsyncClient:
        try:
            return httpx.AsyncClient(timeout=timeout)
        except (ValueError, httpx.InvalidURL):
            logger.warning("Entorno de proxy inválido (ej. NO_PROXY IPv6); usando trust_env=False en httpx.")
            return httpx.AsyncClient(timeout=timeout, trust_env=False)

    async def __aenter__(self) -> AsyncLLMClient:
        if self._shared_client is None or self._shared_client.is_closed:
            self._shared_client = self._create_async_client(self._timeout_config())
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._shared_client is not None and not self._shared_client.is_closed:
            await self._shared_client.aclose()
        self._shared_client = None

    def _timeout_config(self) -> httpx.Timeout:
        return httpx.Timeout(connect=15.0, read=self.timeout, write=30.0, pool=15.0)

    def _build_headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}" if self.api_key else "Bearer local",
        }

    @staticmethod
    def _extract_sse_data(line: str) -> Optional[str]:
        if not line or not line.startswith("data:"):
            return None
        return line[5:].strip()

    @staticmethod
    def _format_chunk_error(chunk: Dict[str, Any], url: str) -> tuple[str, bool]:
        err = chunk.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or str(err)
            code = err.get("code") or err.get("status")
            retryable = code in _RETRYABLE_STATUS_CODES or "rate" in str(msg).lower()
            return f"Error SSE desde {url} ({code}): {msg}", retryable
        return f"Error SSE desde {url}: {err}", False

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
            self.usage_stats["requests"] += 1
            if attempt > 0:
                self.usage_stats["retries"] += 1
            try:
                if self._shared_client is not None and not self._shared_client.is_closed:
                    resp = await self._shared_client.post(
                        url, headers=headers, json=payload, timeout=self.timeout
                    )
                else:
                    async with self._create_async_client(self.timeout) as client:
                        resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                if isinstance(data, dict) and data.get("error") and not data.get("choices"):
                    msg, retryable = self._format_chunk_error(data, url)
                    if retryable and attempt < retries - 1:
                        last_err = LLMError(msg)
                        await asyncio.sleep(1.5 * (attempt + 1))
                        continue
                    raise LLMError(msg)
                self._record_usage(data)
                return data
            except httpx.HTTPStatusError as e:
                last_err = e
                if e.response.status_code in _RETRYABLE_STATUS_CODES and attempt < retries - 1:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                raise LLMError(f"HTTP {e.response.status_code} desde {url}: {e.response.text}") from e
            except _RETRYABLE_TRANSPORT_ERRORS as e:
                last_err = e
                if attempt < retries - 1:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                raise LLMError(f"Fallo de conexión o timeout con {url}: {e}") from e
            except LLMError:
                raise
            except ValueError as e:
                last_err = e
                if attempt < retries - 1:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                raise LLMError(f"Respuesta JSON inválida desde {url}: {e}") from e
            except Exception as e:
                raise LLMError(f"Error inesperado al contactar {url}: {e}") from e

        raise LLMError(f"Reintentos agotados ({retries}) para {url}: {last_err}")

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        retries: int = 3,
        response_format: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Generación directa texto a texto vía streaming SSE (ideal para workers locales como Ollama/llama.cpp).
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
        if response_format is not None:
            payload["response_format"] = response_format

        timeout_cfg = self._timeout_config()
        last_err: Optional[Exception] = None

        for attempt in range(retries):
            self.usage_stats["requests"] += 1
            if attempt > 0:
                self.usage_stats["retries"] += 1
            parts: List[str] = []
            saw_done = False
            finish_reason: Optional[str] = None
            try:
                if self._shared_client is not None and not self._shared_client.is_closed:
                    stream_ctx = self._shared_client.stream(
                        "POST", url, headers=headers, json=dict(payload), timeout=timeout_cfg
                    )
                    client_ctx = None
                else:
                    client_ctx = self._create_async_client(timeout_cfg)
                    client = await client_ctx.__aenter__()
                    stream_ctx = client.stream("POST", url, headers=headers, json=dict(payload))

                try:
                    async with stream_ctx as resp:
                        if resp.status_code >= 400:
                            body = await resp.aread()
                            msg = f"HTTP {resp.status_code} desde {url}: {body.decode('utf-8', errors='replace')}"
                            if resp.status_code in (400, 422) and "response_format" in payload and attempt < retries - 1:
                                logger.info("Endpoint %s rechazó response_format; reintentando sin él.", self.model)
                                payload.pop("response_format", None)
                                last_err = LLMError(msg)
                                continue
                            if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < retries - 1:
                                last_err = LLMError(msg)
                                await asyncio.sleep(1.5 * (attempt + 1))
                                continue
                            raise LLMError(msg)

                        async for line in resp.aiter_lines():
                            data_str = self._extract_sse_data(line)
                            if data_str is None:
                                continue
                            if data_str == "[DONE]":
                                saw_done = True
                                break
                            try:
                                chunk = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            if isinstance(chunk, dict) and chunk.get("error") and not chunk.get("choices"):
                                msg, retryable = self._format_chunk_error(chunk, url)
                                if retryable and not parts and attempt < retries - 1:
                                    raise httpx.RemoteProtocolError(msg)
                                raise LLMError(msg)
                            self._record_usage(chunk)
                            choices = chunk.get("choices") or []
                            if not choices:
                                continue
                            if choices[0].get("finish_reason"):
                                finish_reason = choices[0]["finish_reason"]
                            delta = choices[0].get("delta") or {}
                            txt = delta.get("content")
                            if txt:
                                parts.append(txt)
                finally:
                    if client_ctx is not None:
                        await client_ctx.__aexit__(None, None, None)

                if finish_reason == "length":
                    raise LLMTruncationError(
                        f"Salida del worker truncada por límite de max_tokens ({self.max_tokens}) en {self.model}.",
                        partial_text="".join(parts),
                    )
                if not saw_done and not parts and attempt < retries - 1:
                    last_err = LLMError(f"Stream vacío/cerrado sin [DONE] desde {url}")
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                if not saw_done and finish_reason is None:
                    logger.warning("Stream de worker %s terminó sin marcador [DONE].", self.model)
                return "".join(parts)
            except LLMError:
                raise
            except _RETRYABLE_TRANSPORT_ERRORS as e:
                last_err = e
                if not parts and attempt < retries - 1:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                raise LLMError(f"Fallo de conexión o timeout con {url}: {e}") from e
            except Exception as e:
                raise LLMError(f"Error inesperado al contactar {url}: {e}") from e

        raise LLMError(f"Reintentos agotados ({retries}) para {url}: {last_err}")

    @staticmethod
    def _parse_tool_calls(raw_tool_calls: Optional[List[Dict[str, Any]]]) -> Optional[List[ToolCall]]:
        if not raw_tool_calls:
            return None
        parsed_tool_calls: List[ToolCall] = []
        for idx, tc in enumerate(raw_tool_calls):
            tc_id = tc.get("id") or f"call_default_{idx}"
            fn_data = tc.get("function", {})
            fn_name = fn_data.get("name", "")
            raw_args = fn_data.get("arguments", "{}")
            if isinstance(raw_args, str):
                try:
                    loaded = json.loads(raw_args) if raw_args.strip() else {}
                except json.JSONDecodeError:
                    loaded = {"_raw_malformed": raw_args}
            else:
                loaded = {} if raw_args is None else raw_args

            if isinstance(loaded, dict):
                parsed_args = loaded
            else:
                parsed_args = {"_raw_non_dict": loaded}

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
                choice = data["choices"][0]
                choice_msg = choice["message"]
                finish_reason = choice.get("finish_reason")
                if finish_reason == "length":
                    logger.warning("Respuesta no-streaming de %s truncada por max_tokens.", self.model)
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

        retries = 3
        timeout_cfg = self._timeout_config()
        last_err: Optional[Exception] = None

        for attempt in range(retries):
            self.usage_stats["requests"] += 1
            if attempt > 0:
                self.usage_stats["retries"] += 1
            content_parts: List[str] = []
            tc_acc: Dict[int, Dict[str, Any]] = {}
            emitted_any = False
            saw_done = False
            finish_reason: Optional[str] = None
            try:
                if self._shared_client is not None and not self._shared_client.is_closed:
                    stream_ctx = self._shared_client.stream(
                        "POST", url, headers=headers, json=payload, timeout=timeout_cfg
                    )
                    client_ctx = None
                else:
                    client_ctx = self._create_async_client(timeout_cfg)
                    client = await client_ctx.__aenter__()
                    stream_ctx = client.stream("POST", url, headers=headers, json=payload)

                try:
                    async with stream_ctx as resp:
                        if resp.status_code >= 400:
                            body = await resp.aread()
                            msg = f"HTTP {resp.status_code} desde {url}: {body.decode('utf-8', errors='replace')}"
                            if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < retries - 1:
                                last_err = LLMError(msg)
                                await asyncio.sleep(1.5 * (attempt + 1))
                                continue
                            raise LLMError(msg)

                        async for line in resp.aiter_lines():
                            data_str = self._extract_sse_data(line)
                            if data_str is None:
                                continue
                            if data_str == "[DONE]":
                                saw_done = True
                                break
                            try:
                                chunk = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue

                            if isinstance(chunk, dict) and chunk.get("error") and not chunk.get("choices"):
                                msg, retryable = self._format_chunk_error(chunk, url)
                                if retryable and not emitted_any and attempt < retries - 1:
                                    raise httpx.RemoteProtocolError(msg)
                                raise LLMError(msg)

                            self._record_usage(chunk)
                            choices = chunk.get("choices") or []
                            if not choices:
                                continue
                            if choices[0].get("finish_reason"):
                                finish_reason = choices[0]["finish_reason"]
                            delta = choices[0].get("delta") or {}

                            text_delta = delta.get("content")
                            if text_delta:
                                emitted_any = True
                                content_parts.append(text_delta)
                                on_token(text_delta)

                            for tc_delta in delta.get("tool_calls") or []:
                                idx = tc_delta.get("index")
                                if idx is None:
                                    idx = (max(tc_acc.keys(), default=-1) + 1) if tc_delta.get("id") else max(tc_acc.keys(), default=0)
                                entry = tc_acc.setdefault(
                                    idx,
                                    {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                                )
                                if tc_delta.get("id"):
                                    entry["id"] = tc_delta["id"]
                                fn_delta = tc_delta.get("function") or {}
                                if fn_delta.get("name"):
                                    if entry["function"]["name"] != fn_delta["name"]:
                                        entry["function"]["name"] += fn_delta["name"]
                                if fn_delta.get("arguments"):
                                    entry["function"]["arguments"] += fn_delta["arguments"]
                finally:
                    if client_ctx is not None:
                        await client_ctx.__aexit__(None, None, None)

                if not saw_done and not content_parts and not tc_acc and attempt < retries - 1:
                    last_err = LLMError(f"Stream vacío/cerrado sin [DONE] desde {url}")
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue

                if finish_reason == "length":
                    logger.warning("Respuesta streaming de %s truncada por max_tokens.", self.model)
                    if not tc_acc:
                        content_parts.append("\n\n[ADVERTENCIA: respuesta truncada por max_tokens]")

                full_content = "".join(content_parts) if content_parts else None
                raw_tcs = [tc_acc[i] for i in sorted(tc_acc.keys())] if tc_acc else None
                parsed_tcs = self._parse_tool_calls(raw_tcs)
                if finish_reason == "length" and parsed_tcs and any(
                    "_raw_malformed" in tc.function.arguments for tc in parsed_tcs
                ):
                    raise LLMError("Tool call truncado por límite de max_tokens en streaming.")

                return Message(
                    role=Role.ASSISTANT,
                    content=full_content,
                    tool_calls=parsed_tcs,
                )
            except LLMError:
                raise
            except _RETRYABLE_TRANSPORT_ERRORS as e:
                last_err = e
                if not emitted_any and attempt < retries - 1:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                raise LLMError(f"Fallo de conexión/timeout en streaming hacia {url}: {e}") from e
            except Exception as e:
                raise LLMError(f"Error inesperado en streaming hacia {url}: {e}") from e

        raise LLMError(f"Reintentos agotados ({retries}) en streaming hacia {url}: {last_err}")
