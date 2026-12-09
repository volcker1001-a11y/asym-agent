from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest

from asym_agent.core.models import ModelEndpoint
from asym_agent.tools.delegate import DelegateTaskTool


@pytest.fixture
def worker_endpoint():
    return ModelEndpoint(
        model="qwen2.5-coder:7b",
        base_url="http://localhost:11434/v1",
        api_key="mock",
    )


def test_delegate_task_happy_path(worker_endpoint):
    async def _test():
        tool = DelegateTaskTool(worker_endpoint)
        mock_resp = "def fib(n):\n    return n if n <= 1 else fib(n-1) + fib(n-2)"

        with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
            mock_gen.return_value = mock_resp

            result = await tool.execute(
                task_description="Genera la función fibonacci recursiva",
                context_snippet="Sin dependencias externas",
                output_format="solo código python",
            )

            assert "RESULTADO DEL OBRERO TÁCTICO" in result
            assert "def fib(n):" in result
            mock_gen.assert_awaited_once()

    asyncio.run(_test())


def test_delegate_task_api_error_resilience(worker_endpoint):
    async def _test():
        tool = DelegateTaskTool(worker_endpoint)

        with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
            mock_gen.side_effect = RuntimeError("Conexión rechazada por Ollama")

            result = await tool.execute(task_description="Tarea fallida")
            assert "ERROR en delegación" in result
            assert "Conexión rechazada" in result

    asyncio.run(_test())


def test_delegate_direct_write_and_fence_stripping(worker_endpoint):
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            tool = DelegateTaskTool(worker_endpoint, workspace=ws)

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.return_value = "```python\ndef square(x):\n    return x * x\n```"

                res = await tool.execute(
                    task_description="Escribe función square",
                    output_path="utils/math.py",
                )
                assert "OK: Obrero" in res
                assert "utils/math.py" in res

                written = (ws / "utils" / "math.py").read_text(encoding="utf-8")
                assert written == "def square(x):\n    return x * x"
                assert "```" not in written

                # Caso real observado en Ollama: charla previa y posterior rodeando el bloque de código
                mock_gen.return_value = (
                    "Aquí está el archivo solicitado:\n\n"
                    "```python\ndef cube(x):\n    return x ** 3\n```\n\nEspero que te sirva."
                )
                res_chatty = await tool.execute(
                    task_description="Escribe función cube",
                    output_path="utils/cube.py",
                )
                assert "OK: Obrero" in res_chatty
                assert (ws / "utils" / "cube.py").read_text(encoding="utf-8") == "def cube(x):\n    return x ** 3"

                # Caso con error de sintaxis Python detectado a costo $0
                mock_gen.return_value = "def broken(:\n    pass"
                res_syntax = await tool.execute(
                    task_description="Escribe código roto",
                    output_path="utils/broken.py",
                )
                assert "ADVERTENCIA" in res_syntax
                assert "SYNTAX_ERROR" in res_syntax

                # Escape de sandbox en output_path
                bad = await tool.execute(
                    task_description="Hack",
                    output_path="../../escape.py",
                )
                assert "ERROR de seguridad" in bad

    asyncio.run(_test())


def test_delegate_syntax_retry_recovers(worker_endpoint):
    """El obrero falla la sintaxis una vez y se autorrepara en el reintento local."""
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            tool = DelegateTaskTool(worker_endpoint, workspace=ws)

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.side_effect = [
                    "def broken(:\n    pass",
                    "def fixed():\n    return 42",
                ]
                res = await tool.execute(
                    task_description="Escribe función fixed",
                    output_path="mod.py",
                )
                assert "OK: Obrero" in res
                assert "tras 1 reintento" in res
                assert mock_gen.await_count == 2
                # El segundo prompt debe llevar el error de vuelta al obrero
                second_prompt = mock_gen.await_args_list[1].args[1]
                assert "SYNTAX_ERROR" in second_prompt
                assert (ws / "mod.py").read_text(encoding="utf-8") == "def fixed():\n    return 42"

    asyncio.run(_test())


def test_delegate_syntax_retry_exhausted(worker_endpoint):
    """Si el obrero nunca corrige, se escala la advertencia tras agotar reintentos."""
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            tool = DelegateTaskTool(worker_endpoint, workspace=ws)

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.return_value = "def broken(:\n    pass"
                res = await tool.execute(
                    task_description="Escribe código roto",
                    output_path="mod.py",
                )
                assert "ADVERTENCIA" in res
                assert "SYNTAX_ERROR" in res
                assert "tras 3 intentos" in res
                assert mock_gen.await_count == 3  # 1 inicial + 2 reintentos

    asyncio.run(_test())
