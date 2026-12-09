# Arquitectura

## Flujo de una tarea

1. El usuario pide una tarea sobre un repo.
2. El **orquestador** (API de pago) lee el contexto mínimo, produce un plan en pasos
   y criterios de aceptación. Es su única llamada grande.
3. El **ejecutor local** (Qwen4-35B-A3B, temp 0) ejecuta paso a paso: lee archivos,
   edita, corre pruebas, con llamadas a herramientas locales.
4. Al cerrar cada paso, el ejecutor resume; el orquestador revisa el diff/resumen
   (llamadas chicas) y aprueba, corrige o replanifica.
5. La tarea termina en commits de git revisables por el usuario.

## Piezas open source

- **llama.cpp** — inferencia local del Qwen4 (GGUF), con offload de expertos MoE a RAM
  (`--n-cpu-moe`) y modo lazy para la tabla n-gram.
- **Qwen4-35B-A3B (Unsloth GGUF)** — el ejecutor. MoE 35B, ~3B activos.
- **Loop de agente** — por decidir: adoptar uno abierto con ruteo de dos modelos
  o construir uno mínimo propio sobre la API compatible con OpenAI de llama-server.
- **Orquestador** — cualquier API frontera; se abstrae detrás de una interfaz
  para no casarse con un proveedor (la lección de los jardines cerrados).

## Riesgos conocidos

- Fiabilidad de cadenas largas del ejecutor (mitigado por el orquestador y temp 0).
- Nombres de función ocasionalmente inventados por el ejecutor (el orquestador valida
  contra el repo antes de ejecutar).
- La PC debe estar encendida; trabajo pesado = luz. Evaluar después si algo migra al VPS.
