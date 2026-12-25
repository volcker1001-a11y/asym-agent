from __future__ import annotations

import ast
import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from ..core.llm import AsyncLLMClient, LLMTruncationError
from ..core.models import ModelEndpoint
from ..verification.post_write_check import async_run_post_write_verification
from ..worker.capability_tracker import log_delegation
from .base import BaseTool
from .filesystem import _atomic_write_text, _resolve_safe


_CLI_VALIDATORS: Dict[str, list[str]] = {
    ".js": ["node", "--check"],
    ".php": ["php", "-l"],
    ".sh": ["bash", "-n"],
}

_CODE_DATA_EXTS = {".py", ".js", ".ts", ".tsx", ".jsx", ".php", ".sh", ".json", ".html", ".css", ".sql", ".yaml", ".yml"}
_NON_CODE_DOC_EXTS = {".md", ".markdown", ".txt", ".rst", ".csv", ".svg"}

_PROSE_START_RE = re.compile(
    r"^(?:"
    r"claro|aquí\s+tienes|aqui\s+tienes|por\s+supuesto|ciertamente|a\s+continuación|"
    r"este\s+código|para\s+implementar|lo\s+siento|no\s+puedo|"
    r"certainly|of\s+course|sure|here\s+is|here's|below\s+is|i\s+have\s+created|"
    r"the\s+following|i\s+cannot|i\s+can't|sorry|unfortunately|note:"
    r")(?:$|[\s,:!.])",
    re.IGNORECASE,
)

_PLACEHOLDER_STUB_RE = re.compile(
    r"^\s*(?:#|//|/\*)\s*\.\.\.\s*(?:existing|rest|unchanged|código\s+existente|resto)",
    re.IGNORECASE | re.MULTILINE,
)

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

_LANG_BY_EXT: Dict[str, tuple[str, ...]] = {
    ".py": ("python", "py"),
    ".js": ("javascript", "js"),
    ".ts": ("typescript", "ts"),
    ".tsx": ("tsx", "typescript"),
    ".jsx": ("jsx", "javascript"),
    ".php": ("php",),
    ".sh": ("bash", "sh", "shell"),
    ".json": ("json",),
    ".html": ("html",),
    ".css": ("css",),
    ".sql": ("sql",),
    ".yaml": ("yaml", "yml"),
    ".yml": ("yaml", "yml"),
}


def _strip_thinking_blocks(text: str) -> str:
    """Elimina bloques <think>...</think> de modelos de razonamiento."""
    cleaned = _THINK_BLOCK_RE.sub("", text).strip()
    if "<think>" in cleaned.lower() and "</think>" not in cleaned.lower():
        # Bloque <think> sin cerrar: no devolver razonamiento crudo como código
        before = cleaned.split("<think>", 1)[0].strip()
        return before
    return cleaned


def _looks_like_prose(text: str, ext: str) -> bool:
    """Detecta si el worker devolvió prosa conversacional en lugar de un artefacto de código/datos."""
    if ext not in _CODE_DATA_EXTS:
        return False
    stripped = text.lstrip()
    if not stripped:
        return False
    first_line = stripped.splitlines()[0].strip()
    if first_line.startswith("```"):
        return True  # Fence sin cerrar que no se pudo extraer
    return bool(_PROSE_START_RE.match(first_line))


def _quick_syntax_check(dest_path: Path, content: str) -> Optional[str]:
    """Verificación determinista a costo $0 (sin LLM) según extensión y herramientas del entorno."""
    if not content.strip():
        return "EMPTY_OUTPUT_ERROR: El worker devolvió salida vacía."
    ext = dest_path.suffix.lower()
    if _looks_like_prose(content, ext):
        return "PROSE_ERROR: El worker devolvió prosa conversacional o fence sin cerrar en lugar de código/datos."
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
    cli_cmd = _CLI_VALIDATORS.get(ext)
    if cli_cmd and shutil.which(cli_cmd[0]):
        try:
            res = subprocess.run(
                [*cli_cmd, str(dest_path)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode != 0:
                err = (res.stderr or res.stdout).strip()[:300]
                return f"{ext.lstrip('.').upper()}_SYNTAX_ERROR: {err}"
        except Exception:
            pass
    return None


def _extract_error_line(syntax_err: str) -> Optional[int]:
    m = re.search(r"(?:línea|line)\s+(\d+)|:(\d+)(?::\d+)?", syntax_err or "", re.IGNORECASE)
    if not m:
        return None
    val = m.group(1) or m.group(2)
    return int(val) if val else None


def _excerpt_for_retry(content: str, syntax_err: str, limit: int = 8000) -> str:
    """
    Extracto de la entrega fallida para el prompt de reintento.
    Incluye cabecera y la ventana alrededor de la línea de error respetando 'limit'.
    """
    if len(content) <= limit:
        return content

    lines = content.splitlines()
    # Si es un archivo minificado de muy pocas líneas enormes, acotar directo
    head_lines = lines[:40]
    head = "\n".join(head_lines)
    if len(head) > limit // 2:
        head = head[: limit // 2]

    err_line = _extract_error_line(syntax_err)
    if not err_line or err_line <= len(head_lines):
        msg = head + "\n\n[... extracto: el artefacto completo supera el límite de contexto ...]"
        return msg[:limit]

    start = max(len(head_lines), err_line - 25)
    end = min(len(lines), err_line + 25)
    window = "\n".join(lines[start:end])
    marker = f"\n\n[... líneas {len(head_lines) + 1} a {start} omitidas ...]\n\n[ventana alrededor de la línea {err_line}, donde está el error]\n"
    footer = "\n\n[... resto omitido: entrega el artefacto COMPLETO corregido ...]"
    budget_for_window = max(200, limit - len(head) - len(marker) - len(footer))
    if len(window) > budget_for_window:
        window = window[:budget_for_window]
    result = head + marker + window + footer
    return result[:limit]


def _syntax_check_candidate(dest_path: Path, content: str) -> Optional[str]:
    """
    Valida el contenido SIN tocar el archivo destino mediante un temporal hermano.
    """
    tmp = dest_path.parent / (dest_path.name + ".asym-check" + dest_path.suffix)
    try:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(content, encoding="utf-8")
        return _quick_syntax_check(tmp, content)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


def _strip_code_fences(text: str, output_path: Optional[str] = None) -> str:
    """
    Elimina bloques <think>...</think> y extrae el código limpio desde fences ```lang ... ```
    (incluso precedido o seguido de prosa explicativa, o múltiples bloques).
    """
    no_think = _strip_thinking_blocks(text)
    stripped = no_think.strip()

    # 1. Coincidencia exacta de todo el texto envuelto en fences (3+ backticks)
    exact = re.match(r"^(`{3,})[a-zA-Z0-9_+-]*[^\r\n]*\r?\n(.*?)\r?\n\1$", stripped, re.DOTALL)
    if exact:
        return exact.group(2)

    is_markdown = bool(output_path and output_path.lower().endswith((".md", ".markdown")))
    if is_markdown:
        # Solo desemvolver si hay un bloque explícito ```markdown ... ```
        md_block = re.search(
            r"^(`{3,})(?:markdown|md)\s*\r?\n(.*?)\r?\n\1\s*$",
            stripped,
            re.DOTALL | re.MULTILINE | re.IGNORECASE,
        )
        if md_block:
            return md_block.group(2)
        return stripped

    # 2. Para archivos no-markdown, buscar bloques cerrados con fences al inicio de línea
    blocks = re.findall(
        r"^(`{3,})([a-zA-Z0-9_+-]*)\s*\r?\n(.*?)\r?\n\1\s*$",
        stripped,
        re.DOTALL | re.MULTILINE,
    )
    if blocks:
        ext = Path(output_path).suffix.lower() if output_path else ""
        preferred_langs = _LANG_BY_EXT.get(ext, ())
        if preferred_langs:
            matching = [b[2] for b in blocks if b[1].lower() in preferred_langs]
            if matching:
                return max(matching, key=len)
        # Fallback: el bloque de código más largo (evita tomar un snippet corto de bash previo)
        return max((b[2] for b in blocks), key=len)

    return stripped


def _strip_partial_code_chunk(raw_text: str, output_path: Optional[str] = None, *, is_continuation: bool = False) -> str:
    """
    Limpia bloques <think> y fences externos sin destruir la indentación inicial cuando se continúa un fragmento.
    """
    cleaned = _THINK_BLOCK_RE.sub("", raw_text)
    if "<think>" in cleaned.lower() and "</think>" not in cleaned.lower():
        cleaned = cleaned.split("<think>", 1)[0]

    # Eliminar solo saltos iniciales antes de un fence de apertura, conservando espacios de indentación si no hay fence
    lstripped = cleaned.lstrip("\r\n")
    is_markdown = bool(output_path and output_path.lower().endswith((".md", ".markdown")))
    if is_markdown and not is_continuation:
        fence_open = re.match(r"^(?:[^\r\n]{0,120}\r?\n)?(`{3,})(?:markdown|md)\s*\r?\n", lstripped, re.IGNORECASE)
    else:
        fence_open = re.match(r"^(?:[^\r\n]{0,120}\r?\n)?(`{3,})[a-zA-Z0-9_+-]*[^\r\n]*\r?\n", lstripped)

    if fence_open:
        cleaned = lstripped[fence_open.end() :]
    elif not is_continuation:
        cleaned = cleaned.lstrip()

    cleaned = re.sub(r"\r?\n`{3,}\s*$", "", cleaned)
    return cleaned


def _merge_continuation(prefix: str, chunk: str) -> str:
    """Une el prefijo guardado y la continuación deduplicando hasta 15 líneas solapadas en la frontera."""
    prefix_body = prefix.rstrip("\r\n")
    prefix_lines = prefix_body.splitlines()
    chunk_lines = chunk.splitlines()

    if not prefix_lines:
        return chunk
    if not chunk_lines:
        return prefix_body

    best_overlap = 0
    start_offset = 0
    for offset in (0, 1) if chunk_lines[0] == "" and len(chunk_lines) > 1 else (0,):
        tail_slice = chunk_lines[offset:]
        max_k = min(15, len(prefix_lines), len(tail_slice))
        for k in range(max_k, 0, -1):
            if [ln.rstrip() for ln in prefix_lines[-k:]] == [ln.rstrip() for ln in tail_slice[:k]]:
                best_overlap = k
                start_offset = offset
                break
        if best_overlap > 0:
            break

    remainder = chunk_lines[start_offset + best_overlap :]
    if not remainder:
        return prefix_body
    return prefix_body + "\n" + "\n".join(remainder)


def _summarize_artifact(dest_path: Path, content: str) -> str:
    """Extrae un resumen estructural compacto a costo $0 para evitar ceguera del Director."""
    ext = dest_path.suffix.lower()
    items: List[str] = []
    if ext == ".py":
        try:
            tree = ast.parse(content)
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))][:5]
                    suffix = f"({', '.join(methods)})" if methods else ""
                    items.append(f"class {node.name}{suffix}")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = [a.arg for a in node.args.args][:5]
                    items.append(f"def {node.name}({', '.join(args)})")
        except SyntaxError:
            pass
    elif ext in (".js", ".ts", ".jsx", ".tsx", ".php"):
        for m in re.finditer(
            r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function|class|const)\s+([A-Za-z0-9_$]+)",
            content,
            re.MULTILINE,
        ):
            items.append(m.group(1))
    elif ext == ".html":
        ids = re.findall(r'\bid=["\']([^"\']+)["\']', content)[:8]
        srcs = re.findall(r'(?:src|href)=["\']([^"\']+)["\']', content)[:6]
        if srcs:
            items.append("links=" + ",".join(srcs))
        if ids:
            items.append("ids=" + ",".join(ids))

    if not items:
        return ""
    summary = ", ".join(items[:10])
    if len(summary) > 320:
        summary = summary[:317] + "..."
    return f" Estructura: [{summary}]."


class DelegateTaskTool(BaseTool):
    """
    Herramienta de Delegación Asimétrica.
    Delega creación o parcheo incremental de archivos y subtareas al Worker táctico,
    validando sintaxis localmente antes de tocar el destino y devolviendo un resumen compacto al Director.
    """

    def __init__(
        self,
        worker_endpoint: ModelEndpoint,
        workspace: Optional[Path] = None,
        max_syntax_retries: int = 2,
        verify_after_write: bool = False,
        max_truncation_continuations: int = 2,
    ):
        self.worker_endpoint = worker_endpoint
        self.workspace = workspace
        self.max_syntax_retries = max_syntax_retries
        self.verify_after_write = verify_after_write
        self.max_truncation_continuations = max_truncation_continuations
        self._client = AsyncLLMClient(worker_endpoint)

    @staticmethod
    def _task_type_for(output_path: str) -> str:
        if not output_path:
            return "inline"
        suffix = Path(output_path).suffix.lower()
        return {
            ".py": "python",
            ".js": "javascript",
            ".ts": "typescript",
            ".tsx": "typescript",
            ".jsx": "javascript",
            ".html": "html",
            ".css": "css",
            ".md": "markdown",
            ".json": "json",
            ".php": "php",
            ".sh": "shell",
            ".go": "go",
            ".rs": "rust",
            ".sql": "sql",
            ".yaml": "yaml",
            ".yml": "yaml",
        }.get(suffix, "otro")

    def _log(
        self,
        output_path: str,
        input_size: int,
        output_size: int,
        success: bool,
        retries: int,
        task_description: str = "",
        mode: str = "write",
        error: str = "",
    ) -> None:
        """Alimenta la tarjeta de capacidades y guarda el encargo completo; un fallo de registro nunca rompe la delegación."""
        if self.workspace is None:
            return
        try:
            log_delegation(
                self.workspace,
                task_type=self._task_type_for(output_path),
                input_size=input_size,
                output_size=output_size,
                success=success,
                retries=retries,
                model=self.worker_endpoint.model,
                output_path=output_path,
                task_description=task_description,
                mode=mode,
                error=error,
            )
        except Exception:
            pass

    async def _generate_with_truncation_recovery(
        self,
        system_prompt: str,
        prompt: str,
        output_path: Optional[str],
        gen_kwargs: Dict[str, Any],
    ) -> Tuple[str, int]:
        """
        Ejecuta generate_text y, si el worker alcanza max_tokens conservando texto útil,
        continúa automáticamente desde las últimas líneas completas sin repetir el inicio.
        """
        try:
            return await self._client.generate_text(system_prompt, prompt, **gen_kwargs), 0
        except LLMTruncationError as exc:
            if self.max_truncation_continuations <= 0:
                raise
            assembled = _strip_partial_code_chunk(exc.partial_text, output_path=output_path, is_continuation=False)
            if not assembled.strip():
                raise
            if "\n" in assembled:
                assembled = assembled.rsplit("\n", 1)[0]

            cont_kwargs = {k: v for k, v in gen_kwargs.items() if k != "response_format"}
            for cont_idx in range(1, self.max_truncation_continuations + 1):
                anchor = "\n".join(assembled.splitlines()[-30:])
                cont_prompt = (
                    f"{prompt}\n\n"
                    "TU SALIDA ANTERIOR SE TRUNCÓ POR LÍMITE DE TOKENS. YA SE GUARDÓ EL PREFIJO HASTA ESTAS ÚLTIMAS LÍNEAS:\n"
                    f"```text\n{anchor}\n```\n\n"
                    "Continúa EXACTAMENTE desde la línea inmediatamente siguiente al final del fragmento anterior hasta completar el artefacto. "
                    "NO repitas el inicio ni agregues explicaciones."
                )
                try:
                    next_raw = await self._client.generate_text(system_prompt, cont_prompt, **cont_kwargs)
                    next_clean = _strip_partial_code_chunk(next_raw, output_path=output_path, is_continuation=True)
                    if next_clean.strip():
                        assembled = _merge_continuation(assembled, next_clean)
                    return assembled, cont_idx
                except LLMTruncationError as exc_next:
                    next_clean = _strip_partial_code_chunk(
                        exc_next.partial_text, output_path=output_path, is_continuation=True
                    )
                    if not next_clean.strip():
                        raise LLMTruncationError(str(exc_next), partial_text=assembled) from exc_next
                    if cont_idx < self.max_truncation_continuations and "\n" in next_clean:
                        next_clean = next_clean.rsplit("\n", 1)[0]
                    assembled = _merge_continuation(assembled, next_clean)
                    if cont_idx == self.max_truncation_continuations:
                        raise LLMTruncationError(
                            f"{exc_next} (truncado nuevamente tras {cont_idx} continuaciones automáticas; "
                            "divide en módulos más pequeños o usa mode='patch')",
                            partial_text=assembled,
                        ) from exc_next
            raise exc

    @property
    def name(self) -> str:
        return "delegate_task"

    @property
    def description(self) -> str:
        return (
            "Delega una tarea atómica y enfocada al modelo de ejecución táctico (barato o local). "
            "Úsalo para generar archivos nuevos (mode='write'), parchar una sección específica de un archivo grande "
            "(mode='patch' con 'target_block'), redactar contenido o analizar datos. "
            "Si pasas 'output_path', valida localmente antes de guardar y devuelve solo un resumen compacto."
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
                "mode": {
                    "type": "string",
                    "enum": ["write", "patch"],
                    "description": "Por defecto 'write' (archivo completo). Usa 'patch' junto a 'target_block' para modificar solo un bloque dentro de un archivo existente.",
                },
                "target_block": {
                    "type": "string",
                    "description": "Requerido cuando mode='patch'. Fragmento exacto existente en 'output_path' que el obrero debe reemplazar.",
                },
                "skip_verify": {
                    "type": "boolean",
                    "description": "Opcional. Pon true al escribir archivos intermedios de un cambio multifichero para diferir la suite hasta el último archivo.",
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
        mode: str = "write",
        target_block: Optional[str] = None,
        skip_verify: bool = False,
        **kwargs,
    ) -> str:
        system_prompt = (
            "Eres un obrero técnico de ejecución rápida y especializada. "
            "Tu labor es resolver la tarea asignada de forma directa, eficiente y precisa. "
            "REGLAS:\n"
            "1. Cumple estrictamente con la instrucción y el formato solicitado.\n"
            "2. No agregues charlas de cortesía, preámbulos ni etiquetas <think>.\n"
            "3. Entrega directamente el artefacto o solución solicitada."
        )
        if output_path:
            if mode == "patch":
                system_prompt += (
                    "\n4. Modo PARCHE: devuelve ÚNICAMENTE el bloque de reemplazo exacto (sin explicaciones ni el resto del archivo)."
                )
            else:
                system_prompt += (
                    "\n4. Tu salida se escribirá directamente en un archivo: NO incluyas explicaciones fuera del contenido del archivo ni abrevies con comentarios tipo '... existing code ...'."
                )

        user_prompt = (
            f"TAREA:\n{task_description}\n\n"
            f"CONTEXTO / DATOS:\n{context_snippet or 'Ninguno proporcionado.'}\n\n"
            f"FORMATO ESPERADO: {output_format}\n\n"
        )
        if mode == "patch" and target_block:
            user_prompt += f"BLOQUE ACTUAL A REEMPLAZAR:\n{target_block}\n\nProduce únicamente el bloque de reemplazo:"
        else:
            user_prompt += "Produce tu solución ahora:"

        wants_json = bool((output_path and output_path.lower().endswith(".json")) or ("json" in output_format.lower()))
        gen_kwargs: Dict[str, Any] = {}
        if wants_json and mode != "patch":
            gen_kwargs["response_format"] = {"type": "json_object"}

        input_size = len(task_description) + len(context_snippet)

        if not output_path:
            if not wants_json:
                try:
                    raw = await self._client.generate_text(system_prompt, user_prompt)
                except Exception as e:
                    self._log(
                        "",
                        input_size,
                        len(getattr(e, "partial_text", "")),
                        success=False,
                        retries=0,
                        task_description=task_description,
                        mode="inline",
                        error=str(e),
                    )
                    return f"ERROR en delegación a worker '{self.worker_endpoint.model}': {e}"
                clean = _strip_thinking_blocks(raw)
                self._log(
                    "",
                    input_size,
                    len(clean),
                    success=True,
                    retries=0,
                    task_description=task_description,
                    mode="inline",
                )
                if len(clean) > 6000:
                    clean = clean[:6000] + "\n... [SALIDA DEL WORKER ACOTADA A 6000 CHARS]"
                return f"--- RESULTADO DEL OBRERO TÁCTICO ({self.worker_endpoint.model}) ---\n{clean}"

            # Modo JSON estructurado sin output_path: validar y autorreparar antes de devolver al Director
            inline_prompt = user_prompt
            total_attempts = 1 + max(0, self.max_syntax_retries)
            last_json_err = ""
            for attempt in range(1, total_attempts + 1):
                try:
                    raw = await self._client.generate_text(system_prompt, inline_prompt, **gen_kwargs)
                except Exception as e:
                    self._log(
                        "",
                        input_size,
                        len(getattr(e, "partial_text", "")),
                        success=False,
                        retries=attempt - 1,
                        task_description=task_description,
                        mode="inline",
                        error=str(e),
                    )
                    return f"ERROR en delegación a worker '{self.worker_endpoint.model}': {e}"
                clean = _strip_code_fences(raw, output_path="__inline__.json")
                try:
                    json.loads(clean)
                    self._log(
                        "",
                        input_size,
                        len(clean),
                        success=True,
                        retries=attempt - 1,
                        task_description=task_description,
                        mode="inline",
                    )
                    if len(clean) > 6000:
                        clean = clean[:6000] + "\n... [SALIDA DEL WORKER ACOTADA A 6000 CHARS]"
                    return f"--- RESULTADO DEL OBRERO TÁCTICO ({self.worker_endpoint.model}) ---\n{clean}"
                except json.JSONDecodeError as je:
                    last_json_err = f"JSON_ERROR (línea {je.lineno}): {je.msg}"
                    if attempt < total_attempts:
                        inline_prompt = (
                            f"{user_prompt}\n\n"
                            f"TU SALIDA ANTERIOR NO ES JSON VÁLIDO: {last_json_err}\n"
                            f"Salida anterior:\n{clean[:2000]}\n\n"
                            "Devuelve ÚNICAMENTE un JSON válido sin texto ni comentarios alrededor."
                        )
            self._log(
                "",
                input_size,
                0,
                success=False,
                retries=total_attempts - 1,
                task_description=task_description,
                mode="inline",
                error=last_json_err,
            )
            return (
                f"ADVERTENCIA: Obrero ({self.worker_endpoint.model}) no generó JSON válido "
                f"tras {total_attempts} intentos -> {last_json_err}"
            )

        if self.workspace is None:
            return "ERROR: 'output_path' especificado pero el tool no tiene workspace configurado."
        try:
            safe_dest = _resolve_safe(self.workspace, output_path)
        except PermissionError as e:
            self._log(
                output_path,
                input_size,
                0,
                success=False,
                retries=0,
                task_description=task_description,
                mode=mode,
                error=str(e),
            )
            return f"ERROR de seguridad en output_path: {e}"

        existing_content: Optional[str] = None
        existing_lines = 0
        if safe_dest.exists():
            try:
                existing_content = safe_dest.read_text(encoding="utf-8", errors="replace")
                existing_lines = len(existing_content.splitlines())
            except OSError:
                existing_content = None

        if mode == "patch":
            patch_err: Optional[str] = None
            if not target_block:
                patch_err = "ERROR: mode='patch' requiere 'target_block' con el fragmento exacto a reemplazar."
            elif existing_content is None:
                patch_err = f"ERROR: mode='patch' requiere que '{output_path}' exista previamente."
            else:
                occurrences = existing_content.count(target_block)
                if occurrences != 1:
                    patch_err = (
                        f"ERROR en mode='patch': 'target_block' aparece {occurrences} veces en '{output_path}' "
                        "(debe aparecer exactamente 1 vez)."
                    )
            if patch_err:
                self._log(
                    output_path,
                    input_size,
                    0,
                    success=False,
                    retries=0,
                    task_description=task_description,
                    mode=mode,
                    error=patch_err,
                )
                return patch_err

        allow_shrink = any(
            kw in task_description.lower()
            for kw in ("reescrib", "reemplaz", "simplific", "elimin", "refactor", "rewrite", "replace", "simplify", "remove")
        )

        prompt = user_prompt
        total_attempts = 1 + max(0, self.max_syntax_retries)
        line_count = 0
        syntax_err: Optional[str] = None
        clean_content = ""
        total_continuations = 0

        for attempt in range(1, total_attempts + 1):
            try:
                result, cont_used = await self._generate_with_truncation_recovery(
                    system_prompt, prompt, output_path=output_path, gen_kwargs=gen_kwargs
                )
                total_continuations += cont_used
            except Exception as e:
                partial_len = len(getattr(e, "partial_text", ""))
                self._log(
                    output_path,
                    input_size,
                    partial_len,
                    success=False,
                    retries=(attempt - 1) + total_continuations,
                    task_description=task_description,
                    mode=mode,
                    error=str(e),
                )
                return (
                    f"ERROR en delegación a worker '{self.worker_endpoint.model}': {e} "
                    f"(el archivo '{output_path}' NO fue modificado)."
                )

            candidate_piece = result if cont_used > 0 else _strip_code_fences(result, output_path=output_path)

            if mode == "patch" and existing_content is not None and target_block is not None:
                if not candidate_piece.strip():
                    syntax_err = "EMPTY_OUTPUT_ERROR: El worker devolvió un parche vacío."
                    clean_content = candidate_piece
                else:
                    clean_content = existing_content.replace(target_block, candidate_piece, 1)
                    syntax_err = await asyncio.to_thread(_syntax_check_candidate, safe_dest, clean_content)
            else:
                clean_content = candidate_piece
                new_lines = len(clean_content.splitlines())
                if safe_dest.exists() and safe_dest.stat().st_size > 200 and _PLACEHOLDER_STUB_RE.search(clean_content):
                    syntax_err = "TRUNCATION_STUB_ERROR: El worker abrevió el archivo con comentarios '... existing code ...'."
                elif existing_lines >= 80 and not allow_shrink and new_lines < existing_lines * 0.4:
                    syntax_err = (
                        f"SHRINKAGE_ERROR: El archivo original tenía {existing_lines} líneas y tu entrega solo tiene {new_lines}. "
                        "Entrega el archivo COMPLETO sin omitir funciones o pide mode='patch'."
                    )
                else:
                    syntax_err = await asyncio.to_thread(_syntax_check_candidate, safe_dest, clean_content)

            line_count = len(clean_content.splitlines())
            if syntax_err is None:
                _atomic_write_text(safe_dest, clean_content)

                verify_note = ""
                verify_ok = True
                if (
                    self.verify_after_write
                    and not skip_verify
                    and self.workspace is not None
                    and safe_dest.suffix.lower() not in _NON_CODE_DOC_EXTS
                ):
                    verification = await async_run_post_write_verification(self.workspace)
                    if verification["status"] == "success":
                        verify_note = " Verificación post-escritura: suite del workspace en VERDE."
                    elif verification["status"] == "failure":
                        verify_ok = False
                        parts = [
                            verification.get("reason", ""),
                            verification.get("stdout_summary", ""),
                            verification.get("stderr_summary", ""),
                        ]
                        detail = " | ".join(p.strip() for p in parts if p and p.strip())
                        verify_note = f" Verificación post-escritura: suite en ROJO -> {detail[-400:]}"

                self._log(
                    output_path,
                    input_size,
                    len(clean_content),
                    success=verify_ok,
                    retries=(attempt - 1) + total_continuations,
                    task_description=task_description,
                    mode=mode,
                    error="" if verify_ok else verify_note.strip(),
                )
                extra_parts: List[str] = []
                if total_continuations > 0:
                    extra_parts.append(f"continuado automáticamente en {total_continuations} tramo(s)")
                if attempt > 1:
                    extra_parts.append(f"tras {attempt - 1} reintento(s) local(es)")
                extra = f", {', '.join(extra_parts)}" if extra_parts else ""
                struct_summary = _summarize_artifact(safe_dest, clean_content)
                return (
                    f"OK: Obrero ({self.worker_endpoint.model}) escribió directamente en '{output_path}' "
                    f"({line_count} líneas, {len(clean_content)} caracteres, sintaxis OK{extra})."
                    f"{struct_summary}{verify_note}"
                )

            if attempt < total_attempts:
                if mode == "patch":
                    prompt = (
                        f"{user_prompt}\n\n"
                        f"TU PARCHE ANTERIOR PROVOCÓ UN ERROR AL INTEGRARSE: {syntax_err}\n"
                        f"Bloque generado:\n{candidate_piece[:3000]}\n\n"
                        "Corrige el bloque de reemplazo respetando la indentación y sintaxis, sin explicaciones."
                    )
                else:
                    prompt = (
                        f"{user_prompt}\n\n"
                        f"TU ENTREGA ANTERIOR FALLÓ LA VALIDACIÓN ESTÁTICA: {syntax_err}\n"
                        f"Entrega anterior:\n{_excerpt_for_retry(clean_content, syntax_err)}\n\n"
                        "Corrige el error y entrega el artefacto COMPLETO de nuevo, sin explicaciones."
                    )

        # Agotados los intentos: NUNCA sobrescribir el archivo destino con contenido roto.
        self._log(
            output_path,
            input_size,
            len(clean_content),
            success=False,
            retries=(total_attempts - 1) + total_continuations,
            task_description=task_description,
            mode=mode,
            error=syntax_err or "static_validation_failed",
        )
        return (
            f"ADVERTENCIA: Obrero ({self.worker_endpoint.model}) falló la validación estática para '{output_path}' "
            f"-> {syntax_err} (tras {total_attempts} intentos locales; '{output_path}' NO fue sobrescrito)."
        )
