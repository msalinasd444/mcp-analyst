# mcp-analyst

Servidor MCP en Python que permite a Claude responder preguntas en lenguaje
natural sobre una base SQLite de ventas ficticias. Las consultas son de solo
lectura y pasan por varias capas de seguridad.

> **Estado:** fase 1 terminada: la capa de seguridad, con sus seis capas y
> sus tests. Fase 2 pendiente: el servidor MCP (herramientas, recurso y prompt).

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
misma semilla y la misma versión de Python se obtiene siempre la misma base.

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

## Conectarlo a Claude Code

Pendiente (fase 2).

## Ejemplos de preguntas

Pendiente (fase 2).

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

## Limitaciones

- El servidor solo controla lo que pasa por él. Si el cliente tiene otras
  herramientas, como la terminal de Claude Code, una instrucción escondida en
  los datos podría intentar usarlas. Por eso la demo se hace en modo manual,
  aprobando cada uso de una herramienta.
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
