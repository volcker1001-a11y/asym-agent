from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional
from ..core.llm import AsyncLLMClient
from ..core.models import ModelEndpoint
from .base import BaseTool
from .filesystem import _resolve_safe


def _quick_syntax_check(dest_path: Path, content: str) -> Optional[str]:
    """Verificación determinista a costo $0 (sin LLM) según extensión."""
    ext = dest_path.suffix.lower()
    if ext == ".py":
        try:
            ast.parse(content)
            return None
        except SyntaxError as e:
            return f"SYNTAX_ERROR (línea {e.lineno}): {e.msg}"
    if ext == ".json":
        try:
            json.loads(content)
            return None
        except json.JSONDecodeError as e:
            return f"JSON_ERROR (línea {e.lineno}): {e.msg}"
    if ext == ".js" and shutil.which("node"):
        try:
            res = subprocess.run(
                ["node", "--check", str(dest_path)],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode != 0:
                err = (res.stderr or res.stdout).strip()[:300]
                return f"JS_SYNTAX_ERROR: {err}"
        except Exception:
            pass
    return None


def _strip_code_fences(text: str, output_path: Optional[str] = None) -> str:
    """
    Si el modelo local devolvió el archivo envuelto en un bloque ```lang ... ```
    (incluso precedido o seguido de prosa explicativa), extrae su interior limpio.
    """
    stripped = text.strip()
    # 1. Coincidencia exacta de todo el texto envuelto en fences
    exact = re.match(r"^```[a-zA-Z0-9_+-]*\r?\n(.*?)\r?\n```$", stripped, re.DOTALL)
    if exact:
        return exact.group(1)

    # 2. Para archivos que no son markdown, extraer el bloque de código aunque haya charla antes/después
    is_markdown = bool(output_path and output_path.lower().endswith((".md", ".markdown")))
    if not is_markdown:
        embedded = re.search(r"```[a-zA-Z0-9_+-]*\r?\n(.*?)\r?\n```", stripped, re.DOTALL)
        if embedded:
            return embedded.group(1)

    return text


class DelegateTaskTool(BaseTool):
    """
    Herramienta de Delegación Asimétrica.
    Permite al Orquestador (modelo caro/potente) delegar una subtarea pesada o rutinaria
    al Worker Táctico (modelo barato o local en Ollama/vLLM) con un contrato limpio de entrada/salida.
    Si se especifica 'output_path', el resultado se escribe directamente en disco ahorrando tokens al Orquestador.
    """

    def __init__(
        self,
        worker_endpoint: ModelEndpoint,
        workspace: Optional[Path] = None,
        max_syntax_retries: int = 2,
    ):
        self.worker_endpoint = worker_endpoint
        self.workspace = workspace
        self.max_syntax_retries = max_syntax_retries
        self._client = AsyncLLMClient(worker_endpoint)

    @property
    def name(self) -> str:
        return "delegate_task"

    @property
    def description(self) -> str:
        return (
            "Delega una tarea atómica y enfocada al modelo de ejecución táctico (barato o local). "
            "Úsalo para escribir código completo de una función o archivo, redactar contenido o "
            "generar pruebas unitarias. Si pasas 'output_path', el archivo se escribe directamente en disco."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "task_description": {
                    "type": "string",
                    "description": "Instrucción precisa de lo que el obrero debe producir o resolver.",
                },
                "context_snippet": {
                    "type": "string",
                    "description": "Fragmentos relevantes de código, firmas, errores o datos necesarios para resolver la tarea.",
                },
                "output_format": {
                    "type": "string",
                    "description": "Formato esperado de la salida (ej: 'solo código Python sin markdown', 'markdown', 'json').",
                },
                "output_path": {
                    "type": "string",
                    "description": "Opcional. Ruta relativa en el workspace donde guardar el resultado directamente sin devolverlo entero al Orquestador.",
                },
            },
            "required": ["task_description"],
        }

    async def execute(
        self,
        task_description: str,
        context_snippet: str = "",
        output_format: str = "texto o código directo",
        output_path: Optional[str] = None,
        **kwargs,
    ) -> str:
        system_prompt = (
            "Eres un obrero técnico de ejecución rápida y especializada. "
            "Tu labor es resolver la tarea asignada de forma directa, eficiente y precisa. "
            "REGLAS:\n"
            "1. Cumple estrictamente con la instrucción y el formato solicitado.\n"
            "2. No agregues charlas de cortesía ni preámbulos innecesarios.\n"
            "3. Entrega directamente el artefacto o solución solicitada."
        )
        if output_path:
            system_prompt += "\n4. Tu salida se escribirá directamente en un archivo: NO incluyas explicaciones fuera del contenido del archivo."

        user_prompt = (
            f"TAREA:\n{task_description}\n\n"
            f"CONTEXTO / DATOS:\n{context_snippet or 'Ninguno proporcionado.'}\n\n"
            f"FORMATO ESPERADO: {output_format}\n\n"
            "Produce tu solución ahora:"
        )

        if not output_path:
            try:
                result = await self._client.generate_text(system_prompt, user_prompt)
            except Exception as e:
                return f"ERROR en delegación a worker '{self.worker_endpoint.model}': {e}"
            return f"--- RESULTADO DEL OBRERO TÁCTICO ({self.worker_endpoint.model}) ---\n{result}"

        # Con output_path: escritura directa a disco + autorreparación local.
        # Si la validación estática falla, el error se devuelve al OBRERO (tokens
        # locales, baratos) hasta agotar los reintentos; solo entonces se escala
        # la advertencia al Orquestador (tokens caros).
        if self.workspace is None:
            return "ERROR: 'output_path' especificado pero el tool no tiene workspace configurado."
        try:
            safe_dest = _resolve_safe(self.workspace, output_path)
        except PermissionError as e:
            return f"ERROR de seguridad en output_path: {e}"

        prompt = user_prompt
        total_attempts = 1 + max(0, self.max_syntax_retries)
        line_count = 0
        syntax_err: Optional[str] = None
        for attempt in range(1, total_attempts + 1):
            try:
                result = await self._client.generate_text(system_prompt, prompt)
            except Exception as e:
                return f"ERROR en delegación a worker '{self.worker_endpoint.model}': {e}"

            clean_content = _strip_code_fences(result, output_path=output_path)
            safe_dest.parent.mkdir(parents=True, exist_ok=True)
            safe_dest.write_text(clean_content, encoding="utf-8")
            line_count = len(clean_content.splitlines())
            syntax_err = _quick_syntax_check(safe_dest, clean_content)
            if syntax_err is None:
                extra = f", tras {attempt - 1} reintento(s) local(es)" if attempt > 1 else ""
                return (
                    f"OK: Obrero ({self.worker_endpoint.model}) escribió directamente en '{output_path}' "
                    f"({line_count} líneas, {len(clean_content)} caracteres, sintaxis OK{extra})."
                )
            if attempt < total_attempts:
                prompt = (
                    f"TAREA ORIGINAL:\n{task_description}\n\n"
                    f"CONTEXTO / DATOS:\n{context_snippet or 'Ninguno proporcionado.'}\n\n"
                    f"TU ENTREGA ANTERIOR FALLÓ LA VALIDACIÓN ESTÁTICA: {syntax_err}\n"
                    f"Entrega anterior:\n{clean_content[:4000]}\n\n"
                    "Corrige el error y entrega el artefacto COMPLETO de nuevo, sin explicaciones.\n"
                    f"FORMATO ESPERADO: {output_format}"
                )

        return (
            f"ADVERTENCIA: Obrero ({self.worker_endpoint.model}) escribió en '{output_path}' "
            f"({line_count} líneas), pero falló la validación estática -> {syntax_err} "
            f"(tras {total_attempts} intentos locales)."
        )
