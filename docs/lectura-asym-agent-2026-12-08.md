# Lectura de Asym Agent (repo volcker1001-a11y/asym-agent, commit 1116e83) — 8 dic 2026

Lectura completa del código por Poly (solo lectura, sin ejecutar la suite).

## Qué es
Paquete Python ≥3.10 (MIT, v0.1.0, deps: httpx + pydantic). CLI `asym-agent run "objetivo" --workspace <dir>` con flags de modelo/URL/clave para orquestador y obrero, `--max-turns`, `--yes`, `--resume`. Config por `.env`.

## Arquitectura (la asimetría ya implementada)
- **Orquestador**: cualquier endpoint compatible con OpenAI (default DeepSeek-Chat; README cita Claude y Qwen-Max). Bucle ReAct vivo asíncrono con streaming SSE, 15 turnos máx.
- **Obrero**: local en Ollama por defecto (qwen2.5-coder:7b). SOLO recibe tareas atómicas vía `delegate_task` (contrato entrada/salida); nunca hace bucles de herramientas.
- **Herramientas**: read_file (por rangos), write_file, edit_file (reemplazo exacto), list_dir, grep_search, run_command, delegate_task, manage_tasks, read_skill.
- **delegate_task**: escribe directo a disco (el orquestador no paga tokens por el artefacto), limpia fences de markdown y valida con chequeo determinista $0 (ast.parse, json.loads, node --check); reporta solo OK + líneas o el error de sintaxis.
- **Modo estricto**: write_file del orquestador limitado a 40 líneas — la generación grande se fuerza por delegación.
- **Economía de contexto**: compactación de salidas viejas de herramientas (respetando pares tool_call/tool_call_id), checklist de tareas reinyectado al system prompt cada turno, sesión atómica en `.asym_session.json` (tmp + rename) con reanudación.
- **Seguridad**: `_resolve_safe` confina archivos al workspace; terminal con lista de comandos destructivos bloqueados, confirmación humana opcional por comando, grupos de proceso y liquidación del árbol al timeout (sin zombis); salidas truncadas.
- **Skills**: carpetas con SKILL.md cargadas bajo demanda; incluye una (web-dev).
- **Pruebas**: 4 archivos (~20 KB) y CI en GitHub Actions (Ubuntu + Windows, Python 3.10–3.12). Poly no ejecutó la suite; solo leyó el código.

## Inconsistencias menores (típicas de código de desvelo)
- `.env.example` trae WORKER_MODEL=deepseek-v2:16b; el código y el README usan qwen2.5-coder:7b.
- README: URL de clonación con placeholder «tu-usuario».
- `asym_agent/README.md` duplica el README raíz.

## Siguiente paso natural
El cliente LLM ya es compatible con OpenAI: apuntar el obrero a llama.cpp con Qwen4-35B-A3B es cambio de configuración (WORKER_BASE_URL=http://localhost:8080/v1, WORKER_MODEL=el GGUF), sin tocar código. La config de llama-server por VRAM quedó en `config/llama-server.example.sh` de esta semilla.
