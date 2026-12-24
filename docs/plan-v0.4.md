# Plan de trabajo v0.4 — Motor Concurrente, Resiliencia ante Interrupciones y Multi-Dominio

**Rama:** `v0.4-engine` (base: `v0.3-hardening`) · **Fecha:** 24 dic 2026  
**Propósito:** Documentar la evolución del motor ReAct v0.4 manteniendo trazabilidad completa de diseño, cambios y pruebas.

---

## Alcance v0.4

1. **Ejecución concurrente segura de herramientas solo-lectura (`asym_agent/core/engine.py`, `asym_agent/tools/filesystem.py`):**
   - `[x]` Cuando un turno emite múltiples llamadas a herramientas puramente de lectura (`read_file`, `grep_search`, `list_dir`, `read_skill`), se ejecutan en paralelo con `asyncio.gather` preservando el orden exacto de `tool_call_id`.
   - `[x]` `ReadFileTool`, `ListDirTool` y `GrepSearchTool` descargan su I/O síncrono en `asyncio.to_thread` para lograr concurrencia real sin bloquear el event loop.
   - `[x]` Se mantiene ejecución secuencial para herramientas con estado o efectos colaterales (`write_file`, `edit_file`, `run_command`, `delegate_task`, `manage_tasks`).

2. **Persistencia segura ante `Ctrl+C` / cancelación (`asym_agent/core/engine.py`):**
   - `[x]` Captura de `asyncio.CancelledError` / `KeyboardInterrupt` dentro de `ReActEngine.run()` para guardar el último estado consistente saneado (`SessionStore._sanitize_messages`, `turn=last_completed_turn`) antes de propagar la cancelación.

3. **JSON estructurado validado en Worker (`asym_agent/core/llm.py`, `asym_agent/tools/delegate.py`):**
   - `[x]` Soporte opcional de `response_format` en `AsyncLLMClient.generate_text()` con *fallback* automático si el servidor local rechaza el campo con HTTP 400/422.
   - `[x]` Validación y autorreparación de JSON en `DelegateTaskTool.execute()` tanto para `.json` en disco como cuando `output_path` se omite (`output_format="json"`).

4. **Skills multi-dominio (`asym_agent/skills/`):**
   - `[x]` `api-backend/SKILL.md` (APIs REST, contratos, verificación HTTP y pruebas).
   - `[x]` `debugging/SKILL.md` (reproducción mínima, causa raíz, `mode="patch"` / `edit_file`, no-regresión).
   - `[x]` `automation-ops/SKILL.md` (scripts CLI/datos/automatización, idempotencia y comprobación segura).

5. **Pruebas y verificación:**
   - `[x]` Nueva suite `tests/test_asym_agent/test_v4_engine.py` (5 pruebas nuevas) cubriendo concurrencia de lecturas, flush en cancelación, JSON estructurado sin `output_path`, *fallback* de `response_format` y carga de los 4 skills integrados.

---

## Verificación (24 dic 2026)

- **Suite total:** 50 pruebas unitarias en verde (30 base + 15 v0.3 + 5 v0.4) con runner offline (`httpx`/`pytest` shim).
- **Estáticos:** `ruff check --select E9,F63,F7,F82 .` → limpio; `python3 scripts/check_env_consistency.py` → `OK`; `compileall` → sin errores.
