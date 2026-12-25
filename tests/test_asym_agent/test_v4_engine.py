from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from asym_agent.core.engine import ReActEngine
from asym_agent.core.llm import AsyncLLMClient
from asym_agent.core.models import (
    AgentConfig,
    FunctionCall,
    Message,
    ModelEndpoint,
    Role,
    ToolCall,
)
from asym_agent.core.session import SessionStore
from asym_agent.tools.delegate import DelegateTaskTool
from asym_agent.tools.skills import ReadSkillTool, SkillRegistry


def test_parallel_read_only_tools_execute_concurrently_preserving_order():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            (ws / "a.txt").write_text("alpha\n", encoding="utf-8")
            (ws / "b.txt").write_text("beta\n", encoding="utf-8")
            (ws / "c.txt").write_text("gamma\n", encoding="utf-8")

            cfg = AgentConfig(
                orchestrator=ModelEndpoint(model="orch", base_url="http://mock/v1"),
                worker=ModelEndpoint(model="worker", base_url="http://mock/v1"),
                workspace=td,
                max_react_turns=3,
            )
            notes = []
            engine = ReActEngine(cfg, notify_callback=lambda m: notes.append(m))

            orig_dispatch = engine.registry.dispatch
            orig_batch = engine._dispatch_tool_calls
            batch_elapsed = 0.0

            async def slow_dispatch(name: str, args: dict) -> str:
                await asyncio.sleep(0.25)
                return await orig_dispatch(name, args)

            async def timed_batch(tool_calls):
                nonlocal batch_elapsed
                t0 = time.monotonic()
                res = await orig_batch(tool_calls)
                batch_elapsed = time.monotonic() - t0
                return res

            turn1 = Message(
                role=Role.ASSISTANT,
                content=None,
                tool_calls=[
                    ToolCall(id="r1", function=FunctionCall(name="read_file", arguments={"path": "a.txt"})),
                    ToolCall(id="r2", function=FunctionCall(name="read_file", arguments={"path": "b.txt"})),
                    ToolCall(id="r3", function=FunctionCall(name="read_file", arguments={"path": "c.txt"})),
                ],
            )
            turn2 = Message(role=Role.ASSISTANT, content="Leídos los 3 archivos.", tool_calls=None)

            with (
                patch.object(engine.registry, "dispatch", side_effect=slow_dispatch),
                patch.object(engine, "_dispatch_tool_calls", side_effect=timed_batch),
                patch.object(engine.orchestrator_client, "chat_react", new_callable=AsyncMock) as mock_react,
            ):
                mock_react.side_effect = [turn1, turn2]
                out = await engine.run("Lee los 3 archivos")

            assert "Leídos los 3 archivos." in out
            # 3 lecturas de 0.25s en paralelo deben tomar ~0.25s, nunca >= 0.75s secuenciales
            assert batch_elapsed < 0.55
            assert any("Lectura paralela" in n for n in notes)

            saved = engine.session_store.load()
            assert saved is not None
            tool_msgs = [m for m in saved.messages if m.role == Role.TOOL]
            assert [m.tool_call_id for m in tool_msgs] == ["r1", "r2", "r3"]
            assert "alpha" in tool_msgs[0].content
            assert "beta" in tool_msgs[1].content
            assert "gamma" in tool_msgs[2].content

    asyncio.run(_test())


def test_cancelled_run_flushes_clean_sanitized_session_and_resumes():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            cfg = AgentConfig(
                orchestrator=ModelEndpoint(model="orch", base_url="http://mock/v1"),
                worker=ModelEndpoint(model="worker", base_url="http://mock/v1"),
                workspace=td,
                max_react_turns=5,
            )
            engine1 = ReActEngine(cfg)

            t1 = Message(
                role=Role.ASSISTANT,
                content="Paso 1",
                tool_calls=[
                    ToolCall(
                        id="c1",
                        function=FunctionCall(
                            name="manage_tasks",
                            arguments={"action": "set", "tasks": [{"id": "1", "title": "Init", "status": "completed"}]},
                        ),
                    )
                ],
            )
            t2 = Message(
                role=Role.ASSISTANT,
                content="Paso 2 interrumpido",
                tool_calls=[
                    ToolCall(id="c2", function=FunctionCall(name="run_command", arguments={"command": "echo hi"})),
                ],
            )

            orig_dispatch = engine1.registry.dispatch

            async def interrupting_dispatch(name: str, args: dict) -> str:
                if name == "run_command":
                    raise asyncio.CancelledError()
                return await orig_dispatch(name, args)

            with (
                patch.object(engine1.registry, "dispatch", side_effect=interrupting_dispatch),
                patch.object(engine1.orchestrator_client, "chat_react", new_callable=AsyncMock) as m1,
            ):
                m1.side_effect = [t1, t2]
                with pytest.raises(asyncio.CancelledError):
                    await engine1.run("Objetivo interrumpible")

            # La sesión guardada debe preservar turno 1 y haber recortado el turno 2 inconcluso
            saved = SessionStore(Path(td)).load()
            assert saved is not None
            assert saved.turn == 1
            assert len(saved.tasks) == 1
            assert saved.messages[-1].role == Role.TOOL
            assert saved.messages[-1].tool_call_id == "c1"

            # Reanudar debe continuar limpiamente desde turno 2
            engine2 = ReActEngine(cfg)
            t2_ok = Message(role=Role.ASSISTANT, content="Completado tras interrupción.", tool_calls=None)
            with patch.object(engine2.orchestrator_client, "chat_react", new_callable=AsyncMock) as m2:
                m2.return_value = t2_ok
                res = await engine2.run("Ignorado", resume=True)
                assert res == "Completado tras interrupción."

    asyncio.run(_test())


def test_delegate_inline_json_validates_and_retries_without_output_path():
    async def _test():
        ep = ModelEndpoint(model="qwen-worker", base_url="http://localhost:11434/v1", api_key="mock")
        tool = DelegateTaskTool(ep, max_syntax_retries=2)

        with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
            mock_gen.side_effect = [
                "{invalid json",
                '<think>ok</think>\n```json\n{"status": "ok", "items": [1, 2]}\n```',
            ]
            out = await tool.execute(
                task_description="Extrae lista de items",
                output_format="json",
            )
            assert "RESULTADO DEL OBRERO TÁCTICO" in out
            assert mock_gen.await_count == 2
            # Se solicitó response_format json_object
            assert mock_gen.await_args_list[0].kwargs.get("response_format") == {"type": "json_object"}
            payload = out.split("---\n", 1)[1]
            parsed = json.loads(payload)
            assert parsed == {"status": "ok", "items": [1, 2]}

    asyncio.run(_test())


def test_llm_generate_text_falls_back_on_400_response_format():
    async def _test():
        bad_resp = MagicMock()
        bad_resp.status_code = 400
        bad_resp.aread = AsyncMock(return_value=b'{"error": "response_format not supported"}')

        bad_ctx = AsyncMock()
        bad_ctx.__aenter__.return_value = bad_resp
        bad_ctx.__aexit__.return_value = None

        async def ok_lines():
            yield 'data: {"choices":[{"delta":{"content":"{\\"a\\": 1}"}}]}'
            yield 'data: [DONE]'

        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.aiter_lines = ok_lines

        ok_ctx = AsyncMock()
        ok_ctx.__aenter__.return_value = ok_resp
        ok_ctx.__aexit__.return_value = None

        mock_client = AsyncMock()
        mock_client.stream = MagicMock(side_effect=[bad_ctx, ok_ctx])
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = None

        client = AsyncLLMClient(ModelEndpoint(model="local-gguf", base_url="http://mock/v1"))
        with patch("httpx.AsyncClient", return_value=mock_client):
            txt = await client.generate_text("sys", "usr", retries=2, response_format={"type": "json_object"})

        assert txt == '{"a": 1}'
        assert mock_client.stream.call_count == 2
        first_payload = mock_client.stream.call_args_list[0].kwargs["json"]
        second_payload = mock_client.stream.call_args_list[1].kwargs["json"]
        assert "response_format" in first_payload
        assert "response_format" not in second_payload

    asyncio.run(_test())


def test_builtin_multidomain_skills_discovered():
    async def _test():
        builtin = Path(__file__).resolve().parent.parent.parent / "asym_agent" / "skills"
        registry = SkillRegistry([builtin])
        for expected in ("web-dev", "api-backend", "debugging", "automation-ops"):
            assert expected in registry.skills
        tool = ReadSkillTool(registry)
        assert "Depuración" in await tool.execute("debugging")
        assert "APIs Verificadas" in await tool.execute("api-backend")
        assert "Automatización" in await tool.execute("automation-ops")

    asyncio.run(_test())
