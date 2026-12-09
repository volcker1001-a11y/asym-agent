# Asym-Agent: Asymmetric Autonomous ReAct Agent

> **"Un modelo potente y estratégico orquesta; un modelo económico o local ejecuta."**

`asym-agent` es un motor de desarrollo y ejecución de software autónomo inspirado en la arquitectura ReAct viva de Antigravity. Resuelve la lentitud y fragilidad de los agentes tradicionales eliminando los planes rígidos (DAGs estáticos) y desacoplando el razonamiento de la ejecución rutinaria.

---

## ⚡ ¿Por qué Asym-Agent?

La mayoría de los frameworks multi-agente sufren de dos grandes defectos:
1. **La trampa del planificador estático:** Intentan adivinar 10 pasos en frío al principio. Si el paso 2 falla o cambia un nombre de archivo, el proyecto colapsa.
2. **Sobre-exigencia al modelo local:** Forzar a un modelo pequeño (7B / 14B) a ejecutar bucles de Function Calling anidados durante 8 turnos provoca bucles infinitos, fallos de sintaxis JSON y alucinaciones.

### La Solución Asimétrica:
* **Orquestador (Frontera / Nube):** Un modelo de razonamiento superior (DeepSeek-Chat, Qwen-Max, Claude) mantiene el bucle interactivo ReAct. Observa el estado del sistema, toma decisiones paso a paso y ejecuta herramientas del sistema operativo.
* **Obrero Táctico (Económico / Local en Ollama/vLLM):** Solo recibe tareas atómicas con contrato directo de entrada/salida (`delegate_task`). Genera código, tests o redacta sin bucles de herramientas anidados.
* **Primitivas Atómicas de Sistema:** `run_command` (con control de procesos zombie), `read_file`, `write_file`, y `edit_file` (reemplazo exacto de fragmentos, sin reescribir archivos enteros).

---

## 🏗️ Arquitectura

```mermaid
flowchart TD
    subgraph Orquestador["Orquestador Central (Modelo Potente)"]
        REACT["Bucle ReAct Vivo\n(Percepción ➔ Razonamiento ➔ Acción ➔ Observación)"]
    end

    subgraph Primitivas["Primitivas del SO"]
        CMD["run_command (Terminal asíncrona con timeout)"]
        FS["read_file / write_file / edit_file (Quirúrgico)"]
    end

    subgraph Táctico["Worker Táctico (Local / Ollama)"]
        WORKER["delegate_task\n(Entrada Limpia ➔ Salida Directa)"]
    end

    REACT --> CMD
    REACT --> FS
    REACT --> WORKER
    WORKER -.->|Devuelve artefacto| REACT
```


---

## 🛠️ Cómo se construyó

Asym-Agent no lo escribió un solo modelo, ni una sola persona frente al teclado. Se construyó en **mesa redonda**: durante un año, Qwen, DeepSeek y Gemini debatieron las decisiones de diseño — por qué nada de planes rígidos, por qué el obrero nunca toca herramientas, por qué validar a costo cero — y Emmanuel moderó, confrontó y decidió qué se quedaba.

El resultado es una arquitectura que primero se ejecutó a mano: modelos proponiendo como obreros y un humano orquestando con criterio. Asym-Agent es esa mesa redonda convertida en programa.

---

## 🚀 Instalación Rápida

```bash
git clone https://github.com/volcker1001-a11y/asym-agent.git
cd asym-agent
pip install -e .
```

Requisitos mínimos:
* Python 3.10+
* `httpx`
* `pydantic`

---

## 💻 Uso desde Terminal

### 1. Con Ollama (Local) + DeepSeek (Orquestador):

```bash
# Variables de entorno para tus modelos
export DEEPSEEK_API_KEY="sk-..."
export ORCH_MODEL="deepseek-chat"
export WORKER_MODEL="qwen2.5-coder:7b"
export WORKER_BASE_URL="http://localhost:11434/v1"

asym-agent run "Crea una función para calcular fibonacci con caché y escribe sus pruebas con pytest" --workspace ./mi-proyecto
```

En Windows (PowerShell):
```powershell
$env:DEEPSEEK_API_KEY="sk-..."
python -m asym_agent.cli run "Crea una función para calcular fibonacci con caché y escribe sus pruebas con pytest" --workspace ./mi-proyecto
```

---

## 🛡️ Verificación y Pruebas (Test Suite)

Para correr la suite de pruebas bajo fuego:

```bash
pytest tests/test_asym_agent/ -v
```

---

## 📄 Licencia

MIT License. Creado para la comunidad de código abierto.
