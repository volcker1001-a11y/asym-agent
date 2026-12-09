# Especificación Arquitectónica: Meta-Orquestador Autónomo V10
### *Rediseño Estratégico Basado en la Arquitectura de Antigravity y Modelos Mixtos Asimétricos*

---

> **Estatus del Documento:** Propuesta de Diseño y Auditoría Técnica para Aprobación
> **Autores:** Antigravity (Google DeepMind) & Operador del Sistema
> **Modelos Base Objetivo:** DeepSeek-Pro / Qwen-Max (Estratega) + DeepSeek-Flash / Luna (Flota Táctica)
> **Hardware Objetivo:** NVIDIA RTX A2000 (12 GB VRAM) | Disco `D:\` (390 GB) | Entorno Windows

---

## 1. Diagnóstico y Autopsia del Sistema Actual (V9)

El sistema actual (`multi_agent/` V9) demostró ser determinista y seguro para tareas estrictas de compilación de código, pero colapsó conceptualmente al intentar abordar proyectos multimodales o de propósito general.

### Las 3 Grandes Fallas Estructurales de V9:

1. **La Falacia del DAG Estático:** Intenta adivinar 12 pasos en 1 solo JSON inicial. Cero adaptabilidad ante fallas intermedias.
2. **El Monopolio del Coder:** El único obrero real es un programador. Para hacer un video o audio, escribe código desechable.
3. **Ceguera de Recursos:** El Planner no sabe cuánta VRAM ni disco hay. Planifica en el vacío y colapsa con CUDA OOM.

1. **La Trampa del Compilador de DAGs:**
   V9 asume que un proyecto se puede resolver en una sola llamada inicial del planificador que genera un grafo acíclico dirigido (DAG) de pasos fijos. Si en el paso 2 la API de ComfyUI cambia de puerto o un archivo se genera con otro nombre, los pasos 3 al 10 quedan rotos o desincronizados.
2. **"Sufre de querer programar todo" (Inversión Abstraccional):**
   Al concebirse como un *SWE-Agent*, el único mecanismo de acción es el `Coder`. Para narrar una voz o mover una cámara, el agente no invoca una herramienta; se pone a **escribir 200 líneas de código Python**, peleando con imports, dependencias, rutas relativas y sintaxis.
3. **Desperdicio del Modelo Frontera:**
   El modelo más caro y capaz (DeepSeek-Pro / Qwen-Max) solo genera un archivo JSON al principio y se desconecta. Deja solo al modelo barato (Flash) intentando resolver problemas complejos mediante diffs de código.

---

## 2. Auditoría a la Arquitectura Viva de Antigravity

Al examinar cómo opera **Antigravity (mi propia arquitectura en esta sesión)**, observamos un patrón radicalmente distinto que resuelve estos problemas de forma nativa:

- **Loop ReAct Continuo:** Percepción ➔ Razonamiento ➔ Acción ➔ Observación
- **Primitivas Atómicas de SO:** run_command, view_file, write_file
- **Sistema de Skills bajo Demanda:** Carpetas modulares con SKILL.md
- **Subagentes Asimétricos:** invoke_subagent(model='flash')

### Los 5 Principios Clave de Antigravity:

| Principio | Cómo Funciona en Antigravity | Por qué Supera a V9 |
| :--- | :--- | :--- |
| **1. Loop ReAct Vivo** | Ejecuta una herramienta, ve el resultado real, y decide el siguiente paso. | No adivina el futuro. Si algo falla, se adapta en el acto sin abortar el proyecto. |
| **2. Primitivas Atómicas** | Interactúa con el sistema mediante shell y comandos directos (`run_command`). | No necesita programar un script para cada tarea: ejecuta binarios existentes (FFmpeg, git, etc.). |
| **3. Flota de Subagentes** | Spawnea subagentes efímeros asignando roles (`research`, `coder`) y modelos (`flash`). | El modelo Pro no hace trabajo sucio; delega a obreros baratos y solo evalúa informes. |
| **4. Skills Modulares** | El prompt base es ligero. Lee instrucciones de dominio (`skills/comfyui/SKILL.md`) solo si se necesitan. | No satura el contexto con manuales que no aplican a la tarea actual. |
| **5. Hardware Grounding** | El agente conoce el sistema operativo, rutas de disco y variables de entorno desde el turno 0. | Las decisiones respetan las particiones reales (`D:\` vs `C:\`) y los límites del entorno. |

---

## 3. Arquitectura del Meta-Orquestador V10

Traduciremos la arquitectura de Antigravity a un motor local que corre sobre tu propia infraestructura, aprovechando la asimetría económica entre **DeepSeek-Pro / Qwen-Max** y **DeepSeek-Flash / Luna**.

1. **Capa Estratégica — Cerebro (DeepSeek-Pro / Qwen-Max):** Orquestador principal: mantiene el Loop ReAct, evalúa viabilidad y costos, despacha herramientas o engendra subagentes, valida entregables contra el objetivo.
2. **Capa de Gobierno — Runtime Host (Python Determinista):** Resource Governor: VRAM libre en RTX A2000 (Torch/CUDA), espacio en disco (priorizar D: sobre C:), semáforos de exclusión mutua para la GPU.
3. **Biblioteca de Skills Modulares (d:/skills/):** comfyui (workflows API, endpoints, LoRAs), media_assembler (FFmpeg Ken Burns, edge-tts, SRT), software_dev (Python, Git, pytest, linters).
4. **Flota Táctica de Subagentes Efímeros (DeepSeek-Flash / Luna):** Redactor (textos, guiones, prompts), Multimedia (generación ComfyUI, lotes), Desarrollador (código, tests, solo si se pide software), Operador (ejecución y verificación de binarios).

---

## 4. Componentes Detallados de V10

### Componente A: El Loop ReAct del Orquestador (Cerebro Frontera)
1. **Percepción:** Recibe el estado actual del proyecto y la telemetría del sistema (`ResourceGovernor`).
2. **Razonamiento:** Piensa la mejor estrategia considerando tiempo, hardware y costo de tokens.
3. **Acción:** Emite una llamada a herramienta atómica: `execute_command(cmd)`, `read_file(path)` / `write_file(path, content)`, `read_skill(skill_name)`, `invoke_subagent(role, instructions, tools, model="flash")`, `ask_user(question)`.
4. **Observación:** El runtime ejecuta la herramienta y le devuelve el resultado exacto (stdout, stderr o reporte del subagente).

### Componente B: El `ResourceGovernor` (Control Físico en Python)
* **VRAM Shield:** Antes de invocar a ComfyUI o cargar tensores, consulta `torch.cuda.mem_get_info()`. Si hay menos de 4 GB libres, invoca recolección de basura o espera a que se descarguen modelos anteriores.
* **Storage Guard:** Fuerza que cualquier archivo generado se guarde en `D:\` (390 GB disponibles), protegiendo la partición `C:\`.
* **Process Watcher:** Verifica la salud de servicios locales (puerto 8188 de ComfyUI, existencia de `ffmpeg.exe`).

### Componente C: Flota Táctica de Subagentes (DeepSeek-Flash)
* **Invocación Bounded (Acotada):** Cada subagente se crea con un objetivo específico, una máscara estricta de herramientas y un límite de iteraciones.
* **Económicamente Invisible:** DeepSeek-Flash procesa miles de tokens de contexto por fracciones de centavo de dólar.
* **Muerte Efímera:** Cuando el subagente completa su tarea, devuelve un artefacto consolidado al Orquestador y se destruye, liberando memoria.

### Componente D: El Sistema de Skills (`d:/skills/`)
```
d:/skills/
  ├── comfyui_generation/
  │   ├── SKILL.md            <-- Instrucciones de API, nodos y modelos disponibles
  │   └── workflows/          <-- Plantillas JSON probadas (Flux, Qwen 2.1, Qwen Abliterado)
  ├── video_production/
  │   ├── SKILL.md            <-- Recetas de FFmpeg para Ken Burns vertical y horizontal
  │   └── scripts/            <-- assemble_story_video.py probado y listo
  ├── audio_tts/
  │   ├── SKILL.md            <-- Parámetros de edge-tts y voces neurales en español
  └── software_construction/
      ├── SKILL.md            <-- Estándares de testing, linting y modularidad en Python
```

---

## 5. Comparativa de Ejecución: Proyecto Cuento Sci-Fi

- **V9 (rigidez de código):** plan estático de 5 pasos; el Coder escribe generate_story.py, luego call_comfy.py (falla por import), reintentos de parcheo, build_video.py; entrega tras múltiples reintentos de compilación.
- **V10 (estilo Antigravity):** telemetría primero (VRAM OK, ComfyUI activo, D: libre); subagente Writer redacta cuento y 5 prompts; subagente Media los envía a ComfyUI (5 imágenes en D:/); execute_command corre el ensamblador; video TikTok 1080x1920 entregado.

---

## 6. Hoja de Ruta para la Implementación (Paso a Paso)

1. **Fase 1 — El Runtime y Gobernador de Recursos (`resource_governor.py`):** sonda de telemetría dura (VRAM libre con PyTorch, espacio en disco, estado del puerto 8188 y binarios en PATH).
2. **Fase 2 — El Loop ReAct del Orquestador (`master_orchestrator.py`):** bucle de turnos con DeepSeek-Pro / Qwen-Max consumiendo primitivas atómicas.
3. **Fase 3 — El Spawner de Subagentes Flash (`subagent_dispatcher.py`):** despacho asimétrico de instancias acotadas de DeepSeek-Flash / Luna con prompts de rol.
4. **Fase 4 — Migración de Capacidades a Skills (`d:/skills/`):** ComfyUI, ensamblador de video Ken Burns y generador de PDF a carpetas de skills con su SKILL.md.

### Decisión Requerida:
Si estás de acuerdo con la fundamentación conceptual y el desacoplamiento de capas, aprueba este diseño para iniciar con la **Fase 1 (El Gobernador de Recursos y las Primitivas Atómicas)**.

_(Documento pegado por Emmanuel el 2026-12-08; los diagramas Mermaid del original se resumen en texto.)_
