# Caso de estudio: la mesa redonda de modelos

### Cómo un operador independiente construyó su propio agente de software debatiendo con tres modelos de IA durante un año — y cómo el método se auditó a sí mismo

**Autor del caso:** Emmanuel Mendez Quero (Estudio Nahual, Oaxaca, México)
**Sistema resultante:** Asym Agent — https://github.com/volcker1001-a11y/asym-agent
**Periodo cubierto:** 2025–2026, con una sesión de verificación el 8 de diciembre de 2026

---

## Resumen

Un desarrollador independiente, sin equipo y sin presupuesto de nube, construyó durante un año un agente de software funcional (Asym Agent) usando un método inusual: en lugar de programar solo o de delegar todo a un único modelo de IA, convocó una **mesa redonda** — Qwen, DeepSeek y Gemini debatiendo las decisiones de diseño, con él como moderador que confronta y decide.

El caso es relevante por tres razones:

1. El método produjo, por convergencia y no por plan maestro, la arquitectura que la industria está adoptando: un **orquestador** caro que piensa y un **obrero** barato o local que ejecuta (asimetría de modelos).
2. El proceso quedó documentado con sus fracasos: las autopsias de las versiones muertas están archivadas en `docs/historia/` de este repositorio.
3. El 8 de diciembre de 2026 el método se aplicó a sí mismo, en público y con el expediente abierto: cuatro modelos (Poly, Gemini, DeepSeek y Qwen 4 Ultra) ocuparon asientos de autor, auditor e integrador, y la versión 0.2 del sistema se construyó en una sola noche, con cada afirmación respaldada por un artefacto verificable.

Y una cuarta, que el propio moderador formuló al cerrar la sesión y que redefine el caso: **sin un humano en el bucle, nada de esto sería posible — aún.** Los ecosistemas de IA no se hablan entre sí; el moderador no es el cuello de botella del método, es su capa de interoperabilidad y su fuente de juicio. Esa es, al final, la tesis del caso.

---

## 1. El problema

Los agentes de programación de los grandes ecosistemas se rentan: cada tarea paga peaje en tokens al proveedor del modelo, y el costo crece con el uso. Para un estudio independiente, la pregunta no era "¿qué modelo es mejor?" sino **"¿cómo se organiza el trabajo para que el modelo caro solo haga lo que solo él puede hacer?"**

La observación empírica que sostiene todo el caso: en el trabajo de un agente, la mayoría de los tokens son de *ejecución* (generar código, redactar, transformar), no de *juicio*. Pagar precio de frontera por tokens de ejecución es un error de arquitectura, no de modelo.

## 2. El método: la mesa redonda

La mesa redonda es un protocolo, no una herramienta:

- **Roles separados.** Quien propone no es quien aprueba. En la fase de diseño, los modelos debatían entre sí; en la fase de código, uno escribe y otro audita.
- **Un moderador humano decide.** El recurso escaso del sistema nunca fueron los tokens: fue el juicio del moderador para quedarse con la propuesta correcta y matar las demás.
- **Todo se verifica con artefactos.** Ninguna afirmación se acepta por autoridad del modelo que la emite: se acepta si hay un diff, una prueba que pasa o un commit que lo respalda. Sin artefactos verificables, la mesa se degrada a conversación.
- **Las decisiones se escriben.** Cada versión dejó documentos: especificaciones, resúmenes de sesión y autopsias de lo que falló.

## 3. Cronología: cuatro encarnaciones de la misma idea

El archivo completo está en `docs/historia/`. En síntesis:

**Project Agent (PowerShell, Qwen 3.8).** Un gestor de proyectos para la unidad `D:\` con módulos de creación, análisis, depuración y despliegue, controlado remotamente por un bot de Telegram. Demostró que el operador podía dirigir agentes desde el móvil, pero el lenguaje y la estructura limitaban el crecimiento.

**Project Agent V2.5 (Python).** La primera asimetría formal: un *Supervisor* (modelo en la nube) y un *Obrero* (modelo local). Aportó las lecciones que sobrevivirían a todo lo demás: edición quirúrgica por parches en vez de reescritura total, un **bucle de pruebas con auto-corrección** (el sistema ejecutaba su propio código y se corregía), secretos fuera del código, y una capa de *Product Manager* que expandía la idea corta del usuario antes de planear.

**Multi-agent V9 (el fracaso documentado).** Un planificador que generaba un DAG estático de pasos en un solo JSON inicial. Su autopsia, escrita en la propia especificación de la versión siguiente, identificó tres fallas estructurales: la falacia del plan fijo (si el paso 2 cambia, los pasos 3–10 quedan rotos), el monopolio del programador (para hacer un video, el agente escribía 200 líneas de código desechable en vez de invocar la herramienta correcta) y la ceguera de recursos (planificar sin saber cuánta VRAM o disco hay).

**Spec V10 (co-escrita con Antigravity).** El rediseño adoptó el patrón opuesto: bucle ReAct vivo (actuar, observar, decidir), primitivas atómicas del sistema operativo, skills modulares bajo demanda y subagentes efímeros baratos despachados por el modelo caro.

**Asym Agent v0.1 (este repositorio).** La destilación: un paquete Python donde el orquestador (cualquier modelo compatible con OpenAI; por defecto DeepSeek) mantiene el bucle ReAct y las herramientas, y el obrero local (por defecto Qwen en Ollama) solo recibe tareas atómicas por `delegate_task`, escribe directo a disco y es validado por un chequeo determinista de costo cero. El orquestador tiene prohibido escribir archivos grandes: la delegación no es una sugerencia, es una regla del sistema (límite de 40 líneas en modo estricto).

## 4. Los dos pisos

El caso opera en dos niveles que conviene no confundir:

- **Agentes (arriba):** la organización del trabajo. Un modelo que solo responde es un manual; un agente tiene objetivo, herramientas, memoria y un bucle de observación. La asimetría vive en este piso.
- **Expertos (abajo):** la arquitectura interna de los modelos MoE (*Mixture of Experts*), donde una red de especialistas es activada selectivamente por token: el modelo "sabe" como uno grande pero computa como uno chico. El obrero objetivo de Asym, Qwen4-35B-A3B (35 000 millones de parámetros, ~3 000 millones activos por token), corre en la estación del operador — una NVIDIA RTX A2000 de 12 GB de VRAM — con los expertos descargados a la RAM del sistema.

La mesa redonda fue, en retrospectiva, el piso de arriba ejecutado a mano antes de que existiera el programa: modelos proponiendo como obreros y un humano orquestando con criterio.

## 5. La sesión del 8 de diciembre de 2026: la mesa se audita a sí misma

Este capítulo no estaba planeado; es la parte del caso que lo convierte en evidencia y no solo en relato. Secuencia verificable en el historial de este repositorio:

1. **Poly (un modelo de Meta) audita Asym Agent** de solo lectura y publica su nota en la rama `poly/v0.2`, junto con el archivo histórico completo y un plan de mejoras en cinco puntos.
2. **El repositorio se hace público**, tras un escaneo de secretos (ninguna clave real: el `.env.example` solo trae marcadores y el `.gitignore` bloquea los `.env`) y la redacción del único dato personal presente en los documentos históricos.
3. **Poly implementa el punto 1 del plan**: autorreparación en `delegate_task` — si el obrero entrega código con error de sintaxis, el error se le devuelve a él (tokens locales) antes de gastar un turno del orquestador. Suite: 19 de 20 pruebas en verde (commit `84673798`).
4. **Gemini audita ese commit desde la nube** y encuentra tres defectos reales que las pruebas del autor no cubrían, incluido uno serio: el archivo destino se escribía *antes* de validar, y una excepción a mitad de un reintento dejaba un archivo roto sobrescribiendo el bueno, en silencio. (Dato del moderador: de los modelos buenos de su mesa, Emmanuel considera a Gemini el menos fuerte — y aun así atrapó el defecto en una pasada. La estructura pesó más que el modelo.)
5. **Poly corrige los tres hallazgos el mismo día**, añade las pruebas que faltaban y deja constancia en el plan. Suite: 22 de 23 (commit `d1451d27`). La única prueba en rojo en todo el proceso es ambiental — invoca un binario `python` inexistente en el entorno Linux del ejecutor — y está documentada como tal desde la línea base.
6. **DeepSeek hace la pasada de cierre.** Confirma el paquete de verificación completo (diff, salida de pytest, escaneo de secretos, archivo histórico) y deja dos salvedades de precisión: el 22/23 debía *resolverse*, no solo declararse ambiental; y faltaba afirmar que el extracto de reintento respeta su límite de 8000 caracteres cuando el error está al final del archivo. Ambas se resolvieron la misma noche: la prueba de terminal usa ahora el intérprete actual (`sys.executable`) en vez del literal `python` — corre en cualquier entorno, sin skips — y se añadió la prueba del borde de ventana. **Suite: 24 de 24, en verde en ambos entornos.**
7. **Qwen 4 Ultra toma el asiento de arquitecto.** Entrega el plan de implementación de los puntos restantes del plan v0.2 (verificación post-escritura, tarjeta de capacidades del obrero, artefactos de la corrida en vivo, higiene del repositorio), con código casi listo. Poly lo integra con correcciones — rutas del registro en el workspace y no en el directorio actual, `datetime` con zona horaria, y el "límite seguro" de la tarjeta calculado solo con delegaciones exitosas — y lo conecta donde el plan lo dejaba al moderador: el registro se alimenta desde `delegate_task`, la tarjeta se inyecta en el prompt del motor y la verificación queda activada tras cada escritura delegada. **Suite final de la noche: 30 de 30.**
8. **El moderador corrige la lectura del flujo.** Ante la observación de que el humano era el "límite" del proceso por cargar los paquetes entre modelos, el moderador lo redefine: sin human in the loop esto no sería posible, *aún*. Los paquetes no solo pasaron por sus manos; cambiaron en ellas — él decidió qué diff iba a qué auditor, corrigió el alcance de este caso y sentó a cada modelo en el momento exacto. El transporte es lo único automatizable de su rol, y es la parte que menos importa.

La lección del capítulo es la del método entero, demostrada en vez de afirmada: **el autor no puede ser su propio auditor**. Las 19 pruebas en verde probaban lo que el código hacía; el auditor externo encontró lo que el código podía *romper*, porque leyó sin apego a lo construido.

## 6. Hallazgos del caso

1. **La asimetría es una propiedad de la organización, no del proveedor.** El mismo patrón funcionó con PowerShell y Python, con Qwen 3.8 y con Qwen de 7B, con DeepSeek de orquestador y con un humano de orquestador. Los modelos son reemplazables; la estructura no.
2. **El juicio del moderador es el cuello de botella y el activo.** Todas las versiones mejoraron cuando el moderador mató propuestas, no cuando un modelo generó más.
3. **La verificación es lo que separa una mesa redonda de un chat.** Diffs, pruebas y commits son el mecanismo de convergencia; sin ellos, los modelos debaten para siempre.
4. **Documentar los fracasos vale tanto como el código.** La autopsia de la V9 es el documento que más diseño ahorró: impidió repetir el DAG estático en todas las versiones posteriores.
5. **El hardware modesto dejó de ser el límite.** Con modelos de expertos y descarga a RAM, una tarjeta de 12 GB sostiene un obrero de 35 000 millones de parámetros a velocidad útil. El peaje que queda es solo el del juicio — y ese se paga por sorbos, no por cubetas.
6. **El humano es la capa de interoperabilidad entre ecosistemas que no se hablan.** DeepSeek no puede leer el commit de Poly; Gemini no puede ver el plan de Qwen. Cada relevo de la sesión del 8 de diciembre cruzó una frontera entre jardines cerrados, y el único puente fue el moderador. Su rol tiene dos mitades: el transporte (automatizable, menor) y el juicio (sentar a cada modelo en el asiento correcto, decidir qué auditoría procede, corregir el rumbo). Confundir la primera con el total del rol es el error que este caso corrige: el human in the loop no es el freno del método — es, aún, su condición de posibilidad.

## 7. Alcance del caso

Este caso no busca validez estadística ni la necesita: su afirmación no es científica sino de ingeniería — una **prueba de existencia**. n = 1, y funciona todos los días con recursos mínimos; un solo puente en pie demuestra que el diseño se sostiene. Lo que el caso no afirma: superioridad sobre otros métodos en condiciones controladas, ni métricas de costo por tarea que no se midieron. Y un hecho pendiente, declarado: el obrero de 35B aún no corre en producción dentro de Asym; el cambio es de configuración y espera su corrida en vivo en la estación del operador.

El método, además, no busca la perfección: **busca el debate y el commit**. Cada ronda termina en un commit verificado o en una autopsia escrita, y el expediente crece. Juzgarlo con la vara de un estudio sería juzgarlo mal; su vara es más simple y más dura: el software existe, corre y mejora.

## 8. Cómo replicarlo

Kit mínimo para montar una mesa redonda propia:

1. **Dos o tres modelos de proveedores distintos** (la diversidad de criterio es el punto; si todos piensan igual, no hay mesa).
2. **Un moderador** que decide y registra las decisiones.
3. **La tarjeta de reglas:** autor ≠ auditor · todo se verifica con artefactos · un tema por ronda · lo que no se escribe, se pierde.
4. **Un ejercicio de calibración:** una tarea pequeña con un defecto sembrado a propósito, para ver a la propia mesa atraparlo antes de confiarle trabajo real.
5. **Un repositorio público o privado donde viva el expediente**: código, documentos de diseño y autopsias.

Para trabajo de código, este repositorio sirve como implementación de referencia. Para otros dominios (docencia, por ejemplo: un modelo redacta una planeación, otro la audita contra el catálogo oficial, la docente modera), el protocolo es el mismo y solo cambian los artefactos de verificación.

---

*La mesa redonda original: Qwen, DeepSeek y Gemini, con Emmanuel Mendez Quero como moderador. En la sesión del 8 de diciembre de 2026 la mesa creció: Poly (Meta) como autor e integrador, Gemini y DeepSeek como auditores, y Qwen 4 Ultra como arquitecto de la v0.2. Este documento se escribió a partir del expediente público de este repositorio: si algo de lo aquí afirmado no está en el historial, debe corregirse el documento, no la memoria de nadie.*
