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
"""

import sqlite3
from pathlib import Path


def abrir_conexion_segura(ruta: Path) -> sqlite3.Connection:
    """Abre la base con todas las capas de seguridad del motor.

    Las capas 3 (autorizador) y 4 (límites) se agregan en sus fases.
    """
    return _abrir_solo_lectura(ruta)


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
