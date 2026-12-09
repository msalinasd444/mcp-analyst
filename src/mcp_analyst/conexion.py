"""Conexiones a la base con las capas de seguridad del motor.

`abrir_conexion_segura` es la única función pública: aplica todas las capas y
no tiene parámetros para desactivarlas. Cada capa vive en su propia función
interna, y los tests prueban cada una llamándola directamente.

Capa 1: la base se abre en modo solo lectura, y la conexión se configura para
que ninguna sentencia pueda modificar la base ni dejar archivos nuevos:

- mode=ro: SQLite abre el archivo sin permiso de escritura y nunca lo crea.
- SQLITE_LIMIT_ATTACHED = 0: sin bases adjuntas. Con mode=ro solo, ATTACH
  crea un archivo nuevo en el que se puede escribir, y VACUUM INTO escribe una
  copia completa de la base en cualquier ruta. Es la única de estas defensas
  que impide que se cree el archivo: con query_only, ATTACH y VACUUM INTO
  fallan, pero el archivo ya quedó creado.
- PRAGMA query_only: bloquea toda escritura, también en tablas temporales, que
  mode=ro no cubre. Otro PRAGMA la puede apagar; por eso no es la única
  defensa, y las capas 2 y 3 rechazan PRAGMA.
- SQLITE_DBCONFIG_DEFENSIVE: impide editar el esquema a mano (writable_schema)
  y apagar el journal.

load_extension() viene desactivada en Python y no se activa nunca.

Capa 3: un autorizador del motor. Al preparar cada sentencia, SQLite le
pregunta por cada acción que esa sentencia va a hacer, y el autorizador
responde con una lista blanca: SELECT, leer columnas, CTE recursivos,
funciones (salvo algunas) y tres pragmas de consulta. Todo lo demás se niega,
incluidas las acciones que no conocemos. Decide sobre lo que el motor va a
ejecutar, no sobre el texto, así que funciona aunque la capa 2 tenga un error.

El autorizador también niega PRAGMA query_only: por eso se instala después de
_bloquear_escrituras.
"""

import sqlite3
from pathlib import Path

# Capa 3: acciones que siempre se permiten.
ACCIONES_DE_LECTURA = frozenset(
    {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE}
)

# Pragmas de consulta, sin efectos, que necesita describir_tabla (fase 2).
PRAGMAS_PERMITIDOS = frozenset({"table_info", "index_list", "foreign_key_list"})

# load_extension carga código nativo; ya viene desactivada, y esta es otra
# barrera. fts3_tokenizer('simple') devuelve una dirección de memoria del
# proceso, que ayuda a saltarse ASLR.
FUNCIONES_PROHIBIDAS = frozenset({"fts3_tokenizer", "load_extension"})


def abrir_conexion_segura(ruta: Path) -> sqlite3.Connection:
    """Abre la base con todas las capas de seguridad del motor.

    La capa 4 (límites) se agrega en su fase.
    """
    conexion = _abrir_solo_lectura(ruta)
    try:
        # Después de la capa 1: el autorizador negaría el PRAGMA query_only
        # que aplica _bloquear_escrituras.
        _instalar_autorizador(conexion)
    except BaseException:
        conexion.close()
        raise
    return conexion


def _abrir_solo_lectura(ruta: Path) -> sqlite3.Connection:
    """Capa 1: abre la base en modo solo lectura y bloquea toda escritura."""
    conexion = sqlite3.connect(_uri_solo_lectura(ruta), uri=True)
    try:
        _bloquear_escrituras(conexion)
    except BaseException:
        conexion.close()
        raise
    return conexion


def _uri_solo_lectura(ruta: Path) -> str:
    """La URI file: de la base con mode=ro.

    as_uri() codifica ?, # y % de la ruta: un nombre de archivo como
    "ventas.db?mode=rwc" no puede agregar parámetros a la URI.
    """
    return f"{Path(ruta).resolve().as_uri()}?mode=ro"


def _bloquear_escrituras(conexion: sqlite3.Connection) -> None:
    conexion.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    conexion.execute("PRAGMA query_only = ON")
    conexion.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)


def _instalar_autorizador(conexion: sqlite3.Connection) -> None:
    """Capa 3: el motor consulta a _autorizar antes de cada acción."""
    conexion.set_authorizer(_autorizar)


def _autorizar(
    accion: int,
    arg1: str | None,
    arg2: str | None,
    base: str | None,
    origen: str | None,
) -> int:
    """Lista blanca de acciones. Lo que no está permitido se niega.

    SQLite pasa en minúsculas el nombre del pragma (arg1) y el de la función
    (arg2), aunque la consulta los escriba en mayúsculas.
    """
    if accion in ACCIONES_DE_LECTURA:
        return sqlite3.SQLITE_OK
    if accion == sqlite3.SQLITE_FUNCTION and arg2 not in FUNCIONES_PROHIBIDAS:
        return sqlite3.SQLITE_OK
    if accion == sqlite3.SQLITE_PRAGMA and arg1 in PRAGMAS_PERMITIDOS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY
