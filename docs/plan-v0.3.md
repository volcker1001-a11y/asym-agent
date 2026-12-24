# Plan de trabajo v0.3 — Endurecimiento Red Team y Contrato Agnóstico

**Fecha:** 24 dic 2026 · **Base:** `v0.2` (`601305c`)  
**Propósito:** Dejar constancia trazable de las auditorías técnicas (arquitectura, tests/CI, documentación y 3 equipos *Red Team*) y de cada mejora implementada frente a los supuestos rotos detectados.

---

## Hallazgos base (pre-v0.3, ya aplicados)

- [x] **Streaming SSE del Orquestador con reintentos y timeouts granulares** (`asym_agent/core/llm.py`): `chat_react()` en modo streaming reintenta hasta 3 veces ante `429`/`5xx`/`ConnectError`/`TimeoutException` antes de emitir tokens, usando `httpx.Timeout(connect=15.0, read=..., write=30.0, pool=15.0)`.
- [x] **Exit code 5 de `pytest`** (`asym_agent/verification/post_write_check.py`): "no tests collected" devuelve `status="skipped"` en lugar de `"failure"`.
- [x] **Visibilidad en sesiones corruptas** (`asym_agent/core/session.py`): `SessionStore.load()` registra `logger.warning(...)` al fallar el parseo.
- [x] **Empaquetado y CI** (`pyproject.toml`, `.github/workflows/ci.yml`): versión `0.2.0`, extras `[project.optional-dependencies] dev`, `pip install -e ".[dev]"`, `ruff check --select E9,F63,F7,F82 .` y `scripts/check_env_consistency.py`.

---

## Frentes de ataque v0.3 (Red Team -> Implementación)

### Frente 4 — Capa LLM blindada (`asym_agent/core/llm.py`, `asym_agent/core/models.py`)
- **Problemas detectados:**
  - `generate_text()` (el Worker local) tiene 0 reintentos ante `503 Loading model`, `429` o microcortes.
  - `_post_chat()`, `generate_text()` y `chat_react()` no capturan `httpx.RemoteProtocolError` / `httpx.ReadError` / `httpx.StreamError` a mitad de stream.
  - Payloads SSE con HTTP 200 y `{"error": ...}` (sin `choices`) se ignoran silenciosamente y producen `""` o `Message(content=None, tool_calls=None)`, simulando éxito.
  - No se detecta `finish_reason="length"` ni EOF sin `[DONE]`.
  - `_parse_tool_calls()` falla con `ValidationError` de Pydantic si el modelo devuelve JSON válido no-objeto (`[]`, `null`, `123`), y asigna `"call_default"` duplicado si faltan IDs.
  - Se instancia un `httpx.AsyncClient` nuevo por cada petición y reintento en lugar de reutilizar un pool.
- **Estado:** `[x] Hecho (24 dic)` — Añadido pooling opcional (`__aenter__`/`aclose`), reintentos en `generate_text()` (worker), captura de `RemoteProtocolError`/`ReadError`, detección de errores SSE en HTTP 200 y truncamientos `finish_reason="length"` / EOF sin `[DONE]`, saneamiento de argumentos no-dict y `IDs` únicos en `_parse_tool_calls()`, y `content=""` seguro en `Message.to_llm_dict()`.

### Frente 5 — Sandbox, Terminal, Sesión y Compactación (`terminal.py`, `filesystem.py`, `session.py`, `engine.py`)
- **Problemas detectados:**
  - `TerminalTool` hereda todo `os.environ` (incluyendo `DEEPSEEK_API_KEY` de `.env`), no cierra `stdin` (`DEVNULL`) y buferea stdout/stderr sin límite antes de recortar.
  - `GrepSearchTool` y `ListDirTool` siguen *symlinks* fuera del workspace (exfiltración, loops, fallo en symlinks rotos o bloqueo en FIFOs).
  - `.asym_session.json` y `.asym_delegation_log.jsonl` contaminan `list_dir` y `grep_search`.
  - `_compact_messages()` trunca salidas tempranas importantes (como `read_skill`), no compacta `tool_calls` grandes y nunca compacta el historial guardado en disco.
  - `SessionStore.save()` usa un `.tmp` fijo susceptible a colisiones, y `--resume` no reconstruye el `SYSTEM` prompt ni maneja sesiones ya terminadas o agotadas en `max_react_turns`.
  - Llamadas síncronas bloqueantes (`input()`, `subprocess.run`) dentro de `async`.
- **Estado:** `[x] Hecho (24 dic)` — `TerminalTool` filtra secretos del entorno padre (`API_KEY`/`SECRET`/`TOKEN`...), antepone binarios locales (`.venv`, `node_modules/.bin`), cierra `stdin=DEVNULL`, acota lectura de streams (`_read_stream_bounded`) y ejecuta `confirm_callback` / `taskkill` sin bloquear el event loop. `filesystem.py` bloquea escapes por symlinks, FIFOs y oculta `.asym_session.json` / `.asym_delegation_log.jsonl`. `SessionStore` usa `tempfile.mkstemp` único y sanea turnos incompletos al cargar. `ReActEngine._compact_messages()` preserva salidas de `read_skill`, compacta argumentos grandes y acota el historial persistido; `--resume` reconstruye el prompt del sistema, acepta nuevo objetivo si la sesión previa cerró y evita el bucle de 0 turnos; detector de fallos repetidos consecutivos activo.

### Frente 3 — Sonda de entorno real (`asym_agent/core/environment.py`, `engine.py`, `cli.py`)
- **Problemas detectados:**
  - `_detect_environment()` solo revisa 11 binarios en `PATH`; ignora `.venv`/`venv`/`node_modules/.bin`/`vendor/bin`, manifiestos (`pyproject.toml`, `package.json`, `composer.json`, `Cargo.toml`, `Dockerfile`, `Makefile`), servicios locales activos y shell efectivo en Windows vs Linux.
  - `cli.py` carga `.env` del CWD antes de resolver `--workspace`.
- **Estado:** `[x] Hecho (24 dic)` — Nuevo módulo `asym_agent/core/environment.py` (`probe_environment`) detecta SO/arquitectura, shell real (`cmd.exe` vs POSIX), runtimes globales evitando el alias vacío de Windows Store, herramientas locales en `.venv`/`node_modules/.bin`/`vendor/bin`, manifiestos/`npm scripts` y puertos locales activos (`Ollama`, `llama-server`, `ComfyUI`, `Gradio`, `PostgreSQL`, `Redis`). `cli.py` precarga `<workspace>/.env` y `.env` del CWD antes de evaluar defaults.

### Frente 1 — Contrato limpio Worker ↔ Director (`delegate.py`, `capability_tracker.py`, `engine.py`)
- **Problemas detectados:**
  - Al agotarse reintentos en `delegate_task`, se sobrescribe `safe_dest` con código/prosa rota.
  - Salidas vacías `""` o `<think>...</think>` engañan a `_looks_like_prose` y a `_quick_syntax_check`.
  - `_looks_like_prose` con `startswith` sin frontera de palabra puede dar falsos positivos en variables (`claro_api_key`, `sure_flag`).
  - `_strip_code_fences` toma el primer bloque (atrapando código dentro de `<think>`) y falla con fences de 4 backticks o prosa alrededor en Markdown.
  - `_excerpt_for_retry` solo entiende `"línea N"` (ciego a errores de `node --check`, `php -l`, `bash -n`).
  - `delegate_task` sin `output_path` devuelve texto crudo sin limpiar al Director.
  - Contradicción entre Regla 5 ("prohibido `read_file`") y `web-dev/SKILL.md`: el Director queda ciego a los símbolos/IDs escritos.
- **Estado:** `[x] Hecho (24 dic)` — `DelegateTaskTool` ya no sobrescribe el archivo destino al agotar reintentos; elimina `<think>...</think>`, rechaza salidas vacías y stubs tipo `# ... existing code ...`, valida prosa con fronteras de palabra, soporta fences de 3+ backticks eligiendo el bloque del lenguaje esperado o el mayor, extrae líneas de error multiplataforma (`.py`/`.json`/`.js`/`.php`/`.sh`), acota salidas sin `output_path`, y devuelve un resumen estructural determinista (`_summarize_artifact`) eliminando la Regla 5 contradictoria. `capability_tracker.py` separa estadísticas por modelo y evita el límite `0` en arranque en frío.

### Frente 2 — Edición incremental y verificación desacoplada (`delegate.py`, `post_write_check.py`, `filesystem.py`, `engine.py`)
- **Problemas detectados:**
  - `delegate_task` solo sabe reescribir archivos completos, causando truncamientos o `# ... existing code ...` en archivos grandes.
  - `post_write_check.py` corre `pytest`/`npm test` tras *cada* escritura (incluso `.md` o archivos intermedios), usa `sys.executable` en vez del `.venv` del workspace, cuelga 60s con watchers (`vitest`/`jest --watch`) y `delegate.py` descarta `stderr_summary`.
  - `engine.py` y `cli.py` asumen desarrollo web/código en vez de ser agnósticos de tarea.
- **Estado:** `[x] Hecho (24 dic)` — `delegate_task` incorpora `mode="patch"` + `target_block` para modificaciones incrementales validadas sobre el archivo completo sin reescribir desde cero. `post_write_check.py` prioriza el Python del `.venv` local, soporta `ASYM_VERIFY_CMD`, `go test`, `cargo check`, `phpunit` y `npm test` con `CI=true` (omitiendo el stub de `npm init`), expone `async_run_post_write_verification` sin bloquear el event loop, y `delegate.py` omite verificación de suite en archivos de documentación/activos e incluye `stderr_summary` en fallos. Prompts del motor y `cli.py` alineados como generalistas agnósticos de tarea.

---

## Verificación y trazabilidad (24 dic 2026)

- **Nuevos tests de endurecimiento (`tests/test_asym_agent/test_v3_hardening.py`):** 11 pruebas nuevas cubriendo limpieza de `<think>`, anti-prosa sin falsos positivos en identificadores, `mode="patch"`, ventanas de error JS/PHP, preservación de `read_skill` en compactación, filtrado de credenciales en `TerminalTool`, bloqueo de symlinks externos, saneamiento de sesión, `probe_environment`, skip de `npm init` y manejo de errores SSE / JSON no-dict en `AsyncLLMClient`.
- **Chequeos estáticos en VM:**
  - `ruff check --select E9,F63,F7,F82 .` → `All checks passed!`
  - `python3 scripts/check_env_consistency.py` → `OK: .env.example está sincronizado con el código.` (incluyendo `ASYM_VERIFY_CMD` en `.env.example`).
- **Ejecución de pruebas:**
  - Suite completa (30 pruebas previas + 11 pruebas v0.3) ejecutada con resultado verde en el runner offline de la VM (usando shim en memoria para `httpx`/`pytest` por ausencia de acceso a PyPI en el VM).
  - Para correr la suite nativa completa en entorno local o CI: `pip install -e ".[dev]" && pytest tests/test_asym_agent/ -v`.
- **Documentación alineada:** `docs/arquitectura.md` actualizado a arquitectura v0.3.

---

## Ronda 2 — Endurecimiento de riesgos de producción (24 dic 2026)

1. **`TerminalTool` (`asym_agent/tools/terminal.py`):**
   - `[x]` Precisar filtrado de secretos para no eliminar `SSH_AUTH_SOCK` ni romper `git` por SSH.
   - `[x]` `_StreamDrain` + drenado acotado de 0.5s tras `proc.wait()` (nota: en `asyncio`, procesos en background requieren redirigir `>/dev/null 2>&1 &` para cerrar los pipes del hijo y liberar `proc.wait()` de inmediato).
2. **Escritura atómica y guardia anti-encogimiento (`delegate.py`, `filesystem.py`, `models.py`, `cli.py`):**
   - `[x]` Reemplazar `write_text()` directo por `_atomic_write_text` (`mkstemp` + `os.replace` preservando permisos) en `delegate.py`, `WriteFileTool` y `EditFileTool`.
   - `[x]` Detectar encogimiento silencioso (`SHRINKAGE_ERROR`) en `delegate_task(mode="write")` sobre archivos existentes >= 80 líneas para impedir mutilación sin `mode="patch"`.
   - `[x]` Exponer `skip_verify: bool = False` en `delegate_task` y `--no-verify` / `AgentConfig.verify_after_write` en `cli.py`/`models.py`.
3. **Presupuesto real de contexto y telemetría (`engine.py`, `llm.py`):**
   - `[x]` Añadir tope de presupuesto global (`max_context_chars=120_000`) en `_compact_messages()` para evitar `context_length_exceeded` en lecturas recientes grandes.
   - `[x]` Contabilizar `requests`, `retries` y `usage` (`prompt_tokens`, `completion_tokens`, `total_tokens`) en `AsyncLLMClient.usage_stats` y mostrar resumen en `ReActEngine.run()`.
4. **Verificación Ronda 2:**
   - 45 pruebas unitarias en verde (30 base + 15 en `tests/test_asym_agent/test_v3_hardening.py`) con *shim* offline de `httpx`/`pytest`, `ruff check --select E9,F63,F7,F82 .` limpio y `scripts/check_env_consistency.py` en OK.

---

## Portada y presentación de GitHub (24 dic 2026)

- `[x]` Añadido `LICENSE` (MIT) en la raíz para que GitHub detecte la licencia automáticamente (`licenseInfo`).
- `[x]` Reescrito `README.md` con badges (CI, Python 3.10+, MIT), propuesta asimétrica v0.3, diagrama Mermaid compatible con GitHub, tabla completa de variables `.env`, ejemplos con Ollama y `llama.cpp`, flags CLI (`--resume`, `--yes`, `--no-verify`, `--max-turns`) y enlace al índice de docs.
- `[x]` Añadidos `CONTRIBUTING.md`, `docs/README.md`, `.github/ISSUE_TEMPLATE/bug_report.yml`, `.github/ISSUE_TEMPLATE/feature_request.yml` y `.github/PULL_REQUEST_TEMPLATE.md`.
