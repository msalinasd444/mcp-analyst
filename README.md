# mcp-analyst

Servidor MCP en Python que permite a Claude responder preguntas en lenguaje
natural sobre una base SQLite de ventas ficticias. Las consultas son de solo
lectura y pasan por varias capas de seguridad.

> **Estado:** en construcción. Fase 1: base del proyecto, todavía sin MCP.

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

Pendiente: se documenta cada capa a medida que se implementa (fase 1c).

## Limitaciones

- El servidor solo controla lo que pasa por él. Si el cliente tiene otras
  herramientas, como la terminal de Claude Code, una instrucción escondida en
  los datos podría intentar usarlas. Por eso la demo se hace en modo manual,
  aprobando cada uso de una herramienta.
- El servidor entrega el contenido de la base como datos, pero no puede
  garantizar que el modelo nunca siga una instrucción escrita en una celda: eso
  depende del cliente y del modelo.

## Licencia

Este proyecto usa la licencia MIT. El texto completo está en el archivo
[LICENSE](LICENSE).
