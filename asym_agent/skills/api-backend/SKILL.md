---
name: api-backend
description: Diseño, implementación y verificación HTTP/de integración de APIs REST, microservicios y lógica de servidor (Python/FastAPI/Flask, Node/Express, PHP, Go).
---

# Skill: Backend y APIs Verificadas

Cuando el objetivo involucre crear o extender una API, microservicio o backend:

## 1. Inspección previa del entorno
- Aprovecha los runtimes, entornos virtuales (`.venv`, `node_modules`) y servicios activos (PostgreSQL, Redis, etc.) reportados en el entorno del sistema antes de instalar paquetes.
- Explora en paralelo la estructura existente (`list_dir`, `grep_search`) y fija tu checklist con `manage_tasks`.

## 2. Contratos y Delegación Incremental
- Define primero esquemas/modelos y contratos de entrada/salida (status codes, payloads JSON, validación).
- Usa `delegate_task` con `output_path` para crear módulos nuevos; pasa `skip_verify=True` en archivos intermedios y reserva la corrida completa de tests para el último archivo del bloque.
- En archivos grandes ya existentes, usa `delegate_task(mode="patch", target_block=...)` o `edit_file` en lugar de reescribir el archivo entero.

## 3. Verificación Empírica Obligatoria
- Ejecuta pruebas de integración reales (`pytest` con `TestClient`/cliente HTTP, o un script efímero que arranque la app en un puerto local, consulte endpoints clave con `curl`/`urllib` verificando códigos HTTP y JSON de respuesta, y cierre el servidor limpiamente).
- Para servidores en segundo plano en shell, redirige siempre `>/dev/null 2>&1 &` y detén el PID al terminar la comprobación.
