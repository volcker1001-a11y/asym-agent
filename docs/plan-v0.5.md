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
