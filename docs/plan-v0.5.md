# Plan de trabajo v0.5 — Prefijo Estable para Caché, Poda Inmediata y Compactación por Tipo

**Rama:** `v0.5-cache-pruning` (base: `v0.4-engine`) · **Fecha:** 24 dic 2026  
**Evidencia base:** Medición real sobre `corrida-1-conversor` y `corrida-2-biblioteca` (PR #2).

---

## Criterios numéricos de aceptación (antes de código)

1. **`corrida-2-biblioteca` (wire payload final):** bajar de **35,971 caracteres** (`arg:delegate_task` = 55.9%) a **`< 20,000` caracteres**.
2. **Estabilidad de caché de prefijo:** `messages[0]` (`Role.SYSTEM`) **100% idéntico byte a byte** en todos los turnos de una sesión (ni `manage_tasks` ni `capability_card` mutan `messages[0]`).
3. **Compactación por tipo con *tail*:** salidas compactadas de `run_command` conservan `EXIT_CODE` + los últimos ~240 caracteres (veredicto final / conteo de tests) en lugar de solo los primeros 150.
4. **Resiliencia `NO_PROXY` IPv6:** `AsyncLLMClient` maneja `ValueError` por entradas IPv6 malformadas en `NO_PROXY` haciendo *fallback* a `trust_env=False`.

---

## Tareas

- `[x]` **Prefijo `SYSTEM` inmutable (`asym_agent/core/engine.py`):** tarjeta inicial fija en `_build_system_prompt()` y recordatorio de `manage_tasks` inyectado al final solo cuando es necesario; `messages[0]` queda 100% idéntico byte a byte entre turnos.
- `[x]` **Poda inmediata e inmutable al cierre de turno (`asym_agent/core/engine.py`):** `_prune_completed_turn()` poda argumentos pesados de `delegate_task(..., output_path=...)` con `OK:` y de `write_file` rechazados al cerrar el mismo turno, evitando mutaciones posteriores que invaliden el caché.
- `[x]` **Compactación por tipo (`asym_agent/core/engine.py`):** `task_description` añadido a argumentos compactables (`max_old_arg_chars=600`), `_compact_tool_text()` conserva `EXIT_CODE` + últimos 240 chars en `run_command`, y prioridad de compactación sobre cargas de herramientas bajo `max_context_chars`.
- `[x]` **Directivas 4 y 5 endurecidas (`asym_agent/core/engine.py`):** evitar `write_file` especulativo >40 líneas y prohibir `read_file` de relectura completa tras `sintaxis OK` + suite en verde.
- `[x]` **`NO_PROXY` IPv6 *fallback* (`asym_agent/core/llm.py`):** `_create_async_client()` con fallback automático a `trust_env=False` ante `ValueError`.
- `[x]` **Pruebas v0.5 (`tests/test_asym_agent/test_v5_cache_pruning.py`):** 5 pruebas nuevas verificando prefijo estable, poda inmediata, *tail* en `run_command`, presupuesto `< 20,000` chars y fallback de `NO_PROXY`.

---

## Medición contra trazas reales del 24 dic 2026

- **`corrida-2-biblioteca` (wire payload final):** bajó de **35,971 chars** (v0.4) a **18,461 chars** (v0.5), cumpliendo `< 20,000` chars (**-48.7%**).
- **`run_command` compactado:** conserva `EXIT_CODE: 0` y el resumen final de `pytest` (`FAILED ... | 1 failed, 7 passed in 0.09s`).
- **`messages[0]`:** invariante byte a byte en todos los turnos de la sesión.

---

## Parche v0.5.1 (hallazgos de corrida real en vivo, PR #3)

Tras la corrida real con Muse sobre `cfb658f` (donde la poda redujo `delegate_task` de **21,128 → 1,908 chars** y el historial de **41,079 → 30,475 chars**, logrando **9/9** tests), se corrigieron cuatro puntos reales:

- `[x]` **`httpx.InvalidURL` en `_create_async_client()` (`asym_agent/core/llm.py`):** en `httpx`, `InvalidURL` hereda directo de `Exception` y no de `ValueError`; ahora se capturan ambos para activar `trust_env=False` ante `NO_PROXY` IPv6 inválido.
- `[x]` **Trazabilidad completa en `.asym_delegation_log.jsonl` (`asym_agent/worker/capability_tracker.py`, `asym_agent/tools/delegate.py`):** guarda `task_description`, `output_path`, `mode` y `error`, e incluye delegaciones fallidas, truncadas o inline.
- `[x]` **Continuación automática ante truncamiento + Directiva 4 anti-heredoc (`asym_agent/core/llm.py`, `asym_agent/tools/delegate.py`, `asym_agent/core/engine.py`):** `LLMTruncationError` conserva `.partial_text`, `DelegateTaskTool` reanuda hasta 2 tramos desde el ancla con deduplicación de líneas solapadas antes de validar sintaxis atómicamente, y la Directiva 4 prohíbe usar `run_command` heredocs para evadir `write_file`.
- `[x]` **Telemetría persistente + `cached_tokens` (`asym_agent/core/llm.py`, `asym_agent/core/session.py`, `asym_agent/core/engine.py`):** captura hits de caché KV y guarda `telemetry` dentro de `.asym_session.json`.
