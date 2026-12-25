from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from asym_agent.core.engine import ReActEngine
from asym_agent.core.llm import AsyncLLMClient, LLMTruncationError
from asym_agent.core.models import (
    AgentConfig,
    FunctionCall,
    Message,
    ModelEndpoint,
    Role,
    ToolCall,
)
from asym_agent.core.session import SessionData, SessionStore
from asym_agent.tools.delegate import DelegateTaskTool


def test_system_prefix_remains_byte_identical_across_turns():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            cfg = AgentConfig(
                orchestrator=ModelEndpoint(model="orch", base_url="http://mock/v1"),
                worker=ModelEndpoint(model="worker", base_url="http://mock/v1"),
                workspace=td,
                max_react_turns=4,
            )
            engine = ReActEngine(cfg)
            seen_systems = []
            seen_tails = []

            async def fake_chat(messages, tools=None, on_token=None):
                seen_systems.append(messages[0].content)
                seen_tails.append((messages[-1].role, messages[-1].content or ""))
                idx = len(seen_systems)
                if idx == 1:
                    return Message(
                        role=Role.ASSISTANT,
                        content="Creo tareas",
                        tool_calls=[
                            ToolCall(
                                id="t1",
                                function=FunctionCall(
                                    name="manage_tasks",
                                    arguments={
                                        "action": "set",
                                        "tasks": [{"id": "1", "title": "Paso 1", "status": "in_progress"}],
                                    },
                                ),
                            )
                        ],
                    )
                if idx == 2:
                    return Message(
                        role=Role.ASSISTANT,
                        content="Listo",
                        tool_calls=[
                            ToolCall(id="t2", function=FunctionCall(name="list_dir", arguments={"path": "."}))
                        ],
                    )
                return Message(role=Role.ASSISTANT, content="Hecho.", tool_calls=None)

            with patch.object(engine.orchestrator_client, "chat_react", side_effect=fake_chat):
                out = await engine.run("Prueba prefijo estable")

            assert out == "Hecho."
            assert len(seen_systems) == 3
            # messages[0] 100% idéntico byte a byte en los 3 turnos
            assert seen_systems[0] == seen_systems[1] == seen_systems[2]
            # Turno 2 justo tras manage_tasks no duplica recordatorio; Turno 3 tras list_dir sí lo añade al final
            assert "RECORDATORIO DE TAREAS" not in seen_tails[1][1]
            assert seen_tails[2][0] == Role.USER
            assert "RECORDATORIO DE TAREAS" in seen_tails[2][1]

    asyncio.run(_test())


def test_immediate_pruning_on_completed_delegate_and_rejected_write_file():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            cfg = AgentConfig(
                orchestrator=ModelEndpoint(model="orch", base_url="http://mock/v1"),
                worker=ModelEndpoint(model="worker", base_url="http://mock/v1"),
                workspace=td,
                max_react_turns=4,
                write_file_max_lines=10,
            )
            engine = ReActEngine(cfg)
            long_task = "Crea módulo completo con múltiples utilidades. " + ("X" * 500)
            long_ctx = "Firmas previas: " + ("Y" * 400)
            long_write = "\n".join(f"line_{i} = {i}" for i in range(25))

            turn1 = Message(
                role=Role.ASSISTANT,
                content=None,
                tool_calls=[
                    ToolCall(
                        id="w1",
                        function=FunctionCall(name="write_file", arguments={"path": "big.py", "content": long_write}),
                    ),
                    ToolCall(
                        id="d1",
                        function=FunctionCall(
                            name="delegate_task",
                            arguments={
                                "output_path": "mod.py",
                                "task_description": long_task,
                                "context_snippet": long_ctx,
                            },
                        ),
                    ),
                ],
            )
            turn2 = Message(role=Role.ASSISTANT, content="Terminado.", tool_calls=None)

            seen_turn2_wire = []

            async def fake_chat(messages, tools=None, on_token=None):
                if not seen_turn2_wire and len(messages) > 2:
                    seen_turn2_wire.extend(messages)
                    return turn2
                return turn1

            with (
                patch.object(engine.delegate_tool._client, "generate_text", new_callable=AsyncMock) as mock_gen,
                patch.object(engine.orchestrator_client, "chat_react", side_effect=fake_chat),
            ):
                mock_gen.return_value = "def ok():\n    return 1\n"
                res = await engine.run("Delegar mod.py")

            assert res == "Terminado."
            # En el mismo turno 2 (sin esperar a keep_recent), los argumentos pesados ya llegaron podados
            assistant_hist = seen_turn2_wire[2]
            assert assistant_hist.role == Role.ASSISTANT
            w_args = assistant_hist.tool_calls[0].function.arguments
            d_args = assistant_hist.tool_calls[1].function.arguments
            assert "rechazado por límite de líneas" in w_args["content"]
            assert "Delegación cumplida -> mod.py" in d_args["task_description"]
            assert "Contexto podado" in d_args["context_snippet"]
            assert d_args["output_path"] == "mod.py"

    asyncio.run(_test())


def test_run_command_compaction_preserves_exit_code_and_tail_verdict():
    noisy_pytest = (
        "EXIT_CODE: 0\n\nSTDOUT:\n"
        + ("Using cached package foo...\n" * 40)
        + "209 passed in 0.25s"
    )
    msgs = [
        Message(role=Role.SYSTEM, content="sys"),
        Message(role=Role.USER, content="obj"),
        Message(
            role=Role.ASSISTANT,
            content="corro tests",
            tool_calls=[ToolCall(id="c1", function=FunctionCall(name="run_command", arguments={"command": "pytest"}))],
        ),
        Message(role=Role.TOOL, tool_call_id="c1", content=noisy_pytest),
        Message(role=Role.ASSISTANT, content="t2"),
        Message(role=Role.USER, content="u2"),
        Message(role=Role.ASSISTANT, content="t3"),
        Message(role=Role.USER, content="u3"),
    ]
    compacted = ReActEngine._compact_messages(msgs, keep_recent=4, max_old_chars=300)
    stub = compacted[3].content or ""
    assert "Salida antigua compactada" in stub
    assert "EXIT_CODE: 0" in stub
    assert "209 passed in 0.25s" in stub


def test_multi_delegation_wire_payload_drops_below_20k_chars():
    msgs = [
        Message(role=Role.SYSTEM, content="S" * 2400),
        Message(role=Role.USER, content="U" * 1200),
    ]
    for idx in range(5):
        a_msg = Message(
            role=Role.ASSISTANT,
            content="Delegando módulo",
            tool_calls=[
                ToolCall(
                    id=f"d{idx}",
                    function=FunctionCall(
                        name="delegate_task",
                        arguments={
                            "output_path": f"mod_{idx}.py",
                            "task_description": f"Crea mod_{idx}.py: " + ("D" * 3400),
                            "context_snippet": "Contrato: " + ("C" * 800),
                        },
                    ),
                )
            ],
        )
        obs = f"OK: Obrero escribió en 'mod_{idx}.py' (100 líneas, 3000 caracteres, sintaxis OK)."
        msgs.append(ReActEngine._prune_completed_turn(a_msg, [obs]))
        msgs.append(Message(role=Role.TOOL, tool_call_id=f"d{idx}", content=obs))

    wire = ReActEngine._compact_messages(msgs)
    total_chars = sum(
        len(d.get("content") or "")
        + sum(len(tc["function"]["name"]) + len(tc["function"]["arguments"]) for tc in d.get("tool_calls") or [])
        for d in (m.to_llm_dict() for m in wire)
    )
    assert total_chars < 10_000


def test_llm_client_falls_back_to_trust_env_false_on_invalid_no_proxy():
    assert not issubclass(httpx.InvalidURL, ValueError)
    calls = []

    def fake_async_client(**kwargs):
        calls.append(kwargs)
        if "trust_env" not in kwargs:
            raise httpx.InvalidURL('Invalid port: ":1]"')
        return "CLIENT_OK"

    with patch("httpx.AsyncClient", side_effect=fake_async_client):
        res = AsyncLLMClient._create_async_client(timeout=30.0)

    assert res == "CLIENT_OK"
    assert len(calls) == 2
    assert calls[1].get("trust_env") is False


def test_delegation_log_records_task_description_and_failed_truncation():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            tool = DelegateTaskTool(ModelEndpoint(model="worker", base_url="http://mock/v1"), workspace=ws)

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.side_effect = LLMTruncationError(
                    "Salida del worker truncada por límite de max_tokens (8192) en worker.",
                    partial_text="<think>razonamiento sin cerrar",
                )
                fail_res = await tool.execute(
                    task_description="Crea suite completa de pruebas para biblioteca.py",
                    output_path="test_biblioteca.py",
                )
            assert fail_res.startswith("ERROR en delegación")
            assert not (ws / "test_biblioteca.py").exists()

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.return_value = "def ok():\n    return 1\n"
                ok_res = await tool.execute(
                    task_description="Crea módulo mínimo ok.py",
                    output_path="ok.py",
                )
            assert ok_res.startswith("OK:")

            lines = (ws / ".asym_delegation_log.jsonl").read_text(encoding="utf-8").splitlines()
            assert len(lines) == 2
            failed_entry = json.loads(lines[0])
            ok_entry = json.loads(lines[1])
            assert failed_entry["success"] is False
            assert failed_entry["output_path"] == "test_biblioteca.py"
            assert "suite completa de pruebas" in failed_entry["task_description"]
            assert "truncada" in failed_entry.get("error", "")
            assert ok_entry["success"] is True
            assert ok_entry["output_path"] == "ok.py"
            assert "módulo mínimo ok.py" in ok_entry["task_description"]

    asyncio.run(_test())


def test_delegate_auto_continues_on_truncation_and_deduplicates_overlap():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            tool = DelegateTaskTool(ModelEndpoint(model="worker", base_url="http://mock/v1"), workspace=ws)

            chunk1 = (
                "```python\n"
                "def uno():\n"
                "    return 1\n\n"
                "def dos():\n"
                "    x = 1\n"
                "    ret"  # corte a mitad de línea por max_tokens
            )
            chunk2 = (
                "```python\n"
                "def dos():\n"
                "    x = 1\n"
                "    return x + 1\n"
                "```"
            )
            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.side_effect = [
                    LLMTruncationError("Salida truncada en tramo 1", partial_text=chunk1),
                    chunk2,
                ]
                res = await tool.execute(
                    task_description="Implementa uno y dos en calc.py",
                    output_path="calc.py",
                )

            assert res.startswith("OK:")
            assert "continuado automáticamente en 1 tramo(s)" in res
            written = (ws / "calc.py").read_text(encoding="utf-8")
            assert "def uno():" in written
            assert written.count("def dos():") == 1
            assert "return x + 1" in written

            entry = json.loads((ws / ".asym_delegation_log.jsonl").read_text(encoding="utf-8").splitlines()[-1])
            assert entry["success"] is True
            assert entry["retries"] == 1

    asyncio.run(_test())


def test_session_persists_telemetry_and_cached_tokens():
    client = AsyncLLMClient(ModelEndpoint(model="deepseek", base_url="http://mock/v1"))
    client._record_usage(
        {
            "usage": {
                "prompt_tokens": 1000,
                "prompt_tokens_details": {"cached_tokens": 800},
                "completion_tokens": 50,
                "total_tokens": 1050,
            }
        }
    )
    assert client.usage_stats["cached_tokens"] == 800

    with tempfile.TemporaryDirectory() as td:
        store = SessionStore(Path(td))
        store.save(
            SessionData(
                objective="Test telemetría",
                turn=3,
                telemetry={"orchestrator": dict(client.usage_stats)},
            )
        )
        loaded = store.load()
        assert loaded is not None
        assert loaded.telemetry["orchestrator"]["cached_tokens"] == 800
        assert loaded.telemetry["orchestrator"]["total_tokens"] == 1050
