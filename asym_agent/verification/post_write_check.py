"""
Verificación automática post-escritura (plan v0.2, punto 2).

Diseño original: Qwen 4 Ultra (mesa redonda, 8 dic 2026).
Integración y ajustes: Poly — detección también por pyproject.toml.

Ejecuta la suite de pruebas del workspace delegado y devuelve SOLO un
resumen estructurado, para que el Orquestador verifique sin gastar su
contexto en la salida completa de las pruebas.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Dict


def run_post_write_verification(workspace: Path, max_output_lines: int = 15) -> Dict[str, Any]:
    """
    Ejecuta la suite de pruebas del workspace y devuelve un resumen
    de bajo costo para el orquestador.
    """
    workspace = Path(workspace)

    # 1. Detección automática del entorno de pruebas
    has_pytest = (
        (workspace / "pytest.ini").exists()
        or (workspace / "pyproject.toml").exists()
        or (workspace / "tests").exists()
    )
    package_json = workspace / "package.json"

    if has_pytest:
        cmd = [sys.executable, "-m", "pytest", "--tb=short", "-q"]
    elif package_json.exists():
        cmd = ["npm", "test"]
    else:
        return {"status": "skipped", "reason": "No se detectó suite de pruebas (pytest o npm)"}

    try:
        # Timeout estricto para evitar bucles infinitos en el obrero/orquestador
        result = subprocess.run(
            cmd, cwd=str(workspace), capture_output=True, text=True, timeout=60
        )

        # Extracción quirúrgica del resumen (últimas N líneas)
        stdout_tail = "\n".join(result.stdout.strip().split("\n")[-max_output_lines:])
        stderr_tail = "\n".join(result.stderr.strip().split("\n")[-max_output_lines:])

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
        return {"status": "failure", "reason": f"Error de ejecución: {str(e)}"}
