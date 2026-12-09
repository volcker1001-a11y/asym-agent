from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest

from asym_agent.core.engine import ReActEngine
from asym_agent.core.models import (
    AgentConfig,
    FunctionCall,
    Message,
    ModelEndpoint,
    Role,
    ToolCall,
)


@pytest.fixture
def test_config():
    with tempfile.TemporaryDirectory() as td:
        yield AgentConfig(
            orchestrator=ModelEndpoint(model="test-orch", base_url="http://mock-orch/v1"),
            worker=ModelEndpoint(model="test-worker", base_url="http://mock-worker/v1"),
            workspace=td,
            max_react_turns=3,
        )


def test_react_engine_full_lifecycle(test_config):
    """Prueba de ciclo completo ReAct bajo fuego: Turno 1 (write), Turno 2 (run), Turno 3 (finalizar)."""
    async def _test():
        notifications = []
        engine = ReActEngine(test_config, notify_callback=lambda msg: notifications.append(msg))

        msg_turn1 = Message(
            role=Role.ASSISTANT,
            content="Voy a escribir el archivo math_lib.py",
            tool_calls=[
                ToolCall(
                    id="call-1",
                    function=FunctionCall(
                        name="write_file",
                        arguments={"path": "math_lib.py", "content": "def add(a, b): return a + b\n"},
                    ),
                )
            ],
        )
        msg_turn2 = Message(
            role=Role.ASSISTANT,
            content="Ahora verificaré el archivo con python",
            tool_calls=[
                ToolCall(
                    id="call-2",
                    function=FunctionCall(
                        name="run_command",
                        arguments={"command": "python -c \"import math_lib; assert math_lib.add(2, 3) == 5\""},
                    ),
                )
            ],
        )
        msg_turn3 = Message(
            role=Role.ASSISTANT,
            content="El módulo math_lib ha sido creado y verificado con éxito.",
            tool_calls=None,
        )

        with patch.object(engine.orchestrator_client, "chat_react", new_callable=AsyncMock) as mock_react:
            mock_react.side_effect = [msg_turn1, msg_turn2, msg_turn3]

            final_out = await engine.run("Implementa y verifica función de suma.")

            assert "El módulo math_lib ha sido creado y verificado con éxito." in final_out
            assert mock_react.await_count == 3

            # Verificar efecto colateral en disco
            ws = Path(test_config.workspace)
            assert (ws / "math_lib.py").exists()
            assert "def add(a, b)" in (ws / "math_lib.py").read_text(encoding="utf-8")

    asyncio.run(_test())


def test_react_engine_max_turns_cutoff(test_config):
    """Verifica que el bucle se corta limpiamente si el modelo no para de invocar tools."""
    async def _test():
        engine = ReActEngine(test_config)

        infinite_tool_msg = Message(
            role=Role.ASSISTANT,
            content="Sigo pensando...",
            tool_calls=[
                ToolCall(
                    id="call-inf",
                    function=FunctionCall(name="read_file", arguments={"path": "inexistente.txt"}),
                )
            ],
        )

        with patch.object(engine.orchestrator_client, "chat_react", new_callable=AsyncMock) as mock_react:
            mock_react.return_value = infinite_tool_msg

            res = await engine.run("Bucle sin fin")
            assert f"Se alcanzó el límite máximo de {test_config.max_react_turns} turnos ReAct" in res
            assert mock_react.await_count == test_config.max_react_turns

    asyncio.run(_test())


def test_message_to_llm_dict_valid_json():
    """Verifica que tool_calls.function.arguments se serialice como JSON estricto, no repr() de Python."""
    msg = Message(
        role=Role.ASSISTANT,
        content=None,
        tool_calls=[
            ToolCall(
                id="call-json",
                function=FunctionCall(
                    name="write_file",
                    arguments={"path": "a.py", "content": "print('hola')"},
                ),
            )
        ],
    )
    wire = msg.to_llm_dict()
    args_str = wire["tool_calls"][0]["function"]["arguments"]
    parsed = json.loads(args_str)
    assert parsed == {"path": "a.py", "content": "print('hola')"}


def test_react_context_compaction():
    """Verifica que salidas antiguas de tools se compactan preservando tool_call_id y los turnos recientes."""
    msgs = [
        Message(role=Role.SYSTEM, content="sys"),
        Message(role=Role.USER, content="obj"),
        Message(role=Role.ASSISTANT, content="t1", tool_calls=[ToolCall(id="c1", function=FunctionCall(name="read_file", arguments={"path": "a"}))]),
        Message(role=Role.TOOL, tool_call_id="c1", content="X" * 1000),
        Message(role=Role.ASSISTANT, content="t2", tool_calls=[ToolCall(id="c2", function=FunctionCall(name="read_file", arguments={"path": "b"}))]),
        Message(role=Role.TOOL, tool_call_id="c2", content="Y" * 1000),
        Message(role=Role.ASSISTANT, content="t3"),
        Message(role=Role.USER, content="reciente"),
    ]
    compacted = ReActEngine._compact_messages(msgs, keep_recent=4, max_old_chars=300)
    assert len(compacted) == len(msgs)
    # El tool antiguo (índice 3) debe estar compactado y conservar su tool_call_id
    assert "Salida antigua compactada (1000 chars)" in compacted[3].content
    assert compacted[3].tool_call_id == "c1"
    # El tool reciente (índice 5) debe mantenerse íntegro
    assert compacted[5].content == "Y" * 1000


