# Documentación — Asym-Agent

Índice de documentos técnicos e históricos del repositorio:

## Arquitectura y planes vigentes
- [`arquitectura.md`](arquitectura.md) — Arquitectura vigente (v0.3–v0.5): bucle ReAct vivo, sonda de entorno, delegación `write`/`patch` y sandbox.
- [`plan-v0.5.md`](plan-v0.5.md) — Caché de prefijo estable, poda inmediata de delegaciones y compactación por tipo.
- [`plan-v0.4.md`](plan-v0.4.md) — Motor v0.4: lecturas paralelas, persistencia ante interrupciones, JSON estructurado y skills multi-dominio.
- [`plan-v0.3.md`](plan-v0.3.md) — Auditoría Red Team, endurecimiento de producción y trazabilidad de cambios v0.3.
- [`plan-v0.2.md`](plan-v0.2.md) — Plan y verificación de la iteración v0.2 (autorreparación, verificación post-escritura y tarjeta de capacidades).

## Crónica e investigación
- [`caso-de-estudio.md`](caso-de-estudio.md) — Caso de estudio de la mesa redonda de modelos.
- [`plan-implementacion-qwen4ultra.md`](plan-implementacion-qwen4ultra.md) — Notas de diseño para el perfil `Qwen4-35B-A3B` vía `llama.cpp`.
- [`lectura-asym-agent-2026-12-08.md`](lectura-asym-agent-2026-12-08.md) — Auditoría inicial de solo lectura sobre el commit `1116e83`.
- [`historia/`](historia/) — Documentos históricos de las versiones previas del proyecto.
