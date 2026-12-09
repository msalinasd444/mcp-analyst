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

Todos los datos son ficticios y se generan con una semilla fija.
(Se completa en la fase 1b.)

### Cómo se calcula una venta

El monto de cada línea de pedido es `cantidad × precio_unitario_centavos`, y
solo cuentan los pedidos con `estado = 'completado'`. Los montos están en
centavos enteros: para expresarlos en unidades se divide por 100.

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
