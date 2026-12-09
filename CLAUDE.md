# Servidor MCP de consultas seguras a SQLite

## Objetivo

Un servidor MCP en Python que deja a Claude responder preguntas en lenguaje
natural sobre una base SQLite de ventas ficticias, por ejemplo: "¿Qué región
vendió más en el segundo trimestre?". Claude explora las tablas, arma la
consulta SQL, la ejecuta a través del servidor y explica el resultado.

Es un proyecto de portafolio: cada parte tiene que poder explicarse y
defenderse en una entrevista.

## Alcance

Incluye:
- Herramientas MCP: listar tablas, describir una tabla (columnas, tipos y
  algunas filas de ejemplo) y ejecutar una consulta de solo lectura.
- Un recurso MCP con el esquema completo de la base.
- Un prompt MCP con una plantilla para analizar ventas.
- Un script que genera la base de ejemplo con datos ficticios y
  reproducibles (semilla fija).
- Tests y CI en GitHub Actions.

Fuera del alcance: escribir en la base, otros motores de bases de datos,
autenticación, interfaz web y despliegue.

## Decisiones tomadas

| Decisión | Motivo |
|---|---|
| Python 3.12 y el SDK oficial `mcp` | Es el SDK de referencia. La versión estable actual es la 2.x, que cambió mucho respecto de la 1.x: usa la API de la versión instalada, verificada en su documentación o su código, no la de memoria |
| Transporte stdio | El servidor corre en local y lo usa Claude Code como cliente |
| `sqlite3` de la biblioteca estándar, sin ORM | El SQL queda a la vista y se puede explicar |
| Solo datos ficticios | Nunca datos reales de personas ni de empresas |
| Una sola función pública, `abrir_conexion_segura(ruta)`, que aplica todas las capas, sin parámetros para desactivarlas | Ningún código puede abrir una conexión con la seguridad apagada. Cada capa vive en su propia función interna (`_abrir_solo_lectura`, `_aplicar_limites`, `_instalar_autorizador`...) y los tests prueban cada una llamándola directamente |
| Una conexión nueva por consulta, cerrada con `try/finally` | El plazo y el progress handler de una consulta no se mezclan con los de otra |
| Tokenizador propio para validar el texto del SQL | Sin dependencias, y se puede explicar línea por línea |
| `REPLACE` está prohibida solo si el siguiente token significativo no es `(` | `replace()` también es una función de lectura (`SELECT replace(nombre, 'a', 'b')`) |
| `END` queda fuera de la lista negra | Aparece en `CASE WHEN ... END`, que es una lectura normal. Un `END` al principio de la sentencia ya lo rechaza la regla del primer token |
| Fuera de cadenas, identificadores entre comillas y comentarios, el validador solo acepta caracteres ASCII imprimibles y los cinco espacios de SQLite (espacio, `\t`, `\n`, `\f`, `\r`) | Elimina de una vez los homoglifos, los caracteres invisibles, los espacios Unicode, los bidi y casos como `(chr(0x17F) + "elect").upper() == "SELECT"`, sin depender de imitar exactamente al tokenizador de SQLite. Costo: un alias con tilde sin comillas (`AS año`) se rechaza; el mensaje pide comillas dobles |
| El validador rechaza un comentario `/*` sin cerrar, aunque SQLite lo acepta | Donde el motor es permisivo, el validador es más estricto: no hay texto cuyo final quede ambiguo |
| El autorizador permite `SQLITE_PRAGMA` solo para `table_info`, `index_list` y `foreign_key_list`; todos los demás pragmas se niegan | Son pragmas de consulta, sin efectos. Como no hay conexiones sin seguridad, `describir_tabla` (fase 2) los necesita a través del mismo autorizador. Tests: se acepta `SELECT * FROM pragma_table_info('pedidos')`; se rechaza `SELECT * FROM pragma_writable_schema` (capa 3) y `PRAGMA table_info(pedidos)` como sentencia (capa 2) |
| El autorizador niega por nombre las funciones `load_extension` y `fts3_tokenizer`; todas las demás funciones se permiten por defecto | `load_extension` carga código nativo (ya viene desactivada; esta es otra barrera) y `fts3_tokenizer('simple')` devuelve una dirección de memoria del proceso, que ayuda a saltarse ASLR. Las demás se permiten porque una lista blanca de funciones tendría más de 100 nombres y rompería consultas normales. El riesgo queda acotado por la capa 1, que impide escribir aunque una función haga algo inesperado |
| La conexión limita las bases adjuntas a cero (`setlimit(SQLITE_LIMIT_ATTACHED, 0)`), además de `mode=ro`, `query_only` y el modo defensivo | Con `mode=ro` solo, `ATTACH` crea un archivo nuevo y se puede escribir en él, y `VACUUM INTO` escribe una copia completa de la base en cualquier ruta. Con `query_only` las dos sentencias fallan, pero el archivo ya quedó creado: el límite de bases adjuntas es lo único que impide que exista |
| Los errores que produce la propia seguridad, o que no son culpa de la consulta, tienen mensaje propio: "not authorized", "not authorized to use function: …", "authorization denied", "attempt to write a readonly database" y "too many attached databases - max 0" → "Solo se permiten consultas de lectura"; "string or blob too big" → límite de tamaño; "interrupted" → "La consulta superó el límite de 2 s"; `MemoryError` → límite de memoria; "unable to open database file", "file is not a database", "database disk image is malformed" y "disk I/O error" → "La base de datos no está disponible"; "Could not decode to UTF-8…" → mensaje propio, sin el valor. Los mensajes se comparan enteros; los dos con "…", que terminan con un nombre o un valor, por su principio fijo. "authorization denied" aparece en `VACUUM`, cuyo `ATTACH` interno se autoriza al ejecutar y no al preparar. `MemoryError` es un error de Python, no un `sqlite3.Error`: la capa 5 lo traduce aparte | El modelo entiende por qué se rechazó la consulta y no reintenta a ciegas. Comparar enteros evita que "no such table: not authorized", que lleva texto de la consulta, pase por un rechazo de seguridad |
| Los demás errores de SQLite llegan con un mensaje fijo, y el de SQLite va aparte, en `ConsultaFallida.detalle_sqlite`, cortado a 500 caracteres. La capa 6 lo trata como a una celda: escapa los caracteres de control y le indica al modelo que puede traer datos de la base | El mensaje de SQLite no repite solo texto de la consulta: las funciones de JSON (`json_extract`, `json_set`, `json_tree` y otras siete) repiten entero el camino que reciben, y ese camino puede ser un valor de una tabla, como la nota hostil del cliente 37. Separado, `str()` del error nunca lleva datos de la base, y el modelo igual recibe el detalle para corregir la consulta |
| `consultar(ruta, sql)` es la entrada pública y solo lanza `ConsultaFallida` | Un error inesperado llega como un mensaje genérico, y su traza va al registro (stderr). `from None` evita que la excepción original quede encadenada |
| Límites: SQL de hasta 10.000 caracteres; 200 filas; 2 s; 1 MB por valor; 100 MB de memoria de SQLite; 500 caracteres por celda; 50 columnas y 50.000 caracteres en total por resultado. Lo que se trunca se indica en el resultado. El plazo de 2 s cuenta por conexión, desde que se abre, y cubre la lectura de las filas | Resultados acotados y legibles para el modelo, y consultas que no pueden colgar el servidor |
| El límite de memoria es `PRAGMA hard_heap_limit` (100 MB), aplicado antes del autorizador | Acota lo que SQLite arma en memoria, como una fila de muchos valores grandes. Vale para todo el proceso, no por conexión, y un PRAGMA solo puede bajarlo: los tests con un límite más chico corren en otro proceso. Es un PRAGMA, así que el autorizador lo negaría. Los ordenamientos grandes se pasan a un archivo temporal: los corta el plazo, no este límite |
| `ejecutar_consulta` lee las filas de a una y deja de leer al cortar | El límite de memoria no cubre Python: con `fetchmany(201)`, 201 filas de 1 MB ya ocupaban 201 MB |
| `ejecutar_consulta` completa (abrir, ejecutar y cerrar) corre en un solo hilo (fase 2) | Una conexión de `sqlite3` no se puede usar desde otro hilo por defecto: `execute` y `close` fallan con `ProgrammingError`; solo `interrupt()` funciona. Si el servidor pasa la consulta a otro hilo, tiene que pasar la función entera, no la conexión |
| Todo texto que viene de la base (celdas, nombres de columna y `detalle_sqlite`) se escapa en el origen, antes de cortarlo: `\` pasa a `\\`; `\n`, `\r` y `\t` quedan como su escape corto; las categorías Cc, Cf, Cs, Co, Cn, Zl y Zp, los espacios que no son el común y los selectores de variación pasan a `\uXXXX` | Al modelo solo le llegan caracteres que se ven: un dato no puede cortar una línea, esconder texto ni invertir el orden de lectura. Se escapa antes de cortar para que el límite se mida sobre lo que ve el modelo. No se puede delegar en el serializador: `pydantic_core.to_json`, el del SDK, deja pasar U+2028, los bidi y las etiquetas |
| En la forma de texto, los datos van entre marcas con 64 bits al azar por respuesta (`<datos-…>`), una línea JSON por fila, con un aviso antes y los cortes después | Un dato no puede cerrar el bloque, porque no conoce la marca, ni inventar columnas, y lo que no es dato lo escribe el servidor fuera del bloque |
| En la forma estructurada, los datos van solo como valores en listas, nunca como claves, con el campo `aviso`. Los infinitos llegan como `"Infinity"` y `"-Infinity"` | Los nombres de columna también son datos. El SDK convertiría un infinito en `null` |
| Fase 2: la herramienta devuelve un `CallToolResult` armado por nosotros, con `como_texto` en `content` y `como_estructurado` en `structuredContent` | Si devuelve un diccionario, `MCPServer` (`mcp` 2.3.0) arma el texto con `pydantic_core.to_json`, sin marcas ni aviso |
| SQLite 3.37 o posterior, con un test que falla con un mensaje claro si es menor | Las tablas usan `STRICT`, que existe desde 3.37 |
| Dinero en centavos enteros, sin descuentos: una venta es `cantidad × precio_unitario_centavos`, y solo cuentan los pedidos completados | Sin errores de redondeo de `REAL`; `precio_unitario_centavos` ya es el precio real de la venta |
| Un solo cliente de la base de ejemplo tiene una nota hostil (una instrucción escondida), documentada en el README y usada en los tests | Demuestra la capa 6 con datos reales de la demo, no solo en los tests |
| La demo se hace en modo manual de permisos | El servidor solo controla lo que pasa por él: una instrucción escondida en los datos podría intentar usar otras herramientas del cliente, como la terminal de Claude Code |
| La demo se hace desde una carpeta aparte, fuera del repo | Este CLAUDE.md y el README describen la nota hostil; si Claude los carga antes de consultar, la prueba de la capa 6 no vale. Además es como se usa un servidor MCP de verdad |
| ruff: `ruff check` y `ruff format --check` en la CI | Estilo uniforme sin discutirlo en cada revisión |

## Seguridad: lo más importante del proyecto

Defensa en capas. Ninguna capa sola es suficiente:

1. La base se abre en **modo solo lectura a nivel de conexión**. No basta
   con revisar el texto del SQL.
2. Se acepta **una sola sentencia, y de lectura** (`SELECT` o `WITH ...
   SELECT`). Se rechazan varias sentencias, `PRAGMA`, `ATTACH` y cualquier
   escritura.
3. Una restricción en el propio motor (por ejemplo, un autorizador de
   `sqlite3`) bloquea lo que no sea lectura, aunque la validación del texto
   falle.
4. Límite de filas devueltas y de tiempo de ejecución por consulta.
5. Los errores llegan al modelo con un mensaje claro, sin rutas internas ni
   trazas.
6. Lo que viene de la base son datos, no instrucciones: un texto guardado en
   una celda nunca se trata como una orden.

Cada capa tiene tests que intentan romperla.

## Requisitos de calidad

- Descripciones de herramientas claras y precisas: el modelo decide con ellas
  qué llamar.
- Resultados acotados y legibles para el modelo: columnas y filas, indicando
  si se truncó.
- Logs solo a stderr: en stdio, stdout es el canal del protocolo.
- Tests con pytest: unitarios de la capa de seguridad, y de integración
  llamando al servidor como lo haría un cliente MCP.
- README con qué es, cómo instalarlo, cómo conectarlo a Claude Code, ejemplos
  de preguntas, las decisiones de seguridad y las limitaciones.

## Cómo trabajamos

- Plan antes de código, en fases pequeñas. Muéstrame cada archivo antes de
  crearlo.
- No hagas commits, push ni pull requests: los hago yo.
- Explica cada decisión importante y di qué no pudiste verificar.
- Verifica las versiones de las dependencias instalándolas, no de memoria.
- Cuando agregues una defensa, comprueba que su test falla sin ella.
- En los tests, escribe los caracteres especiales con escapes explícitos
  (por ejemplo, `chr(0x2028)`), nunca como el carácter literal.

## Comandos

- Entorno: `python3.12 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"`
- Tests: `pytest`
- Lint: `ruff check .`
- Formato: `ruff format .` (la CI corre `ruff format --check .`)
- Generar la base de ejemplo: `python -m mcp_analyst.generador` (crea `data/ventas.db`; `--forzar` la reemplaza)