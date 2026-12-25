from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import sys
from pathlib import Path
from typing import Dict, List


_COMMON_SERVICES = (
    (11434, "Ollama"),
    (8081, "llama-server"),
    (8188, "ComfyUI"),
    (7860, "Gradio/WebUI"),
    (5432, "PostgreSQL"),
    (6379, "Redis"),
)

_MANIFEST_FILES = (
    "pyproject.toml",
    "requirements.txt",
    "package.json",
    "composer.json",
    "Cargo.toml",
    "go.mod",
    "Dockerfile",
    "docker-compose.yml",
    "compose.yaml",
    "Makefile",
)


def _find_local_tools(workspace: Path) -> Dict[str, List[str]]:
    """Detecta entornos virtuales y binarios locales del workspace."""
    found: Dict[str, List[str]] = {}
    venv_dir_name = "Scripts" if sys.platform == "win32" else "bin"
    candidates = {
        "venv": [workspace / ".venv" / venv_dir_name, workspace / "venv" / venv_dir_name],
        "node_bin": [workspace / "node_modules" / ".bin"],
        "php_bin": [workspace / "vendor" / "bin"],
    }
    interesting = {
        "python", "python3", "pytest", "uvicorn", "fastapi", "flask", "playwright",
        "ruff", "mypy", "tsc", "vite", "jest", "vitest", "eslint", "phpunit",
    }
    for label, dirs in candidates.items():
        for d in dirs:
            if d.is_dir():
                try:
                    names = sorted(
                        {
                            p.stem.lower() if sys.platform == "win32" else p.name
                            for p in d.iterdir()
                            if p.is_file()
                        }
                        & interesting
                    )
                except OSError:
                    names = []
                rel = d.relative_to(workspace).as_posix()
                found[f"{label} ({rel})"] = names
                break
    return found


def _inspect_manifests(workspace: Path) -> List[str]:
    """Lee metadatos mínimos de manifiestos existentes en el workspace."""
    notes: List[str] = []
    present = [m for m in _MANIFEST_FILES if (workspace / m).is_file()]
    if present:
        notes.append(f"Manifiestos: {', '.join(present)}")

    pkg_path = workspace / "package.json"
    if pkg_path.is_file() and pkg_path.stat().st_size <= 65_536:
        try:
            pkg = json.loads(pkg_path.read_text(encoding="utf-8", errors="replace"))
            scripts = list((pkg.get("scripts") or {}).keys())[:8]
            if scripts:
                notes.append(f"npm scripts: {', '.join(scripts)}")
        except Exception:
            pass

    return notes


def _detect_global_runtimes() -> List[str]:
    """Detecta runtimes y CLI disponibles en PATH evitando el alias vacío de Windows Store."""
    is_win = sys.platform == "win32"
    if is_win:
        candidates = (
            "python", "py", "node", "npm", "pnpm", "php", "composer",
            "go", "rustc", "cargo", "java", "docker", "git", "curl",
            "powershell", "pwsh", "sqlite3", "ffmpeg", "nvidia-smi",
        )
    else:
        candidates = (
            "python3", "node", "npm", "pnpm", "php", "composer",
            "go", "rustc", "cargo", "java", "docker", "git", "curl",
            "bash", "pytest", "sqlite3", "ffmpeg", "nvidia-smi",
        )

    available: List[str] = []
    for cmd in candidates:
        path = shutil.which(cmd)
        if not path:
            continue
        if is_win and "WindowsApps" in path and cmd in ("python", "python3"):
            continue
        available.append(cmd)
    return available


def _probe_local_services() -> List[str]:
    """Comprueba rápidamente en paralelo puertos locales estándar (loopback) de servicios conocidos."""
    from concurrent.futures import ThreadPoolExecutor

    def _check(item: tuple[int, str]) -> str | None:
        port, label = item
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.05):
                return f"{label} (127.0.0.1:{port})"
        except OSError:
            return None

    with ThreadPoolExecutor(max_workers=len(_COMMON_SERVICES)) as pool:
        results = list(pool.map(_check, _COMMON_SERVICES))
    return [r for r in results if r]


def probe_environment(workspace: Path) -> str:
    """Genera un resumen compacto y multiplataforma del entorno real de ejecución."""
    is_win = sys.platform == "win32"
    shell_name = os.environ.get("COMSPEC", "cmd.exe") if is_win else (os.environ.get("SHELL") or "/bin/sh")
    shell_hint = " (usa sintaxis cmd.exe, no bash)" if is_win else ""

    lines = [
        f"SO: {platform.system()} {platform.machine()} | Shell en run_command: {Path(shell_name).name}{shell_hint}"
    ]

    runtimes = _detect_global_runtimes()
    lines.append(f"Runtimes/CLI en PATH: {', '.join(runtimes) or 'ninguno detectado'}")

    local_tools = _find_local_tools(workspace)
    if local_tools:
        parts = [
            f"{k}: [{', '.join(v) if v else 'activo en PATH'}]"
            for k, v in local_tools.items()
        ]
        lines.append("Entornos locales del workspace (prioritarios en run_command): " + "; ".join(parts))

    lines.extend(_inspect_manifests(workspace))

    services = _probe_local_services()
    if services:
        lines.append(f"Servicios locales activos detectados: {', '.join(services)}")

    return "\n".join(lines)
