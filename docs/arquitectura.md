# Arquitectura (v0.3)

## Flujo de una tarea

1. El usuario envía un objetivo al CLI (`asym-agent run ...`).
2. Antes del turno 1, `probe_environment()` inspecciona el entorno real del workspace (SO, shell efectivo, entornos virtuales `.venv`/`node_modules/.bin`, manifiestos y servicios locales activos como Ollama, llama-server o ComfyUI).
3. El **Orquestador** (modelo frontera vía `AsyncLLMClient` con streaming SSE y reintentos) ejecuta el bucle ReAct en vivo: explora (`list_dir`, `grep_search`, `read_file`), gestiona checklist (`manage_tasks`), carga skills bajo demanda (`read_skill`) y verifica con herramientas reales (`run_command`).
4. Para generación o parcheo incremental de artefactos, el Orquestador invoca `delegate_task` (`mode="write"` o `mode="patch"`):
   - El **Worker local/económico** (`Ollama` o `llama.cpp`) produce el contenido sin bucle anidado de herramientas.
   - `DelegateTaskTool` limpia bloques `<think>` y fences, rechaza prosa o salidas vacías, valida sintaxis en un temporal hermano a costo \$0 y reintenta localmente en el Worker antes de escalar errores. Si agota reintentos, **nunca** sobrescribe el archivo previo.
   - Al éxito, devuelve al Orquestador solo un resumen compacto con los símbolos/estructura extraídos (AST/tags) y, cuando aplica, el resultado asíncrono de la suite del workspace (`post_write_check.py`).
5. Cada turno se guarda de forma atómica en `.asym_session.json` (con compactación en contexto y disco) y las métricas por modelo se registran en `.asym_delegation_log.jsonl`.

## Piezas clave

- **Motor ReAct (`asym_agent/core/engine.py`)** — Bucle asíncrono con compactación selectiva (preserva `read_skill`), detección de bucles fallidos y reanudación (`--resume`).
- **Cliente LLM (`asym_agent/core/llm.py`)** — HTTP pooling, reintentos con backoff tanto en Orquestador como en Worker (`generate_text`), detección de errores SSE en HTTP 200 y truncamientos `finish_reason="length"`.
- **Sonda de Entorno (`asym_agent/core/environment.py`)** — Descubrimiento multiplataforma de runtimes, venvs locales, manifiestos y puertos de servicios locales.
- **Sandbox (`asym_agent/tools/terminal.py`, `filesystem.py`)** — Aislamiento de workspace contra symlinks externos, filtrado de credenciales (`*_API_KEY`, `*_TOKEN*`) en subprocesos y lectura acotada de streams.
- **Worker local** — Cualquier endpoint compatible con OpenAI (`Ollama`, `llama.cpp` con `Qwen4-35B-A3B`, etc.).

## Riesgos y mitigaciones

- **Salida conversacional o truncada del Worker:** Mitigado por `_strip_thinking_blocks`, `_strip_code_fences`, `_looks_like_prose`, detección de stubs `... existing code ...` y protección contra sobrescritura en fallo.
- **Ceguera de integración entre módulos:** Mitigado por resúmenes estructurales deterministas en el retorno de `delegate_task` y modo incremental `mode="patch"`.
- **Dependencia de entorno local:** Mitigado por sonda automática de `.venv` / `node_modules/.bin` / puertos locales y `ASYM_VERIFY_CMD` configurable.
