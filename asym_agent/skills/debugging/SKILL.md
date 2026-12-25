---
name: debugging
description: Diagnóstico estructurado de fallos, reproducción mínima, corrección quirúrgica sin regresiones y verificación de causa raíz.
---

# Skill: Depuración por Causa Raíz

Cuando el objetivo sea diagnosticar un error, corregir un bug o resolver pruebas rotas:

## 1. Reproducir antes de editar
- Ejecuta primero el comando o prueba que falla (`run_command`) para observar el *traceback*, código de salida o síntoma exacto.
- Lee en paralelo únicamente los fragmentos relevantes alrededor de las líneas reportadas (`read_file` con `start_line` y `max_lines` acotados) y busca referencias con `grep_search`.

## 2. Aislar la causa raíz
- No apliques parches cosméticos que oculten excepciones ni deshabilites tests para que pasen.
- Verifica hipótesis de entorno (rutas, variables de entorno, dependencias de `.venv`, versiones) antes de modificar lógica de negocio.

## 3. Corrección quirúrgica y no-regresión
- Para cambios pequeños, usa `edit_file`. Para reemplazar una función o bloque mediano en un archivo grande, usa `delegate_task(mode="patch", target_block=...)`.
- Añade o actualiza una prueba unitaria que reprodujera el bug original y vuelve a correr la suite completa para confirmar cero regresiones.
