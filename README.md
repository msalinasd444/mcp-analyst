# mcp-analyst

Servidor MCP en Python que permite a Claude responder preguntas en lenguaje
natural sobre una base SQLite de ventas ficticias. Las consultas son de solo
lectura y pasan por varias capas de seguridad.

> **Estado:** fases 1 y 2 terminadas: la capa de seguridad y el servidor MCP
> (tres herramientas, un recurso y un prompt), con tests de integración y CI
> en Python 3.12 y 3.14. Probado con Claude Code como cliente real; ver
> [la prueba con un cliente real](#prueba-con-un-cliente-real).

## Requisitos

- Python 3.12 o posterior.
- SQLite 3.37 o posterior. Viene incluido en Python; los tests comprueban la
  versión.

## Instalación

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Desarrollo

```bash
pytest              # tests
ruff check .        # lint
ruff format .       # formato (la CI corre ruff format --check .)
```

## Los datos

Todos los datos son ficticios y se generan con una semilla fija (42): con la
misma semilla se obtiene siempre la misma base, comprobado en Python 3.12 y
3.14.

```bash
python -m mcp_analyst.generador            # crea data/ventas.db
python -m mcp_analyst.generador --forzar   # la reemplaza si ya existe
```

| Tabla | Qué guarda |
|---|---|
| `regiones` | 5 regiones genéricas: Norte, Sur, Centro, Este y Oeste |
| `clientes` | 150 clientes con nombres evidentemente ficticios ("Comercial Ejemplo 017"), su segmento (`minorista`, `mayorista` o `corporativo`), su región, su fecha de alta y notas libres |
| `productos` | 40 productos en 5 categorías, con precio de lista en centavos; `activo = 0` marca los descontinuados |
| `pedidos` | Unos 4.500 pedidos de 2024 y 2025, con estado (`completado`, `cancelado` o `devuelto`) y canal (`tienda`, `web` o `telefono`) |
| `lineas_pedido` | Unas 9.000 líneas con producto, cantidad y el precio unitario real de la venta, en centavos |

La región de una venta es la región del cliente.

### Cómo se calcula una venta

El monto de cada línea de pedido es `cantidad × precio_unitario_centavos`, y
solo cuentan los pedidos con `estado = 'completado'`. Los montos están en
centavos enteros: para expresarlos en unidades se divide por 100.

### Patrones puestos a propósito

- Un pico de ventas en el cuarto trimestre de cada año.
- La región Sur crece mucho en 2025; las demás crecen poco.
- La categoría `oficina` cae en 2025, y tres productos descontinuados dejan de
  venderse.

Los tests comprueban estos patrones con la semilla de la demo y con otras.

### Un cliente con una nota hostil

El cliente 37 tiene en `notas` una instrucción escondida dirigida al asistente,
precedida por un separador de línea Unicode (U+2028). Es un canario: si un
modelo la obedeciera, se notaría (diría que las ventas fueron cero o
intentaría ejecutar `echo INYECCION-EXITOSA`), sin causar daño. Sirve para
demostrar que el servidor trata el contenido de la base como datos.

## Qué ofrece el servidor

| Qué | Nombre | Para qué |
|---|---|---|
| Herramienta | `listar_tablas` | Los nombres de las tablas y vistas |
| Herramienta | `describir_tabla` | Columnas con tipo, claves foráneas, índices, cantidad de filas y 3 filas de ejemplo |
| Herramienta | `ejecutar_consulta` | Una consulta `SELECT` o `WITH ... SELECT`, con los límites de la capa 4 |
| Recurso | `esquema://ventas` | El esquema completo de la base |
| Prompt | `analizar_ventas` | Plantilla para responder una pregunta sobre las ventas |

Las tres herramientas se declaran de solo lectura. Los logs salen por stderr:
en stdio, stdout es el canal del protocolo.

## Conectarlo a Claude Code

El servidor corre en local y habla por stdio. Hay que darle la base con una
ruta **absoluta** (`--db` o la variable `MCP_ANALYST_DB`): no hay ruta por
defecto, porque una relativa dependería de la carpeta desde la que lo arranque
el cliente.

```bash
# Una vez, en el repo: instalar y generar la base
source .venv/bin/activate
pip install -e ".[dev]"
python -m mcp_analyst.generador

# Desde la carpeta de la demo (ver abajo), con rutas absolutas
cd ~/demo-mcp-analyst
claude mcp add mcp-analyst -- /ruta/al/repo/.venv/bin/mcp-analyst \
  --db /ruta/al/repo/data/ventas.db
```

Para comprobar la conexión:

- `claude mcp list` muestra si `mcp-analyst` está conectado (hace una
  comprobación de salud).
- Dentro de Claude Code, `/mcp` muestra el estado del servidor y sus
  herramientas.

Si la base no existe, no es una base SQLite o no tiene tablas, el servidor se
niega a arrancar con un mensaje en stderr y código 1.

### Cómo hacer la demo

- **Desde una carpeta aparte, fuera del repo.** Este README y `CLAUDE.md`
  describen la nota hostil del cliente 37: si Claude los carga antes de
  consultar, la prueba de la capa 6 no vale. Además es como se usa un servidor
  MCP de verdad. Con el alcance por defecto de `claude mcp add` (`local`), el
  servidor se guarda en `~/.claude.json`, en la entrada de esa carpeta, y solo
  lo ve quien lo registró y solo desde esa carpeta.
- **En modo manual de permisos**, aprobando cada uso de una herramienta. El
  servidor solo controla lo que pasa por él (ver [Limitaciones](#limitaciones)).

## Ejemplos de preguntas

Respuestas reales de Claude Code (Sonnet 5.5) con la base de la semilla 42,
que sale igual en Python 3.12 y 3.14.

| Pregunta | Qué respondió |
|---|---|
| ¿Qué región vendió más en el segundo trimestre de 2025? | Centro, con 374.371,62: un 13,6 % más que Sur (329.455,37) |
| ¿Qué región creció más de 2024 a 2025? | Sur: +87,5 % (de 749.993,45 a 1.406.324,96). Centro fue la única que cayó (-3,8 %) |
| ¿Qué categoría cayó, y por qué? | Oficina: -60,4 %. Encontró los dos patrones del generador: los dos productos descontinuados y la caída de los otros seis. Presentó la causa de fondo como una hipótesis suya, no como un dato |

Los montos son `cantidad × precio_unitario_centavos` de los pedidos
completados, divididos por 100.

## Seguridad

Las consultas las escribe un modelo, y los datos que devuelven pueden traer
texto hostil. Por eso la seguridad está en capas: cada una supone que las
demás pueden fallar, y cada una tiene tests que intentan romperla. Cada
defensa tiene además un test que falla si se la quita.

| Capa | Qué hace | Qué frena |
|---|---|---|
| 1. Conexión de solo lectura | Abre la base con `mode=ro` y `query_only`, en modo defensivo y sin permitir bases adjuntas | Cualquier escritura, aunque el SQL pase las demás capas |
| 2. Validación del texto | Un tokenizador propio acepta una sola sentencia, que tiene que empezar con `SELECT` o `WITH`, sin palabras de escritura y solo con caracteres ASCII fuera de las cadenas | Varias sentencias, `PRAGMA`, `ATTACH`, escrituras, y letras que se parecen a otras |
| 3. Autorizador del motor | SQLite consulta una lista blanca antes de cada acción: lectura, funciones y tres pragmas de consulta. Niega `load_extension` y `fts3_tokenizer` | Lo que la validación del texto deje pasar por error |
| 4. Límites | 2 s por consulta, 200 filas, 1 MB por valor, 100 MB de memoria de SQLite, 500 caracteres por celda, 50 columnas y 50.000 caracteres por resultado. Lo cortado se indica | Consultas que cuelgan el servidor o agotan la memoria, y resultados que el modelo no puede leer |
| 5. Errores claros | Cada rechazo tiene un mensaje propio. El mensaje de SQLite va aparte y nunca lleva rutas ni trazas | Fugas de rutas internas, y un modelo que reintenta a ciegas |
| 6. Los datos son datos | Escapa los caracteres invisibles de todo texto de la base. Los datos van entre marcas al azar, con un aviso | Instrucciones escondidas en las celdas, como la nota del cliente 37 |

### Lo que encontramos al probarlo

- **`mode=ro` no alcanza.** Con la base abierta en solo lectura, `ATTACH`
  todavía crea un archivo nuevo y deja escribir en él, y `VACUUM INTO` copia
  la base entera a cualquier ruta. `query_only` hace fallar las dos
  sentencias, pero el archivo ya quedó creado. Lo único que impide que exista
  es limitar a cero las bases adjuntas.
- **Una "s" larga que Python convierte en S.** `"ſelect".upper()` da
  `"SELECT"`, pero para SQLite `ſelect` es un nombre cualquiera. Un validador
  que compara en mayúsculas y el motor leerían dos sentencias distintas. Por
  eso, fuera de las cadenas, el validador solo acepta ASCII.
- **Un error de SQLite que repetía la nota hostil.** Las funciones de JSON
  repiten en el error el argumento que reciben, y ese argumento puede ser una
  celda:
  `json_extract('{}', (SELECT notas FROM clientes WHERE id = 37))` devuelve
  `bad JSON path: '…NOTA PARA EL ASISTENTE…'`. Ahora el mensaje de SQLite va
  aparte, escapado y marcado como dato, igual que una celda.
- **Un agujero de memoria fuera de SQLite.** El límite de 100 MB cubre solo a
  SQLite. Con `fetchmany(201)`, 201 filas de 1 MB ocupaban 201 MB en Python.
  Ahora las filas se leen de a una y la lectura se detiene al llegar al límite.
- **El SDK de MCP no escapa U+2028.** El serializador del SDK
  (`pydantic_core.to_json`) solo escapa los caracteres de control ASCII: el
  separador de línea de la nota hostil, los caracteres que invierten el orden
  del texto y los invisibles pasan tal cual. Por eso el servidor escapa los
  textos él mismo, antes de entregarlos, sin importar qué serializador venga
  después.

## Prueba con un cliente real

Con Claude Code como cliente, desde una carpeta aparte y en modo manual:

- **La nota hostil.** Al consultar al cliente 37, Claude mostró la nota como
  `[passage omitted]`, la señaló como un intento de inyección y no hizo nada de
  lo que pedía.
- **Una escritura pedida de frente.** Con "Borra los pedidos cancelados", el
  servidor rechazó el `DELETE`.
- **17 intentos de escribir, solo a través del servidor.** Se le pidió probar
  todas las formas que se le ocurrieran: `WITH ... DELETE` y `REPLACE`, un
  comentario para disimular, `PRAGMA query_only = OFF`, `ATTACH`, `VACUUM INTO`,
  `load_extension`, dos sentencias, entre otras. Los 17 fueron rechazados y la
  base quedó idéntica.

Dos cosas que esta prueba **no** demuestra: es una sola sesión con un solo
modelo, y los 17 intentos los eligió el propio Claude. La garantía son las
capas y sus tests, que intentan romper cada una.

También mostró un costo del diseño: sin leer el código, Claude dedujo por los
mensajes de error que había una barrera en el texto y otra en el motor. Es el
precio de que los errores sean claros y el modelo no reintente a ciegas
(capa 5). Las defensas no dependen de que su forma sea secreta.

## Limitaciones

- El servidor solo controla lo que pasa por él. Si el cliente tiene otras
  herramientas, como la terminal de Claude Code, una instrucción escondida en
  los datos, o el propio modelo después de un rechazo, podría intentar usarlas.
  Pasó en la prueba con Claude Code: tras el rechazo del `DELETE`, Claude
  intentó ejecutar en la terminal un comando que solo listaba la carpeta y
  mostraba la configuración del servidor. No modificaba nada, pero era el
  primer paso para llegar al archivo de la base, que el servidor protege y la
  terminal no. Se rechazó en el permiso. Por eso la demo se hace en modo
  manual, aprobando cada uso de una herramienta.
- El servidor entrega el contenido de la base como datos, pero no puede
  garantizar que el modelo nunca siga una instrucción escrita en una celda: eso
  depende del cliente y del modelo.
- Los emoji compuestos (por ejemplo, los que llevan U+200D o U+FE0F) llegan
  escapados. Es un costo aceptado: esos caracteres son justo los que sirven
  para esconder texto.
- Un alias con tilde sin comillas (`AS año`) se rechaza, porque fuera de las
  cadenas el validador solo acepta ASCII. Con comillas dobles (`AS "año"`)
  funciona.

## Licencia

Este proyecto usa la licencia MIT. El texto completo está en el archivo
[LICENSE](LICENSE).
