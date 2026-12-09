---
name: web-dev
description: Mejores prácticas, arquitectura modular, delegación asimétrica y verificación E2E obligatoria para crear páginas y aplicaciones web.
---

# Skill: Desarrollo Web Verificado (Frontend / Fullstack)

Cuando el usuario solicite crear una página o aplicación web, sigue este protocolo operativo:

## 1. Planeación con `manage_tasks`
Antes de escribir archivos, registra tus subtareas con `manage_tasks(action="set", ...)`:
- Estructura base (`index.html`, estilos, scripts).
- Integración de enlaces (`<link>`, `<script>`).
- Verificación de sintaxis y carga HTTP/DOM en servidor local.

## 2. Delegación Asimétrica (Ahorro de Tokens)
- Usa `delegate_task` pasando `output_path` para que el modelo local/económico genere archivos extensos (`styles.css`, `app.js`, componentes HTML) directamente en disco.
- En el prompt al obrero, especifica explícitamente los IDs del DOM (`#app`, `#btn-submit`), rutas relativas y contratos de funciones para que los módulos encajen entre sí.

## 3. Regla Anti-Amnesia de Integración
- **NUNCA** des por terminada una web sin verificar con `read_file` o `grep_search` que `index.html` enlaza **todos** los archivos CSS y JS creados (con rutas relativas correctas, sin `/` inicial si se servirá desde subcarpeta).
- Si usas `fetch()` a archivos JSON o APIs locales, asegúrate de probarlo vía servidor HTTP (`http://127.0.0.1`), no `file://`.

## 4. Verificación Empírica Obligatoria (Prohibido validar solo por "archivo existente")
Antes de entregar al usuario, ejecuta una comprobación real con `run_command`:
1. **Sintaxis JS:** Ejecuta `node --check <archivo.js>` sobre cada script JS creado.
2. **Prueba de Servidor Local + Enlaces (en un solo comando que arranca, prueba y cierra):**
   Usa un script corto en Python (`http.server` en puerto efímero `0` o `8765` en thread daemon) para comprobar:
   - Que `GET /` devuelve HTTP 200.
   - Que todas las rutas en `src="..."` y `href="..."` del HTML devuelven HTTP 200 (cero 404).
   - Si Playwright está instalado en el entorno, corre un test headless rápido verificando cero `console.error`, cero `pageerror` y que el contenido esperado se renderizó en el DOM (que no se quedó en "Loading...").
