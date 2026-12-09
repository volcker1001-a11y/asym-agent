from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path
import pytest

from asym_agent.tools.filesystem import (
    EditFileTool, GrepSearchTool, ListDirTool, ReadFileTool, WriteFileTool,
)
from asym_agent.tools.terminal import TerminalTool


@pytest.fixture
def temp_ws():
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


def test_filesystem_safety_outside_workspace(temp_ws):
    async def _test():
        reader = ReadFileTool(temp_ws)
        writer = WriteFileTool(temp_ws)

        with pytest.raises(PermissionError):
            await reader.execute("../../secret.txt")

        with pytest.raises(PermissionError):
            await writer.execute("../escape.txt", content="hack")

    asyncio.run(_test())


def test_write_and_read_file_ranges(temp_ws):
    async def _test():
        writer = WriteFileTool(temp_ws)
        reader = ReadFileTool(temp_ws)

        lines = [f"Line {i}" for i in range(1, 11)]
        await writer.execute("sample.txt", "\n".join(lines))

        output = await reader.execute("sample.txt", start_line=3, max_lines=3)
        assert "3: Line 3" in output
        assert "4: Line 4" in output
        assert "5: Line 5" in output
        assert "Line 6" not in output

    asyncio.run(_test())


def test_edit_file_exact_match_and_failures(temp_ws):
    async def _test():
        writer = WriteFileTool(temp_ws)
        editor = EditFileTool(temp_ws)

        initial_content = "def calculate(a, b):\n    return a - b\n"
        await writer.execute("math_mod.py", initial_content)

        res = await editor.execute("math_mod.py", target="return a - b", replacement="return a + b")
        assert "OK" in res

        updated = (temp_ws / "math_mod.py").read_text(encoding="utf-8")
        assert "return a + b" in updated

        fail_res = await editor.execute("math_mod.py", target="return  a + b", replacement="...")
        assert "ERROR" in fail_res
        assert "No se encontró el bloque exacto" in fail_res

        # Fallo: target ambiguo (múltiples ocurrencias)
        await writer.execute("dup.py", "x = 1\ny = 2\nx = 1\n")
        dup_res = await editor.execute("dup.py", target="x = 1", replacement="x = 99")
        assert "ERROR" in dup_res
        assert "aparece 2 veces" in dup_res

    asyncio.run(_test())


def test_terminal_tool_execution_and_timeout(temp_ws):
    async def _test():
        terminal = TerminalTool(temp_ws)
        # Se usa el intérprete actual (sys.executable) en vez del literal
        # "python": en sistemas donde solo existe "python3" la prueba
        # fallaba por entorno (exit 127), no por código.
        py = f'"{sys.executable}"'

        # 1. Exitoso
        res = await terminal.execute(f"{py} -c \"print('ASYM_OK')\"")
        assert "EXIT_CODE: 0" in res
        assert "ASYM_OK" in res

        # 2. Código de error
        fail_res = await terminal.execute(f"{py} -c \"import sys; sys.exit(42)\"")
        assert "EXIT_CODE: 42" in fail_res

        # 3. Timeout y liquidación de proceso colgado
        hang_cmd = f"{py} -c \"import time; time.sleep(10)\""
        timeout_res = await terminal.execute(hang_cmd, timeout=0.8)
        assert "ERROR: El comando excedió el timeout" in timeout_res

    asyncio.run(_test())


def test_list_dir_and_grep_search(temp_ws):
    async def _test():
        (temp_ws / ".git").mkdir()
        (temp_ws / ".git" / "config").write_text("secret", encoding="utf-8")
        (temp_ws / "src").mkdir()
        (temp_ws / "src" / "app.py").write_text("def hello_asym():\n    return 42\n", encoding="utf-8")

        lister = ListDirTool(temp_ws)
        tree = await lister.execute(".")
        assert "src/" in tree
        assert "app.py" in tree
        assert ".git" not in tree

        grep = GrepSearchTool(temp_ws)
        found = await grep.execute(r"def hello_\w+")
        assert "src/app.py:1: def hello_asym():" in found
        assert "secret" not in found

        bad_regex = await grep.execute("[unclosed")
        assert "ERROR: Expresión regular inválida" in bad_regex

    asyncio.run(_test())


def test_terminal_destructive_block_and_confirm(temp_ws):
    async def _test():
        term = TerminalTool(temp_ws)
        r1 = await term.execute("rm -rf /")
        assert "ERROR DE SEGURIDAD" in r1

        r2 = await term.execute("del /s /q C:\\*")
        assert "ERROR DE SEGURIDAD" in r2

        term_confirm = TerminalTool(temp_ws, confirm_callback=lambda cmd: False)
        r3 = await term_confirm.execute("echo hola")
        assert "rechazada por el usuario" in r3

    asyncio.run(_test())


def test_write_file_strict_delegation_limit(temp_ws):
    async def _test():
        writer = WriteFileTool(temp_ws, max_lines_limit=10)
        short_res = await writer.execute("small.txt", "\n".join(["line"] * 5))
        assert "OK:" in short_res

        long_res = await writer.execute("big.py", "\n".join(["x = 1"] * 15))
        assert "ERROR DE CONTRATO ASIMÉTRICO" in long_res
        assert "delegate_task(output_path='big.py')" in long_res
        assert not (temp_ws / "big.py").exists()

    asyncio.run(_test())
