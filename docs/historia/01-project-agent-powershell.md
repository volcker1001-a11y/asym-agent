# 🚀 Project Agent - Gestor de Proyectos para D:/

Agente integral para crear, analizar, debuggear y desplegar proyectos en la unidad `D:/`. Incluye **IA (Qwen 3.8)** para asistencia inteligente y **Telegram Bot** para control remoto desde el móvil.

## 📁 Estructura

```
project-agent/
├── agent.ps1                # Script principal con menú interactivo
├── config.json              # Configuración (APIs, settings)
├── agent.log                # Log de operaciones
├── modules/
│   ├── creator.ps1          # 🆕 Creación de proyectos (scaffolding)
│   ├── analyzer.ps1         # 🔍 Análisis de código y estructura
│   ├── debugger.ps1         # 🐛 Debugging y diagnóstico
│   ├── deployer.ps1         # 🚀 Build, test y despliegue
│   ├── ai.ps1               # 🤖 IA - Qwen 3.8 (chat, review, generate)
│   └── telegram-bot.ps1     # 📱 Control remoto vía Telegram
├── templates/               # Plantillas de proyectos
│   ├── node-basic/
│   ├── python-basic/
│   └── react-basic/
└── README.md
```

## ⚡ Uso rápido

### Modo interactivo (menú completo)
```powershell
cd d:/project-agent
./agent.ps1
```

### Modo CLI (comandos directos)
```powershell
# ──── Proyectos ────
./agent.ps1 -Command create -ProjectName mi-app -Type node
./agent.ps1 -Command analyze -ProjectPath "d:/mi-app"
./agent.ps1 -Command deploy -ProjectPath "d:/mi-app"
./agent.ps1 -Command list

# ──── Debug ────
./agent.ps1 -Command debug -ProjectPath "d:/mi-app" -Action logs
./agent.ps1 -Command debug -ProjectPath "d:/mi-app" -Action errors
./agent.ps1 -Command debug -Action ports

# ──── IA (Qwen 3.8) ────
./agent.ps1 -Command ai -Action chat -Prompt "¿cómo optimizar Express?"
./agent.ps1 -Command ai -Action review -FilePath "d:/mi-app/src/index.js"
./agent.ps1 -Command ai -Action explain -Prompt "TypeError: undefined is not..."
./agent.ps1 -Command ai -Action generate -Prompt "API REST con JWT y PostgreSQL"

# ──── Telegram ────
./agent.ps1 -Command telegram -Action start     # Iniciar bot
./agent.ps1 -Command telegram -Action test      # Probar conexión
```

## 🤖 IA - Qwen 3.8

Asistente de IA integrado que proporciona:

| Funcionalidad | Descripción | CLI |
|---------------|-------------|-----|
| 💬 **Chat** | Conversación interactiva sobre código | `-Command ai -Action chat` |
| 📊 **Code Review** | Análisis de calidad, bugs, seguridad | `-Command ai -Action review -FilePath ...` |
| 🐛 **Explain Error** | Explica stack traces y errores | `-Command ai -Action explain` |
| 💻 **Generate Code** | Genera código desde descripción | `-Command ai -Action generate` |
| 🏗️ **Project Advisor** | Recomendaciones de arquitectura | `-Command ai -Action advise` |

## 📱 Telegram Bot

Controla el agente desde Telegram con estos comandos:

```
/start          - Iniciar bot, ver menú
/help           - Ayuda detallada
/create [n] [t] - Crear proyecto
/analyze [ruta] - Analizar proyecto
/debug ports    - Ver puertos en uso
/debug monitor  - Estado del sistema
/deploy [ruta]  - Desplegar proyecto
/ai [pregunta]  - Chat con IA
/review [arch]  - Code review
/explain [err]  - Explicar error
/generate [des] - Generar código
/status         - Estado del agente
/list           - Listar proyectos
```

**Seguridad:** Solo el usuario `TU_ID_DE_TELEGRAM` tiene acceso al bot.

## 🆕 Creator - Creación de Proyectos

| Tipo | Descripción | Tecnologías |
|------|-------------|-------------|
| `node` | API REST Node.js | Express, Jest, ESLint |
| `python` | API Python | FastAPI, pytest, black, mypy |
| `react` | SPA React | Vite, Vitest, ESLint |

### Lo que incluye cada template:
- ✅ `package.json` / `pyproject.toml` configurado
- ✅ Estructura de carpetas (`src/`, `tests/`, `config/`)
- ✅ Archivos base (entry point funcional)
- ✅ `.gitignore` optimizado, `.env` de ejemplo
- ✅ `README.md` con instrucciones

## 🔍 Analyzer

- **Detección automática** del tipo de proyecto
- **Dependencias**: package.json, requirements.txt
- **Estructura**: carpetas, archivos, tamaño
- **Calidad**: ESLint, tests, type hints
- **Git**: branch, commits

## 🐛 Debugger

| Función | Descripción |
|---------|-------------|
| Logs | Busca y analiza `.log`, `.err` |
| Errores | Detecta bugs comunes, console.log, TODO |
| Puertos | Verifica puertos en uso y por quién |
| Stack Traces | Análisis interactivo de stack traces |
| Recursos | CPU, RAM, disco, procesos |
| Red | Conectividad a GitHub, npm, PyPI |

## 🚀 Deployer

Pipeline completo: checks → build → lint → test → deploy:

```
✅ Pre-deploy checklist
🔨 Build (npm install / build)
🔍 Lint (ESLint / Flake8)
🧪 Test (Jest / pytest)
🚀 Deploy strategies (PM2, Docker, Vercel, Nginx...)
```

## ⚙️ Configuración

Edita `config.json`:

```json
{
  "workspace": "d:/",
  "ai": {
    "enabled": true,
    "qwen": {
      "model": "qwen-3.8",
      "max_tokens": 4096
    }
  },
  "telegram": {
    "enabled": true,
    "allowed_user_id": "TU_ID_DE_TELEGRAM"
  }
}
```

## 📋 Requisitos

- Windows 10/11 con PowerShell 5.1+
- Node.js (para proyectos Node/React)
- Python 3.10+ (para proyectos Python)
- Git (opcional)
- Conexión a internet para IA y Telegram

## 🎯 Ejemplos de flujo

### Flujo completo con IA:
```powershell
# 1. Crear con asesoría de IA
./agent.ps1 -Command ai -Action advise -Prompt "API de e-commerce"

# 2. Crear proyecto
./agent.ps1 -Command create -ProjectName ecommerce-api -Type node

# 3. Code review del entry point
./agent.ps1 -Command ai -Action review -FilePath "d:/ecommerce-api/src/index.js"

# 4. Si hay errores, explicarlos
./agent.ps1 -Command ai -Action explain -Prompt "el error que aparece"

# 5. Desplegar
./agent.ps1 -Command deploy -ProjectPath "d:/ecommerce-api"
```

### Control remoto con Telegram:
```
Tú (desde el móvil):  /status
Bot:  🟢 Online | RAM: 8GB libre | Proyectos: 3

Tú:  /debug monitor
Bot:  RAM: 12.5GB/16GB | Disco D: 200GB libre

Tú:  /ai ¿cómo optimizar consultas SQL en Express?
Bot:  [Respuesta deta...]
```

_(Documento pegado por Emmanuel el 2026-12-08; el ejemplo de Telegram venía truncado en el original.)_
