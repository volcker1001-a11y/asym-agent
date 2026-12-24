from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from asym_agent.core.engine import ReActEngine
from asym_agent.core.environment import probe_environment
from asym_agent.core.llm import AsyncLLMClient, LLMError
from asym_agent.core.models import (
    AgentConfig,
    FunctionCall,
    Message,
    ModelEndpoint,
    Role,
    ToolCall,
)
from asym_agent.core.session import SessionData, SessionStore
from asym_agent.tools.delegate import DelegateTaskTool, _excerpt_for_retry
from asym_agent.tools.filesystem import GrepSearchTool, ListDirTool
from asym_agent.tools.terminal import TerminalTool
from asym_agent.verification.post_write_check import run_post_write_verification


def _worker_ep() -> ModelEndpoint:
    return ModelEndpoint(model="qwen-worker", base_url="http://localhost:11434/v1", api_key="mock")


def test_delegate_strips_think_and_ignores_think_fence():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            tool = DelegateTaskTool(_worker_ep(), workspace=ws)
            reply = (
                "<think>Ejemplo viejo:\n```python\ndef wrong(): pass\n```\n</think>\n"
                "```python\ndef right(x):\n    return x + 1\n```"
            )
            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as m:
                m.return_value = reply
                res = await tool.execute("Escribe right", output_path="mod.py")
                assert "OK: Obrero" in res
                assert "def right(x)" in res  # resumen estructural
                assert (ws / "mod.py").read_text(encoding="utf-8") == "def right(x):\n    return x + 1"

    asyncio.run(_test())


def test_delegate_rejects_empty_and_prose_without_false_positive_on_identifiers():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            target = ws / "cfg.py"
            target.write_text("KEEP = True\n", encoding="utf-8")
            tool = DelegateTaskTool(_worker_ep(), workspace=ws, max_syntax_retries=0)

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as m:
                # 1. Vacío no sobrescribe
                m.return_value = "   \n"
                res_empty = await tool.execute("Escribe cfg", output_path="cfg.py")
                assert "ADVERTENCIA" in res_empty
                assert "EMPTY_OUTPUT_ERROR" in res_empty
                assert "NO fue sobrescrito" in res_empty
                assert target.read_text(encoding="utf-8") == "KEEP = True\n"

                # 2. Prosa conversacional rechazada
                m.return_value = "Claro, aquí tienes el archivo solicitado."
                res_prose = await tool.execute("Escribe cfg", output_path="cfg.py")
                assert "PROSE_ERROR" in res_prose
                assert target.read_text(encoding="utf-8") == "KEEP = True\n"

                # 3. Identificador que empieza con 'claro_' o 'sure_' NO es falso positivo
                m.return_value = "claro_api_key = 'abc'\nsure_flag = True\n"
                res_ok = await tool.execute("Escribe cfg", output_path="cfg.py")
                assert "OK: Obrero" in res_ok

    asyncio.run(_test())


def test_delegate_patch_mode_incremental():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            target = ws / "big.py"
            target.write_text(
                "def header():\n    return 1\n\ndef compute(x):\n    return x + 1\n\ndef footer():\n    return 2\n",
                encoding="utf-8",
            )
            tool = DelegateTaskTool(_worker_ep(), workspace=ws)
            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as m:
                m.return_value = "```python\ndef compute(x):\n    return x * 10\n```"
                res = await tool.execute(
                    task_description="Multiplica por 10 en compute",
                    output_path="big.py",
                    mode="patch",
                    target_block="def compute(x):\n    return x + 1",
                )
                assert "OK: Obrero" in res
                content = target.read_text(encoding="utf-8")
                assert "return x * 10" in content
                assert "def header():" in content
                assert "def footer():" in content

    asyncio.run(_test())


def test_excerpt_for_retry_handles_js_and_php_error_lines():
    filler = "\n".join(f"// line {i:04d} filler text to exceed eight thousand characters" for i in range(250))
    content = filler + "\nfunction broken( { return 1; }\n"
    assert len(content) > 8000
    excerpt = _excerpt_for_retry(content, "JS_SYNTAX_ERROR: /tmp/app.js:251\nSyntaxError: Unexpected token '{'")
    assert len(excerpt) <= 8000
    assert "function broken(" in excerpt


def test_compaction_preserves_read_skill_and_compacts_huge_args():
    msgs = [
        Message(role=Role.SYSTEM, content="sys"),
        Message(role=Role.USER, content="obj"),
        Message(
            role=Role.ASSISTANT,
            content="leo skill",
            tool_calls=[ToolCall(id="c_skill", function=FunctionCall(name="read_skill", arguments={"name": "web-dev"}))],
        ),
        Message(role=Role.TOOL, tool_call_id="c_skill", content="INSTRUCCIONES IMPORTANTES " * 50),
        Message(
            role=Role.ASSISTANT,
            content="escribo",
            tool_calls=[
                ToolCall(
                    id="c_write",
                    function=FunctionCall(name="write_file", arguments={"path": "a.py", "content": "A" * 2000}),
                )
            ],
        ),
        Message(role=Role.TOOL, tool_call_id="c_write", content="OK"),
        Message(role=Role.ASSISTANT, content="t3"),
        Message(role=Role.USER, content="reciente"),
    ]
    compacted = ReActEngine._compact_messages(msgs, keep_recent=2, max_old_chars=300, max_old_arg_chars=500)
    assert compacted[3].content == "INSTRUCCIONES IMPORTANTES " * 50
    assert "compactado" in compacted[4].tool_calls[0].function.arguments["content"]


def test_terminal_strips_secrets_from_env():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            tool = TerminalTool(Path(td))
            old_val = os.environ.get("DEEPSEEK_API_KEY")
            os.environ["DEEPSEEK_API_KEY"] = "sk-super-secret-value"
            try:
                cmd = f'"{sys.executable}" -c "import os; print(os.getenv(\'DEEPSEEK_API_KEY\', \'STRIPPED\'))"'
                out = await tool.execute(cmd)
                assert "STRIPPED" in out
                assert "sk-super-secret-value" not in out
            finally:
                if old_val is None:
                    os.environ.pop("DEEPSEEK_API_KEY", None)
                else:
                    os.environ["DEEPSEEK_API_KEY"] = old_val

    asyncio.run(_test())


def test_filesystem_blocks_symlink_escape_and_broken_symlink():
    async def _test():
        with tempfile.TemporaryDirectory() as outside_td, tempfile.TemporaryDirectory() as ws_td:
            outside_file = Path(outside_td) / "secret.txt"
            outside_file.write_text("TOP_SECRET_OUTSIDE", encoding="utf-8")
            ws = Path(ws_td)
            try:
                (ws / "leak.txt").symlink_to(outside_file)
                (ws / "broken.txt").symlink_to(Path(outside_td) / "does_not_exist.txt")
            except OSError:
                pytest.skip("Symlinks no habilitados en este entorno (p. ej. Windows sin privilegios).")
            (ws / "ok.txt").write_text("SAFE_LOCAL", encoding="utf-8")

            lister = ListDirTool(ws)
            list_res = await lister.execute()
            assert "ok.txt" in list_res
            assert "leak.txt" not in list_res

            grep = GrepSearchTool(ws)
            grep_res = await grep.execute("TOP_SECRET_OUTSIDE")
            assert "Sin coincidencias" in grep_res

    asyncio.run(_test())


def test_session_sanitizes_dangling_tool_calls():
    with tempfile.TemporaryDirectory() as td:
        store = SessionStore(Path(td))
        store.save(
            SessionData(
                objective="test",
                turn=1,
                messages=[
                    Message(role=Role.SYSTEM, content="s"),
                    Message(role=Role.USER, content="u"),
                    Message(
                        role=Role.ASSISTANT,
                        content=None,
                        tool_calls=[ToolCall(id="c1", function=FunctionCall(name="read_file", arguments={"path": "a"}))],
                    ),
                ],
            )
        )
        loaded = store.load()
        assert loaded is not None
        assert len(loaded.messages) == 2


def test_environment_probe_detects_manifests_and_local_venv():
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        (ws / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        bin_dir = "Scripts" if sys.platform == "win32" else "bin"
        exe_name = "pytest.exe" if sys.platform == "win32" else "pytest"
        (ws / ".venv" / bin_dir).mkdir(parents=True)
        (ws / ".venv" / bin_dir / exe_name).write_text("", encoding="utf-8")
        info = probe_environment(ws)
        assert "pyproject.toml" in info
        assert ".venv" in info


def test_post_write_verification_skips_npm_stub_and_pytest_exit_5():
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        (ws / "package.json").write_text(
            '{"name":"demo","scripts":{"test":"echo \\"Error: no test specified\\" && exit 1"}}',
            encoding="utf-8",
        )
        res = run_post_write_verification(ws)
        assert res["status"] == "skipped"


def test_llm_parse_tool_calls_non_dict_and_sse_error():
    parsed = AsyncLLMClient._parse_tool_calls(
        [{"function": {"name": "foo", "arguments": "[1, 2, 3]"}}]
    )
    assert parsed is not None
    assert parsed[0].id == "call_default_0"
    assert parsed[0].function.arguments == {"_raw_non_dict": [1, 2, 3]}

    async def _test_sse_err():
        sse_lines = ['data: {"error": {"message": "Invalid key", "code": 401}}']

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

        client = AsyncLLMClient(ModelEndpoint(model="deepseek-chat", base_url="http://mock/v1"))
        with patch("httpx.AsyncClient", return_value=mock_client):
            try:
                await client.generate_text("sys", "usr")
                assert False, "Debió lanzar LLMError"
            except LLMError as exc:
                assert "Invalid key" in str(exc)

    asyncio.run(_test_sse_err())


def test_terminal_preserves_ssh_auth_sock_and_handles_background_pipe():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            tool = TerminalTool(Path(td), default_timeout=10.0)
            old_ssh = os.environ.get("SSH_AUTH_SOCK")
            old_key = os.environ.get("DEEPSEEK_API_KEY")
            os.environ["SSH_AUTH_SOCK"] = "/tmp/fake-ssh.sock"
            os.environ["DEEPSEEK_API_KEY"] = "sk-secret-xyz"
            try:
                cmd = f'"{sys.executable}" -c "import os; print(os.getenv(\'SSH_AUTH_SOCK\'), os.getenv(\'DEEPSEEK_API_KEY\', \'NO\'))"'
                out = await tool.execute(cmd)
                assert "/tmp/fake-ssh.sock NO" in out
            finally:
                if old_ssh is None:
                    os.environ.pop("SSH_AUTH_SOCK", None)
                else:
                    os.environ["SSH_AUTH_SOCK"] = old_ssh
                if old_key is None:
                    os.environ.pop("DEEPSEEK_API_KEY", None)
                else:
                    os.environ["DEEPSEEK_API_KEY"] = old_key

            if os.name != "nt":
                import time

                t0 = time.monotonic()
                bg_out = await tool.execute("sleep 3 >/dev/null 2>&1 & echo started")
                elapsed = time.monotonic() - t0
                assert "started" in bg_out
                assert elapsed < 1.5

    asyncio.run(_test())


def test_delegate_shrinkage_guard_and_skip_verify():
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            (ws / "tests").mkdir()
            (ws / "tests" / "test_fail.py").write_text("def test_bad():\n    assert False\n", encoding="utf-8")
            big = ws / "big.py"
            original = "\n".join(f"VAR_{i} = {i}" for i in range(100)) + "\n"
            big.write_text(original, encoding="utf-8")

            tool = DelegateTaskTool(_worker_ep(), workspace=ws, max_syntax_retries=0, verify_after_write=True)
            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as m:
                # 1. Encogimiento silencioso rechazado
                m.return_value = "VAR_0 = 0\n"
                res = await tool.execute("Agrega VAR_100 al final", output_path="big.py")
                assert "SHRINKAGE_ERROR" in res
                assert big.read_text(encoding="utf-8") == original

                # 2. skip_verify=True evita correr suite roja en archivo intermedio
                m.return_value = "def helper():\n    return 1\n"
                res_skip = await tool.execute("Crea helper", output_path="helper.py", skip_verify=True)
                assert "OK: Obrero" in res_skip
                assert "ROJO" not in res_skip

    asyncio.run(_test())


def test_compaction_enforces_max_context_chars_budget():
    msgs = [
        Message(role=Role.SYSTEM, content="sys"),
        Message(role=Role.USER, content="obj"),
        Message(role=Role.ASSISTANT, content="a1", tool_calls=[ToolCall(id="c1", function=FunctionCall(name="read_file", arguments={"path": "1"}))]),
        Message(role=Role.TOOL, tool_call_id="c1", content="A" * 2000),
        Message(role=Role.ASSISTANT, content="a2", tool_calls=[ToolCall(id="c2", function=FunctionCall(name="read_file", arguments={"path": "2"}))]),
        Message(role=Role.TOOL, tool_call_id="c2", content="B" * 2000),
        Message(role=Role.ASSISTANT, content="a3", tool_calls=[ToolCall(id="c3", function=FunctionCall(name="read_file", arguments={"path": "3"}))]),
        Message(role=Role.TOOL, tool_call_id="c3", content="C" * 500),
    ]
    compacted = ReActEngine._compact_messages(msgs, keep_recent=6, max_old_chars=300, max_context_chars=1500)
    assert "compactada por presupuesto" in compacted[3].content
    assert "compactada por presupuesto" in compacted[5].content
    assert compacted[7].content == "C" * 500


def test_llm_usage_stats_telemetry_recorded():
    async def _test():
        sse_lines = [
            'data: {"choices":[{"delta":{"content":"ok"}}]}',
            'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}',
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

        client = AsyncLLMClient(ModelEndpoint(model="deepseek-chat", base_url="http://mock/v1"))
        with patch("httpx.AsyncClient", return_value=mock_client):
            out = await client.generate_text("sys", "usr")
        assert out == "ok"
        assert client.usage_stats["requests"] == 1
        assert client.usage_stats["total_tokens"] == 15

    asyncio.run(_test())

