from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest

from asym_agent.core.models import ModelEndpoint
from asym_agent.tools.delegate import DelegateTaskTool, _excerpt_for_retry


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


def test_delegate_retry_exception_preserves_existing_file(worker_endpoint):
    """Si un reintento lanza excepción, el archivo previo NO se corrompe."""
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            target = ws / "mod.py"
            target.write_text("ORIGINAL = True\n", encoding="utf-8")
            tool = DelegateTaskTool(worker_endpoint, workspace=ws)

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.side_effect = [
                    "def broken(:\n    pass",
                    RuntimeError("Ollama se cayó a mitad del reintento"),
                ]
                res = await tool.execute(
                    task_description="Reescribe mod.py",
                    output_path="mod.py",
                )
                assert "ERROR en delegación" in res
                assert "NO fue modificado" in res
                assert target.read_text(encoding="utf-8") == "ORIGINAL = True\n"

    asyncio.run(_test())


def test_delegate_no_retries_when_disabled(worker_endpoint):
    """Con max_syntax_retries=0 hay un solo intento y se advierte."""
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            tool = DelegateTaskTool(worker_endpoint, workspace=ws, max_syntax_retries=0)

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.return_value = "def broken(:\n    pass"
                res = await tool.execute(
                    task_description="Escribe código roto",
                    output_path="mod.py",
                )
                assert "ADVERTENCIA" in res
                assert mock_gen.await_count == 1

    asyncio.run(_test())


def test_delegate_retry_prompt_includes_error_window_for_large_files(worker_endpoint):
    """En artefactos grandes, el reintento recibe la ventana del error, no un corte ciego."""
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            tool = DelegateTaskTool(worker_endpoint, workspace=ws)

            filler = "\n".join(f"# relleno {i:04d} para hacer el archivo grande" for i in range(300))
            big_broken = filler + "\ndef broken(:\n    pass"
            assert len(big_broken) > 8000

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.side_effect = [big_broken, "def fixed():\n    return 1"]
                res = await tool.execute(
                    task_description="Escribe el módulo grande",
                    output_path="big.py",
                )
                assert "OK: Obrero" in res
                second_prompt = mock_gen.await_args_list[1].args[1]
                assert "def broken(:" in second_prompt  # la línea mala SÍ viaja en el reintento
                assert "ventana alrededor" in second_prompt

    asyncio.run(_test())


def test_excerpt_for_retry_respects_limit_with_error_at_end():
    """Borde: error en la ÚLTIMA línea — el extracto respeta el límite e incluye la línea mala."""
    filler = "\n".join(f"# relleno {i:04d} para hacer el archivo grande" for i in range(300))
    content = filler + "\ndef broken(:\n    pass"
    assert len(content) > 8000

    excerpt = _excerpt_for_retry(content, "SYNTAX_ERROR (línea 301): expected ':'")

    assert len(excerpt) <= 8000
    assert "def broken(:" in excerpt        # la ventana cubre el error al final
    assert "# relleno 0000" in excerpt      # la cabecera también viaja
    assert len(excerpt) < len(content) // 2  # y de verdad recorta


def test_delegate_verify_after_write_and_capability_log(worker_endpoint):
    """Con verify_after_write, el OK incluye la verificación y la delegación queda registrada."""
    async def _test():
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            (ws / "tests").mkdir()
            (ws / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
            tool = DelegateTaskTool(worker_endpoint, workspace=ws, verify_after_write=True)

            with patch.object(tool._client, "generate_text", new_callable=AsyncMock) as mock_gen:
                mock_gen.return_value = "def f():\n    return 1"
                res = await tool.execute(
                    task_description="Escribe f",
                    output_path="mod.py",
                )
                assert "OK: Obrero" in res
                assert "Verificación post-escritura" in res
                assert "VERDE" in res
                # La delegación alimentó la tarjeta de capacidades
                assert (ws / ".asym_delegation_log.jsonl").exists()

    asyncio.run(_test())
