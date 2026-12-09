# Plan de trabajo v0.2 — Asym Agent

**Rama:** `poly/v0.2` · **Fecha:** 8 dic 2026 · **Responsable:** Poly (con aprobación de Emmanuel)

Este documento deja constancia auditable del estado real del proyecto y del trabajo
en curso. Nada de lo listado como "pendiente" debe leerse como hecho.

## Estado verificado (8 dic 2026)

- Auditoría de solo lectura del código completo (commit `1116e83`): ver
  `docs/lectura-asym-agent-2026-12-08.md`.
- Suite de pruebas ejecutada por Poly en su entorno Linux: línea base
  **17 de 18**; tras el punto 1 del plan, **19 de 20**. La única falla es
  ambiental, no de código: `test_terminal_tool_execution_and_timeout`
  invoca el binario `python`, inexistente en ese Linux (solo `python3`);
  en Windows el binario existe.
- README actualizado en `main` (commit `b9871286`): sección «Cómo se construyó»
  (la mesa redonda Qwen + DeepSeek + Gemini, con Emmanuel como moderador).
- Historia del proyecto archivada en `docs/historia/` (documentos originales
  aportados por Emmanuel): Project Agent (PowerShell) → V2.5 → V9 →
  Spec V10 → Asym Agent.

## Hardware objetivo (confirmado por Emmanuel)

- NVIDIA RTX A2000, **12 GB VRAM**; disco `D:\` de 390 GB; Windows.

## Orden de batalla (pendiente, en este orden)

1. **HECHO (8 dic) — Autorreparación en `delegate_task`:** si el chequeo de
   sintaxis falla, el error se devuelve al obrero y reintenta localmente
   (1 inicial + 2 reintentos, configurable con `max_syntax_retries`) antes
   de gastar un turno del orquestador. Dos pruebas nuevas lo cubren:
   recuperación tras un fallo y escalación de la advertencia al agotar
   los intentos.
   **Auditoría externa del commit (Gemini, desde la nube, vía Emmanuel):**
   3 hallazgos, todos corregidos el mismo día — (a) el archivo destino se
   escribía antes de validar y una excepción en un reintento dejaba un
   archivo roto sin avisar: ahora se valida sobre un temporal hermano y el
   destino solo se escribe al éxito o al agotamiento, y el error declara
   que el archivo NO fue modificado; (b) el extracto de reintento cortaba
   a ciegas en 4000 caracteres y podía dejar fuera la línea del error:
   ahora lleva el inicio + la ventana de líneas alrededor del error;
   (c) el prompt de reintento se reconstruía a mano (riesgo de deriva):
   ahora se construye añadiendo sobre el prompt original. Tres pruebas
   nuevas cubren esos casos (suite: 22 de 23 en el entorno de Poly, misma
   falla ambiental de siempre).
   **Verificación cerrada (8 dic):** el mismo auditor revisó el paquete de
   verificación (diff de la corrección + salida real de pytest + .env.example
   + .gitignore + índice de historia) y confirmó todo: las 3 correcciones en
   el código, las 3 pruebas nuevas sobre los casos señalados, la suite en
   22/23 con la falla ambiental consistente, y el escaneo de secretos limpio.
   Las afirmaciones de la sección 5 del caso de estudio quedan respaldadas
   por evidencia verificada externamente.
   **Pasada de cierre (DeepSeek):** confirmó el paquete y dejó dos salvedades
   de precisión — el 22/23 debía resolverse y no solo declararse ambiental,
   y faltaba afirmar que el extracto respeta su límite con el error al final
   del archivo. Ambas resueltas: la prueba de terminal ahora usa el
   intérprete actual (`sys.executable`) en vez del literal `python` (corre
   en todos los entornos, sin skip), y se añadió la prueba del borde de
   ventana. **Suite final: 24 de 24, en verde.**
2. **HECHO (8 dic) — Verificación automática post-escritura:** módulo
   `asym_agent/verification/post_write_check.py` (diseño de Qwen 4 Ultra,
   ver `docs/plan-implementacion-qwen4ultra.md`): detecta la suite del
   workspace (pytest/npm), la ejecuta con timeout de 60 s y devuelve solo
   un resumen. Integrado en `delegate_task` (flag `verify_after_write`,
   activado por el motor): el OK de una delegación ahora puede cerrar con
   "suite en VERDE/ROJO". Rescata el bucle de pruebas de la V2.5.
3. **HECHO (8 dic) — Tarjeta de capacidades del obrero:** módulo
   `asym_agent/worker/capability_tracker.py` (diseño de Qwen 4 Ultra):
   cada delegación con `output_path` se registra en
   `.asym_delegation_log.jsonl` del workspace y el motor inyecta la tarjeta
   (éxito % por tipo, mayor salida *exitosa*, reintentos promedio) en el
   prompt del orquestador cuando hay datos. Correcciones de integración
   de Poly sobre el diseño original: rutas en el workspace (no en el CWD),
   `datetime` con zona horaria, y el límite seguro calculado solo con
   éxitos. Suite total tras los puntos 2, 3 y 5: **30 de 30 en verde**.
4. **ARTEFACTOS ENTREGADOS (8 dic), corrida pendiente — Cambio de obrero a
   Qwen4-35B-A3B vía llama.cpp:** solo configuración (el cliente ya es
   compatible con OpenAI); perfil para 12 GB VRAM en
   `config/llama-server.example.sh` y `scripts/start_worker.sh` (Qwen 4
   Ultra), más `scripts/bench_worker.py` para medir la tasa de
   autorreparación del obrero crudo. Temperatura del obrero en 0.
   La corrida en vivo se hace en la PC de Emmanuel (su GPU, su clave).
5. **HECHO (8 dic) — Higiene del repo:** `.env.example` alineado con el
   código (`WORKER_MODEL=qwen2.5-coder:7b`), URL de clonación real en el
   README, `asym_agent/README.md` reducido a puntero, y automatización
   anti-regresión de Qwen 4 Ultra: `.pre-commit-config.yaml` +
   `scripts/check_env_consistency.py` (verificado contra el código real:
   las 6 variables de `cli.py` están declaradas; salida OK).

## Decisiones registradas

- El trabajo se hace en esta rama; `main` queda intacto hasta que Emmanuel
  revise y fusione.
- El obrero nuevo va por llama.cpp, no Ollama (offload de expertos MoE a RAM).
- La alianza de documentos históricos no altera el código: es contexto.

## Fuera de alcance por ahora

- Rescatar la capa Product Manager, el control por Telegram y el
  ResourceGovernor de las versiones anteriores: existen en `docs/historia/`
  como referencia; no forman parte de esta v0.2.
