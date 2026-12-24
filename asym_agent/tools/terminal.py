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
    r"(?:^|[;&|\s])\\?rm\s+(?:-[a-zA-Z]*r[a-zA-Z]*f?\s+|.*--recursive.*--force.*)(/|\*|~|[A-Za-z]:\\|\.\./\.\.)",
    r"(?:^|[;&|\s])\\?rm\s+-[a-zA-Z]*r[a-zA-Z]*\s+-[a-zA-Z]*f[a-zA-Z]*\s+(/|\*|~|[A-Za-z]:\\)",
    r"\bdel\s+/[sSqQ].*([A-Za-z]:\\|\*)",
    r"\brd\s+/[sSqQ]\s+([A-Za-z]:\\|/)",
    r"\bformat\s+[A-Za-z]:",
    r"\bmkfs(\.\w+)?\b",
    r"\bdd\s+.*\b(if=|of=/dev/)",
    r"\bfind\s+/\s+.*-delete\b",
    r"\b(shutdown|reboot|halt|poweroff)\b",
    r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:",
]

_SENSITIVE_ENV_RE = re.compile(
    r"(?:^|_)(?:API_KEY|SECRET|SECRET_KEY|PASSWORD|PASSWD|PRIVATE_KEY|CREDENTIAL|ACCESS_TOKEN|REFRESH_TOKEN|AUTH_TOKEN)$"
    r"|^(?:DEEPSEEK|OPENAI|ANTHROPIC|MODAL_TOKEN|CIVITAI|HF_TOKEN|GH_TOKEN|GITHUB_TOKEN|AWS_SECRET)",
    re.IGNORECASE,
)


def _build_safe_env(workspace: Path) -> Dict[str, str]:
    """Filtra credenciales de LLMs/cloud del entorno padre preservando SSH_AUTH_SOCK y PATH local."""
    env = {k: v for k, v in os.environ.items() if not _SENSITIVE_ENV_RE.search(k)}
    local_bins = [
        workspace / ".venv" / ("Scripts" if sys.platform == "win32" else "bin"),
        workspace / "venv" / ("Scripts" if sys.platform == "win32" else "bin"),
        workspace / "node_modules" / ".bin",
        workspace / "vendor" / "bin",
    ]
    extra = [str(p) for p in local_bins if p.is_dir()]
    if extra:
        sep = ";" if sys.platform == "win32" else ":"
        current_path = env.get("PATH", "")
        env["PATH"] = sep.join([*extra, current_path]) if current_path else sep.join(extra)
    return env


class _StreamDrain:
    """Acumula salida acotada de un stream y conserva lo leído si se cancela por procesos en background."""

    def __init__(self, max_bytes: int = 200_000):
        self.max_bytes = max_bytes
        self.chunks: list[bytes] = []
        self.total = 0
        self.truncated = False

    async def read_all(self, stream: Optional[asyncio.StreamReader]) -> None:
        if stream is None:
            return
        while True:
            chunk = await stream.read(8192)
            if not chunk:
                break
            if self.total < self.max_bytes:
                take = chunk[: self.max_bytes - self.total]
                self.chunks.append(take)
                self.total += len(take)
                if len(take) < len(chunk):
                    self.truncated = True
            else:
                self.truncated = True

    def text(self) -> str:
        return b"".join(self.chunks).decode("utf-8", errors="replace").strip()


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
            approved = await asyncio.to_thread(self.confirm_callback, command)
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
                env=_build_safe_env(self.workspace),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=creationflags,
                start_new_session=not is_win,
            )

            out_drain = _StreamDrain()
            err_drain = _StreamDrain()
            out_task = asyncio.create_task(out_drain.read_all(proc.stdout))
            err_task = asyncio.create_task(err_drain.read_all(proc.stderr))

            try:
                await asyncio.wait_for(proc.wait(), timeout=actual_timeout)
                _, pending = await asyncio.wait({out_task, err_task}, timeout=0.5)
                bg_pipe_open = bool(pending)
                if pending:
                    for t in pending:
                        t.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)

                stdout = out_drain.text()
                stderr = err_drain.text()
                code = proc.returncode

                def _cap(text: str, was_stream_truncated: bool, limit: int = 12000) -> str:
                    suffix = "\n... [SALIDA DE STREAM ACOTADA POR SEGURIDAD]" if was_stream_truncated else ""
                    if len(text) <= limit:
                        return text + suffix
                    half = limit // 2
                    return f"{text[:half]}\n... [TRUNCADO {len(text) - limit} chars] ...\n{text[-half:]}{suffix}"

                output_parts = [f"EXIT_CODE: {code}"]
                if stdout:
                    output_parts.append(f"STDOUT:\n{_cap(stdout, out_drain.truncated)}")
                if stderr:
                    output_parts.append(f"STDERR:\n{_cap(stderr, err_drain.truncated)}")
                if not stdout and not stderr:
                    output_parts.append("(Comando ejecutado sin salida en consola)")
                if bg_pipe_open:
                    output_parts.append("(Nota: un subproceso en segundo plano mantuvo stdout/stderr abiertos)")

                return "\n\n".join(output_parts)

            except asyncio.TimeoutError:
                for t in (out_task, err_task):
                    t.cancel()
                await asyncio.gather(out_task, err_task, return_exceptions=True)
                # Liquidación dura del árbol de procesos para evitar zombies
                if is_win:
                    killer = await asyncio.create_subprocess_exec(
                        "taskkill",
                        "/F",
                        "/T",
                        "/PID",
                        str(proc.pid),
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    await killer.wait()
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
                return f"ERROR: El comando excedió el timeout de {actual_timeout}s y fue liquidado."

        except Exception as e:
            return f"ERROR ejecutando comando '{command}': {type(e).__name__}: {e}"
