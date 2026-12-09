# Plan de Implementación Pendiente — Asym Agent v0.2
# Fecha: 9 de diciembre de 2026
# Contexto: Rama `poly/v0.2`, validado bajo protocolo de mesa redonda

> **Procedencia:** plan redactado por **Qwen 4 Ultra** y entregado a la mesa
> por el moderador (Emmanuel) el 8 de diciembre de 2026. Poly lo integró en la
> rama `poly/v0.2` con correcciones menores (rutas relativas al workspace en
> vez del directorio actual, `datetime` con zona horaria en vez del deprecado
> `utcnow()`, y el "límite seguro" de la tarjeta calculado solo con
> delegaciones exitosas). El texto y el código originales se conservan abajo.

---

## 1. Verificación Automática Post-Escritura (Rescate del bucle de pruebas)
**Objetivo:** Tras una delegación de escritura, ejecutar la suite del proyecto delegado y devolver *solo* un resumen estructurado al orquestador, protegiendo su contexto.

**Artefacto:** `asym_agent/verification/post_write_check.py` — función `run_post_write_verification(workspace, max_output_lines=15)`: detecta pytest (pytest.ini o carpeta tests/) o npm (package.json), ejecuta con timeout estricto de 60 s y devuelve un dict con status success/failure/skipped, returncode y las últimas N líneas de stdout/stderr.

## 2. Tarjeta de Capacidades del Obrero (Worker Capability Card)
**Objetivo:** Perfil dinámico de tareas y tamaños fiables, alimentado por el registro real de delegaciones e inyectado en el prompt del orquestador.

**Artefacto:** `asym_agent/worker/capability_tracker.py` — `log_delegation(...)` escribe en un JSONL; `generate_capability_card()` resume las últimas 50 delegaciones por tipo de tarea (éxito %, tamaño, reintentos promedio) como texto para el prompt.

## 3. Corrida en Vivo y Medición (Qwen4-35B-A3B + llama.cpp)
**Objetivo:** Configuración y benchmark para RTX A2000 (12 GB VRAM) con descarga parcial de expertos a CPU.

**Artefacto A:** `scripts/start_worker.sh` — llama-server con `--n-gpu-layers 35`, `--n-cpu-moe`, `--ctx-size 4096`, puerto 8081, temperatura 0.0, alias `qwen-worker`.
**Artefacto B:** `scripts/bench_worker.py` — mide la tasa de autorreparación del obrero crudo (sin Asym): tarea → validación determinista (ast) → reintento con el error, reportando intentos, tokens y tokens/s.

## 4. Higiene del Repositorio
**Artefacto:** `.pre-commit-config.yaml` (hooks estándar + ruff + chequeo local de consistencia de `.env.example`) y `scripts/check_env_consistency.py` (variables usadas en el código vs. declaradas en `.env.example`).

---

## Instrucciones de Integración para el Moderador (Humano)
1. Copiar los archivos en sus rutas correspondientes dentro de la rama `poly/v0.2`.
2. Ejecutar `pre-commit install` para activar la higiene automática.
3. Ejecutar `pytest tests/ -v` para confirmar que la suite sigue en 24/24 (o 25/25 si se añaden las pruebas de los nuevos módulos).
4. Para la auditoría externa: Solicitar a Gemini/DeepSeek que revisen específicamente la lógica de `run_post_write_verification` y el manejo de `TimeoutExpired` en el script de benchmark.
