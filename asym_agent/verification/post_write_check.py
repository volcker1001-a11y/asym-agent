"""
Verificación automática post-escritura (plan v0.2, punto 2).

Diseño original: Qwen 4 Ultra (mesa redonda, 8 dic 2026).
Integración y ajustes: Poly — detección también por pyproject.toml.

Ejecuta la suite de pruebas del workspace delegado y devuelve SOLO un
resumen estructurado, para que el Orquestador verifique sin gastar su
contexto en la salida completa de las pruebas.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


def _resolve_pytest_cmd(workspace: Path) -> Optional[List[str]]:
    """Resuelve el ejecutable de pytest priorizando el venv del workspace, el intérprete actual o PATH."""
    bin_dir = "Scripts" if sys.platform == "win32" else "bin"
    pytest_bin_name = "pytest.exe" if sys.platform == "win32" else "pytest"
    python_bin_name = "python.exe" if sys.platform == "win32" else "python"

    for venv_name in (".venv", "venv"):
        venv_pytest = workspace / venv_name / bin_dir / pytest_bin_name
        if venv_pytest.is_file():
            return [str(venv_pytest), "--tb=short", "-q"]
        venv_py = workspace / venv_name / bin_dir / python_bin_name
        if venv_py.is_file():
            return [str(venv_py), "-m", "pytest", "--tb=short", "-q"]

    try:
        has_pytest_pkg = importlib.util.find_spec("pytest") is not None
    except ValueError:
        has_pytest_pkg = False
    if has_pytest_pkg:
        return [sys.executable, "-m", "pytest", "--tb=short", "-q"]

    global_pytest = shutil.which("pytest")
    if global_pytest:
        return [global_pytest, "--tb=short", "-q"]

    return None


def _detect_test_command(workspace: Path) -> Optional[tuple[List[str], bool]]:
    """Detecta el comando de verificación adecuado para el workspace. Devuelve (cmd, is_pytest)."""
    custom = os.getenv("ASYM_VERIFY_CMD", "").strip()
    if custom:
        return shlex.split(custom, posix=(sys.platform != "win32")), False

    has_pytest = (
        (workspace / "pytest.ini").exists()
        or (workspace / "pyproject.toml").exists()
        or (workspace / "tests").exists()
    )
    if has_pytest:
        pytest_cmd = _resolve_pytest_cmd(workspace)
        if pytest_cmd is not None:
            return pytest_cmd, True
        return None

    package_json = workspace / "package.json"
    if package_json.exists() and shutil.which("npm"):
        try:
            pkg = json.loads(package_json.read_text(encoding="utf-8", errors="replace"))
            test_script = (pkg.get("scripts") or {}).get("test", "")
            if test_script and "no test specified" not in test_script.lower():
                return ["npm", "test"], False
        except Exception:
            pass

    if (workspace / "go.mod").exists() and shutil.which("go"):
        return ["go", "test", "./..."], False

    if (workspace / "Cargo.toml").exists() and shutil.which("cargo"):
        return ["cargo", "check"], False

    phpunit = workspace / "vendor" / "bin" / ("phpunit.bat" if sys.platform == "win32" else "phpunit")
    if phpunit.is_file():
        return [str(phpunit)], False

    return None


def run_post_write_verification(workspace: Path, max_output_lines: int = 15) -> Dict[str, Any]:
    """
    Ejecuta la suite de pruebas del workspace y devuelve un resumen
    de bajo costo para el orquestador.
    """
    workspace = Path(workspace)
    detected = _detect_test_command(workspace)
    if detected is None:
        return {"status": "skipped", "reason": "No se detectó suite de pruebas ejecutable en el workspace"}

    cmd, is_pytest = detected
    env = dict(os.environ)
    env["CI"] = "true"  # Evita modos watch interactivos en vitest / jest / CRA

    try:
        # Timeout estricto para evitar bucles infinitos en el obrero/orquestador
        result = subprocess.run(
            cmd,
            cwd=str(workspace),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

        # Extracción quirúrgica del resumen (últimas N líneas)
        stdout_tail = "\n".join(result.stdout.strip().split("\n")[-max_output_lines:])
        stderr_tail = "\n".join(result.stderr.strip().split("\n")[-max_output_lines:])

        if is_pytest and result.returncode == 5:
            return {
                "status": "skipped",
                "reason": "pytest no encontró tests (exit code 5)",
                "returncode": 5,
            }

        return {
            "status": "success" if result.returncode == 0 else "failure",
            "returncode": result.returncode,
            "stdout_summary": stdout_tail,
            "stderr_summary": stderr_tail,
            "validation_type": "test_suite",
        }
    except subprocess.TimeoutExpired:
        return {"status": "failure", "reason": "Timeout de 60s excedido en la suite de pruebas"}
    except Exception as e:
        return {"status": "failure", "reason": f"Error de ejecución: {e}"}


async def async_run_post_write_verification(workspace: Path, max_output_lines: int = 15) -> Dict[str, Any]:
    """Envoltorio asíncrono para no bloquear el event loop durante pruebas."""
    return await asyncio.to_thread(run_post_write_verification, workspace, max_output_lines)
