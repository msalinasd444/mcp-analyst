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

Se completan en la fase 1.