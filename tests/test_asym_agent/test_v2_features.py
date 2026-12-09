from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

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
from asym_agent.tools.skills import ReadSkillTool, SkillRegistry
from asym_agent.tools.tasks import TaskTrackerTool


def test_skill_registry_discovery_and_read():
    async def _test():
        builtin = Path(__file__).resolve().parent.parent.parent / "asym_agent" / "skills"
        registry = SkillRegistry([builtin])
        assert "web-dev" in registry.skills
        assert "web-dev:" in registry.catalog_summary()

        tool = ReadSkillTool(registry)
        content = await tool.execute("web-dev")
        assert "Verificación Empírica Obligatoria" in content

        missing = await tool.execute("inexistente")
        assert "ERROR: Skill 'inexistente' no encontrado" in missing

    asyncio.run(_test())


def test_task_tracker_lifecycle():
    async def _test():
        tracker = TaskTrackerTool()
        res1 = await tracker.execute(
            action="set",
            tasks=[
                {"id": "t1", "title": "Crear HTML", "status": "in_progress"},
                {"id": "t2", "title": "Enlazar JS", "status": "pending"},
            ],
        )
        assert "2 tareas" in res1
        assert "[~] t1: Crear HTML" in tracker.format_for_context()

        res2 = await tracker.execute(action="update", task_id="t1", status="completed")
        assert "[x] t1: Crear HTML" in res2

        bad = await tracker.execute(action="update", task_id="t99", status="completed")
        assert "ERROR: No existe la tarea 't99'" in bad

    asyncio.run(_test())


def test_session_store_and_resume():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            cfg = AgentConfig(
                orchestrator=ModelEndpoint(model="orch", base_url="http://mock/v1"),
                worker=ModelEndpoint(model="worker", base_url="http://mock/v1"),
                workspace=td,
                max_react_turns=5,
            )
            engine1 = ReActEngine(cfg)

            turn1_msg = Message(
                role=Role.ASSISTANT,
                content="Creando tarea",
                tool_calls=[
                    ToolCall(
                        id="c1",
                        function=FunctionCall(
                            name="manage_tasks",
                            arguments={
                                "action": "set",
                                "tasks": [{"id": "1", "title": "Paso 1", "status": "completed"}],
                            },
                        ),
                    )
                ],
            )
            # Simulamos que tras el turno 1 falla la red en el turno 2
            with patch.object(engine1.orchestrator_client, "chat_react", new_callable=AsyncMock) as m1:
                m1.side_effect = [turn1_msg, RuntimeError("Corte de red simulado")]
                out1 = await engine1.run("Proyecto resumible")
                assert "Error en llamada al Orquestador" in out1

            assert (Path(td) / ".asym_session.json").exists()

            # Nueva instancia reanuda desde el turno 2
            engine2 = ReActEngine(cfg)
            turn2_msg = Message(role=Role.ASSISTANT, content="Recuperado y completado.", tool_calls=None)
            with patch.object(engine2.orchestrator_client, "chat_react", new_callable=AsyncMock) as m2:
                m2.return_value = turn2_msg
                out2 = await engine2.run("Ignorado al reanudar", resume=True)
                assert out2 == "Recuperado y completado."
                assert len(engine2.task_tracker.tasks) == 1
                assert engine2.task_tracker.tasks[0].title == "Paso 1"

    asyncio.run(_test())


def test_llm_streaming_sse_tool_assembly():
    """Prueba de fuego del parser SSE: ensambla texto + tool_calls fragmentados en múltiples chunks."""
    async def _test():
        sse_lines = [
            'data: {"choices":[{"delta":{"content":"Hola "}}]}',
            'data: {"choices":[{"delta":{"content":"mundo."}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_abc","function":{"name":"read_","arguments":"{\\"path\\":"}}]}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"file","arguments":" \\"index.html\\"}"}}]}}]}',
            'data: {"choices":[]}',
            'data: [DONE]',
        ]

        async def mock_aiter_lines():
            for line in sse_lines:
                yield line

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.aiter_lines = mock_aiter_lines

        mock_stream_ctx = AsyncMock()
        mock_stream_ctx.__aenter__.return_value = mock_resp
        mock_stream_ctx.__aexit__.return_value = None

        mock_client = AsyncMock()
        mock_client.stream = MagicMock(return_value=mock_stream_ctx)
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = None

        tokens = []
        client = AsyncLLMClient(ModelEndpoint(model="deepseek-chat", base_url="http://mock/v1"))
        with patch("httpx.AsyncClient", return_value=mock_client):
            msg = await client.chat_react(
                [Message(role=Role.USER, content="hola")],
                tools=[],
                on_token=lambda t: tokens.append(t),
            )

        assert "".join(tokens) == "Hola mundo."
        assert msg.content == "Hola mundo."
        assert msg.tool_calls is not None
        assert len(msg.tool_calls) == 1
        assert msg.tool_calls[0].id == "call_abc"
        assert msg.tool_calls[0].function.name == "read_file"
        assert msg.tool_calls[0].function.arguments == {"path": "index.html"}

    asyncio.run(_test())
