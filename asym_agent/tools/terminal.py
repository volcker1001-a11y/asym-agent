from __future__ import annotations

import asyncio
import os
import re
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from .base import BaseTool

DESTRUCTIVE_PATTERNS = [
    r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f?\s+(/|\*|~|[A-Za-z]:\\)",
    r"\bdel\s+/[sSqQ].*([A-Za-z]:\\|\*)",
    r"\brd\s+/[sSqQ]\s+([A-Za-z]:\\|/)",
    r"\bformat\s+[A-Za-z]:",
    r"\bmkfs(\.\w+)?\b",
    r"\bdd\s+if=",
    r"\b(shutdown|reboot|halt|poweroff)\b",
    r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:",
]


class TerminalTool(BaseTool):
    def __init__(
        self,
        workspace: Path,
        default_timeout: float = 60.0,
        confirm_callback: Optional[Callable[[str], bool]] = None,
    ):
        self.workspace = workspace
        self.default_timeout = default_timeout
        self.confirm_callback = confirm_callback

    @property
    def name(self) -> str:
        return "run_command"

    @property
    def description(self) -> str:
        return "Ejecuta un comando en la terminal/shell del sistema dentro del workspace y devuelve la salida."

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Comando de shell a ejecutar (ej. pytest, pip install, git status, dir, ls)."},
                "timeout": {"type": "number", "description": "Timeout en segundos antes de abortar. Por defecto 60."},
            },
            "required": ["command"],
        }

    async def execute(self, command: str, timeout: float = 0.0, **kwargs) -> str:
        for pat in DESTRUCTIVE_PATTERNS:
            if re.search(pat, command, re.IGNORECASE):
                return (
                    f"ERROR DE SEGURIDAD: Comando bloqueado por política antidestructiva: '{command}'. "
                    "Operación rechazada."
                )

        if self.confirm_callback is not None:
            approved = self.confirm_callback(command)
            if not approved:
                return f"ERROR: Ejecución de comando rechazada por el usuario: '{command}'."

        actual_timeout = timeout if timeout > 0 else self.default_timeout
        is_win = sys.platform == "win32"

        # Prevenir bloqueos en subprocesos y aislar grupo de procesos en Unix/Windows
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if is_win else 0

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                cwd=str(self.workspace),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=creationflags,
                start_new_session=not is_win,
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=actual_timeout,
                )
                stdout = stdout_bytes.decode("utf-8", errors="replace").strip()
                stderr = stderr_bytes.decode("utf-8", errors="replace").strip()
                code = proc.returncode

                def _cap(text: str, limit: int = 12000) -> str:
                    if len(text) <= limit:
                        return text
                    half = limit // 2
                    return f"{text[:half]}\n... [TRUNCADO {len(text) - limit} chars] ...\n{text[-half:]}"

                output_parts = [f"EXIT_CODE: {code}"]
                if stdout:
                    output_parts.append(f"STDOUT:\n{_cap(stdout)}")
                if stderr:
                    output_parts.append(f"STDERR:\n{_cap(stderr)}")
                if not stdout and not stderr:
                    output_parts.append("(Comando ejecutado sin salida en consola)")

                return "\n\n".join(output_parts)

            except asyncio.TimeoutError:
                # Liquidación dura del árbol de procesos para evitar zombies
                if is_win:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        capture_output=True,
                        text=True,
                    )
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                proc.kill()
                await proc.wait()
                return f"ERROR: El comando excedió el timeout de {actual_timeout}s y fue liquidado."

        except Exception as e:
            return f"ERROR ejecutando comando '{command}': {type(e).__name__}: {e}"
