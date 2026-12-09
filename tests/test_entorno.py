"""Comprobaciones del entorno: fallan con un mensaje claro si falta algo."""

import sqlite3

# Las tablas STRICT existen desde SQLite 3.37.0.
VERSION_MINIMA_SQLITE = (3, 37, 0)


def test_version_de_sqlite_soporta_tablas_strict():
    minima = ".".join(map(str, VERSION_MINIMA_SQLITE))
    assert sqlite3.sqlite_version_info >= VERSION_MINIMA_SQLITE, (
        f"Se necesita SQLite {minima} o posterior (tablas STRICT); "
        f"este Python usa SQLite {sqlite3.sqlite_version}."
    )
