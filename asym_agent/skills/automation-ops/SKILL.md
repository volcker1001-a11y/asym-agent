---
name: automation-ops
description: Automatización de tareas operativas, scripts CLI, procesamiento de datos (CSV/JSON/SQL), pipelines y orquestación de herramientas locales ya instaladas.
---

# Skill: Automatización, Datos y Operaciones

Cuando el objetivo sea automatizar flujos, procesar archivos/datos o integrar herramientas/servicios existentes en la máquina:

## 1. Reutilizar antes de programar
- Revisa los runtimes, binarios y servicios locales ya detectados en el entorno (ej. `sqlite3`, `ffmpeg`, `docker`, `Ollama`, `ComfyUI`, `curl`, `.venv`). No reimplementes utilidades que ya existen en el sistema.
- Si necesitas extraer datos estructurados con el Worker sin escribir archivo, usa `delegate_task(output_format="json")` para obtener JSON validado automáticamente.

## 2. Diseño seguro e idempotente
- Prefiere scripts parametrizables, con manejo explícito de errores, códigos de salida claros y modo *dry-run* o respaldo cuando modifiquen datos existentes.
- Nunca incrustes secretos ni tokens literales en scripts; léelos desde variables de entorno.

## 3. Comprobación real controlada
- Ejecuta el script o pipeline sobre un subconjunto o directorio temporal de prueba primero (`run_command`), verifica el artefacto resultante (esquema, filas, logs) y reporta métricas concretas al usuario.
