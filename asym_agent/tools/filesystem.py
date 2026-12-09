from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List
from .base import BaseTool

IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache", "dist", "build"}


def _resolve_safe(workspace: Path, target_path: str) -> Path:
    p = Path(target_path)
    if not p.is_absolute():
        p = workspace / p
    resolved = p.resolve()
    # Permitir dentro del workspace
    try:
        resolved.relative_to(workspace.resolve())
    except ValueError:
        raise PermissionError(f"Acceso denegado: '{target_path}' fuera del workspace '{workspace}'")
    return resolved


class ReadFileTool(BaseTool):
    def __init__(self, workspace: Path):
        self.workspace = workspace

    @property
    def name(self) -> str:
        return "read_file"

    @property
    def description(self) -> str:
        return "Lee el contenido de un archivo de texto en el workspace con soporte de líneas."

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Ruta del archivo relativa al workspace."},
                "start_line": {"type": "integer", "description": "Línea inicial (1-indexed). Por defecto 1."},
                "max_lines": {"type": "integer", "description": "Máximo número de líneas a leer. Por defecto 200."},
            },
            "required": ["path"],
        }

    async def execute(self, path: str, start_line: int = 1, max_lines: int = 200, **kwargs) -> str:
        safe_path = _resolve_safe(self.workspace, path)
        if not safe_path.exists():
            return f"ERROR: El archivo '{path}' no existe."
        if safe_path.is_dir():
            return f"ERROR: '{path}' es un directorio, no un archivo."

        try:
            lines = safe_path.read_text(encoding="utf-8", errors="replace").splitlines()
            total_lines = len(lines)
            start_idx = max(0, start_line - 1)
            end_idx = min(total_lines, start_idx + max_lines)
            selected = lines[start_idx:end_idx]

            numbered = [f"{i + 1}: {line}" for i, line in enumerate(selected, start=start_idx)]
            result = f"--- {path} (líneas {start_idx + 1}-{end_idx} de {total_lines}) ---\n"
            result += "\n".join(numbered)
            return result
        except Exception as e:
            return f"ERROR leyendo '{path}': {e}"


class WriteFileTool(BaseTool):
    def __init__(self, workspace: Path, max_lines_limit: int | None = None):
        self.workspace = workspace
        self.max_lines_limit = max_lines_limit

    @property
    def name(self) -> str:
        return "write_file"

    @property
    def description(self) -> str:
        base = "Escribe o sobreescribe un archivo en el workspace. Crea directorios si no existen."
        if self.max_lines_limit:
            base += (
                f" LIMITADO a máximo {self.max_lines_limit} líneas (para archivos largos o código extenso, "
                "DEBES usar 'delegate_task' con 'output_path')."
            )
        return base

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Ruta relativa del archivo a crear/sobreescribir."},
                "content": {"type": "string", "description": "Contenido completo del archivo."},
            },
            "required": ["path", "content"],
        }

    async def execute(self, path: str, content: str, **kwargs) -> str:
        if self.max_lines_limit is not None:
            line_count = len(content.splitlines())
            if line_count > self.max_lines_limit:
                return (
                    f"ERROR DE CONTRATO ASIMÉTRICO: Intentaste escribir {line_count} líneas en '{path}' "
                    f"con write_file (límite: {self.max_lines_limit} líneas). "
                    f"Delega la creación de este archivo al worker local usando delegate_task(output_path='{path}')."
                )
        safe_path = _resolve_safe(self.workspace, path)
        try:
            safe_path.parent.mkdir(parents=True, exist_ok=True)
            safe_path.write_text(content, encoding="utf-8")
            return f"OK: Archivo '{path}' escrito exitosamente ({len(content)} caracteres)."
        except Exception as e:
            return f"ERROR escribiendo '{path}': {e}"


class EditFileTool(BaseTool):
    def __init__(self, workspace: Path):
        self.workspace = workspace

    @property
    def name(self) -> str:
        return "edit_file"

    @property
    def description(self) -> str:
        return "Modifica un archivo existente reemplazando un bloque exacto de texto (target) con otro (replacement)."

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Ruta relativa del archivo a editar."},
                "target": {"type": "string", "description": "Fragmento exacto de texto a reemplazar (incluyendo espacios e identación)."},
                "replacement": {"type": "string", "description": "Nuevo contenido con el que reemplazar el target."},
            },
            "required": ["path", "target", "replacement"],
        }

    async def execute(self, path: str, target: str, replacement: str, **kwargs) -> str:
        safe_path = _resolve_safe(self.workspace, path)
        if not safe_path.exists():
            return f"ERROR: El archivo '{path}' no existe."

        try:
            content = safe_path.read_text(encoding="utf-8")
            count = content.count(target)
            if count == 0:
                return (
                    f"ERROR: No se encontró el bloque exacto 'target' en '{path}'. "
                    "Asegúrate de que los espacios, saltos de línea e identación coincidan exactamente."
                )
            if count > 1:
                return (
                    f"ERROR: El bloque 'target' aparece {count} veces en '{path}'. "
                    "Incluye más líneas de contexto alrededor para hacerlo único."
                )

            new_content = content.replace(target, replacement, 1)
            safe_path.write_text(new_content, encoding="utf-8")
            return f"OK: '{path}' actualizado (1 ocurrencia reemplazada)."
        except Exception as e:
            return f"ERROR editando '{path}': {e}"


class ListDirTool(BaseTool):
    def __init__(self, workspace: Path):
        self.workspace = workspace

    @property
    def name(self) -> str:
        return "list_dir"

    @property
    def description(self) -> str:
        return "Lista archivos y directorios dentro del workspace de forma multiplataforma, omitiendo carpetas pesadas (.git, node_modules, __pycache__, .venv)."

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Ruta relativa del directorio a listar. Por defecto '.'."},
                "max_depth": {"type": "integer", "description": "Profundidad máxima de recursión (1-4). Por defecto 2."},
            },
        }

    async def execute(self, path: str = ".", max_depth: int = 2, **kwargs) -> str:
        safe_dir = _resolve_safe(self.workspace, path)
        if not safe_dir.exists():
            return f"ERROR: El directorio '{path}' no existe."
        if not safe_dir.is_dir():
            return f"ERROR: '{path}' no es un directorio."

        depth_cap = max(1, min(int(max_depth), 4))
        entries: List[str] = []

        def _walk(current: Path, depth: int, prefix: str = ""):
            if depth > depth_cap or len(entries) >= 200:
                return
            try:
                items = sorted(current.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except PermissionError:
                return
            for item in items:
                if item.name in IGNORED_DIRS:
                    continue
                if len(entries) >= 200:
                    entries.append("... [Límite de 200 entradas alcanzado]")
                    return
                if item.is_dir():
                    entries.append(f"{prefix}{item.name}/")
                    _walk(item, depth + 1, prefix + "  ")
                else:
                    size = item.stat().st_size
                    entries.append(f"{prefix}{item.name} ({size} B)")

        _walk(safe_dir, 1)
        if not entries:
            return f"(Directorio '{path}' vacío)"
        return f"--- Contenido de '{path}' ---\n" + "\n".join(entries)


class GrepSearchTool(BaseTool):
    def __init__(self, workspace: Path):
        self.workspace = workspace

    @property
    def name(self) -> str:
        return "grep_search"

    @property
    def description(self) -> str:
        return "Busca un patrón de texto o expresión regular dentro de los archivos del workspace."

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Texto o regex a buscar."},
                "path": {"type": "string", "description": "Archivo o directorio relativo donde buscar. Por defecto '.'."},
                "max_results": {"type": "integer", "description": "Máximo número de coincidencias a devolver. Por defecto 40."},
            },
            "required": ["pattern"],
        }

    async def execute(self, pattern: str, path: str = ".", max_results: int = 40, **kwargs) -> str:
        safe_target = _resolve_safe(self.workspace, path)
        if not safe_target.exists():
            return f"ERROR: La ruta '{path}' no existe."

        try:
            regex = re.compile(pattern)
        except re.error as e:
            return f"ERROR: Expresión regular inválida '{pattern}': {e}"

        cap = max(1, min(int(max_results), 100))
        matches: List[str] = []

        files_to_scan: List[Path] = []
        if safe_target.is_file():
            files_to_scan = [safe_target]
        else:
            for root, dirs, files in os.walk(safe_target):
                dirs[:] = [d for d in sorted(dirs) if d not in IGNORED_DIRS]
                for f in sorted(files):
                    files_to_scan.append(Path(root) / f)

        for fp in files_to_scan:
            if len(matches) >= cap:
                break
            try:
                if fp.stat().st_size > 512_000:  # Omitir binarios/archivos > 500KB
                    continue
                text = fp.read_text(encoding="utf-8", errors="strict")
            except (UnicodeDecodeError, OSError):
                continue

            rel = fp.relative_to(self.workspace.resolve()).as_posix()
            for idx, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    matches.append(f"{rel}:{idx}: {line.strip()[:160]}")
                    if len(matches) >= cap:
                        break

        if not matches:
            return f"Sin coincidencias para '{pattern}' en '{path}'."
        return f"--- Coincidencias para '{pattern}' ({len(matches)}) ---\n" + "\n".join(matches)

