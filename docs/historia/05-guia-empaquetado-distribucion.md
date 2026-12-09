# Guía de Empaquetado y Distribución: Orquestador Local 📦

Esta documentación técnica detalla la estrategia y los pasos necesarios para convertir el **Multi-Agent Bot** en un producto comercial (Local-First) que los usuarios puedan instalar y usar sin conocimientos de programación.

---

## 1. Arquitectura del Producto Distribuible

El objetivo es abstraer toda la complejidad técnica. El usuario final solo deberá descargar un archivo `Setup.exe`.
El producto empaquetado tendrá este ciclo de vida:

1. **Instalación**: *Inno Setup* instala los archivos en `C:\Program Files\TuBot`.
2. **First-Boot (Setup Wizard)**: La primera vez que se abre el ejecutable, detecta que no hay configuración. Lanza una interfaz gráfica para solicitar los tokens (Telegram, APIs/Ollama) y crea el archivo `.env`.
3. **Ejecución Normal**: Al abrir la aplicación posteriormente, lee el `.env` oculto y arranca automáticamente el hilo del bot de Telegram en segundo plano (o con una pequeña ventana en la bandeja del sistema).

---

## 2. Herramientas Necesarias

* **CustomTkinter** (o `tkinter` nativo): Para programar la ventana del asistente de configuración.
* **PyInstaller**: Para convertir todo tu código Python (incluido el módulo `multi_agent.main`) en un solo binario (`.exe`) que ya incluya el intérprete de Python en sus entrañas.
* **Inno Setup**: Un compilador de Windows gratuito para crear el instalador tradicional (con botón de "Siguiente > Siguiente > Instalar", crear accesos directos, etc.).

---

## 3. Hoja de Ruta de Implementación (Paso a Paso)

### Fase 1: El Setup Wizard (Primer Arranque)
Modificar `multi_agent/main.py` para que, antes de iniciar el bot, valide la configuración.

```python
import os
from dotenv import load_dotenv

def run_setup_wizard():
    import customtkinter as ctk
    # Aquí levantas una ventana gráfica que pide los 3 tokens (Telegram, Worker, Director)
    # Al dar "Guardar", escribes un archivo ".env" en el directorio de datos del usuario
    pass

def main():
    if not os.path.exists(".env"):
        run_setup_wizard()

    load_dotenv()
    # Iniciar el bot de Telegram...
```

> [!TIP]
> En lugar de guardar el `.env` en la misma carpeta donde se instaló el programa (que requiere permisos de Administrador en Windows), utiliza la ruta local de usuario: `%APPDATA%\TuBotConfig\.env`.

### Fase 2: Congelado del Código (PyInstaller)
```bash
pip install pyinstaller
pyinstaller --name "MultiAgentBot" --windowed --icon=tu_logo.ico multi_agent/main.py
```
*El flag `--windowed` evita que aparezca la fea consola negra del sistema, haciendo que tu app se sienta profesional.*

PyInstaller creará una carpeta llamada `dist/MultiAgentBot/` que contendrá tu `.exe` y todas las DLLs de Python. Si lo copias a un pendrive y lo abres en otra PC sin Python, ¡funcionará!

### Fase 3: Creación del Instalador (Inno Setup)
Descargas **Inno Setup Compiler**. Creas un script `.iss` (o usas su asistente visual) donde le indicas:
1. Toma todo lo que hay dentro de la carpeta `dist/MultiAgentBot/`.
2. Comprímelo en un solo archivo `Setup_MultiAgent_v1.0.exe`.
3. Cuando el usuario lo corra, extrae todo en `C:\Program Files\MultiAgentBot`.
4. Crea un icono en el Escritorio llamado "Mi Agente Dev".

### Fase 4: Manejo de Dependencias Externas (Node.js)
Dado que tu agente a menudo necesita crear proyectos web y usar herramientas como `npm`, el usuario final *debe* tener instaladas ciertas cosas en su PC para que el Worker no falle al ejecutar `subprocess`.

> [!IMPORTANT]
> **Gestión de Requisitos**: En tu asistente de instalación (Inno Setup), puedes agregar un script que verifique si `node` y `npm` están en el PATH del sistema del usuario. Si no lo están, el instalador puede pausarse y recomendarle al usuario que los instale primero, o abrir la página oficial.

---

## 4. Monetización y Licenciamiento

Dado que el servidor corre del lado del usuario y ellos pagan las APIs:
- **Validación de Licencias**: Puedes vender el software usando plataformas como **Gumroad** o **Lemon Squeezy**, las cuales te generan una *License Key*.
- En el Setup Wizard inicial, además del token de Telegram, le pides al usuario su *License Key*. Haces un `fetch` rápido a la API de Lemon Squeezy para verificar que sea válida, y si es así, lo dejas usar el programa para siempre.

---

## Próximos Pasos (Cuando decidas abordarlo)
1. Crear un script básico de *Setup Wizard* con Tkinter y probar que guarde el `.env`.
2. Hacer una compilación de prueba con PyInstaller y correrla en una máquina virtual o en otra PC.
3. Crear el empaquetado final con Inno Setup.

_(Documento pegado por Emmanuel el 2026-12-08.)_
