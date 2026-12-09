"""Tests de la capa 1: la conexión no modifica la base ni deja archivos nuevos.

Las sentencias se ejecutan directamente sobre la conexión, sin la validación
del texto (capa 2) ni el autorizador (capa 3): esta capa tiene que aguantar
sola. Cada test trabaja sobre una copia de la base, y comprueba que la copia no
cambió y que no apareció ningún archivo nuevo.
"""

import hashlib
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from mcp_analyst.conexion import (
    _abrir_solo_lectura,
    _bloquear_escrituras,
    abrir_conexion_segura,
)


def huella_archivo(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


@pytest.fixture
def copia(ruta_base: Path, tmp_path: Path) -> Path:
    """Una copia de la base para cada test: si una defensa falla, el daño
    queda en la copia y no en la base que usan los demás tests."""
    destino = tmp_path / "ventas.db"
    shutil.copyfile(ruta_base, destino)
    return destino


@pytest.fixture
def sin_cambios(copia: Path, tmp_path: Path):
    """Al terminar el test, la copia está intacta y no hay archivos nuevos."""
    antes = huella_archivo(copia)
    archivos_antes = sorted(tmp_path.iterdir())
    yield
    assert huella_archivo(copia) == antes
    assert sorted(tmp_path.iterdir()) == archivos_antes


ESCRITURAS = [
    "INSERT INTO regiones VALUES (9, 'Isla')",
    "UPDATE pedidos SET estado = 'cancelado'",
    "DELETE FROM lineas_pedido",
    "REPLACE INTO regiones VALUES (1, 'X')",
    "CREATE TABLE x (a)",
    "CREATE INDEX idx_x ON pedidos (canal)",
    "CREATE VIEW v AS SELECT 1",
    "DROP TABLE lineas_pedido",
    "ALTER TABLE pedidos ADD COLUMN x TEXT",
    "REINDEX",
    "ANALYZE",
]


def test_las_lecturas_funcionan(copia):
    with closing(_abrir_solo_lectura(copia)) as conexion:
        assert conexion.execute("SELECT count(*) FROM pedidos").fetchone()[0] > 0


@pytest.mark.parametrize("sql", ESCRITURAS)
def test_ninguna_escritura_modifica_la_base(copia, sin_cambios, sql):
    with closing(_abrir_solo_lectura(copia)) as conexion:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conexion.execute(sql)


# --- mode=ro ---


def test_escribir_falla_aunque_se_apague_query_only(copia, sin_cambios):
    # Si un PRAGMA llegara a pasar las capas 2 y 3, mode=ro sigue frenando.
    with closing(_abrir_solo_lectura(copia)) as conexion:
        conexion.execute("PRAGMA query_only = OFF")
        assert conexion.execute("PRAGMA query_only").fetchone() == (0,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conexion.execute("INSERT INTO regiones VALUES (9, 'Isla')")


def test_no_crea_la_base_si_no_existe(tmp_path):
    ruta = tmp_path / "no_existe.db"
    with pytest.raises(sqlite3.OperationalError):
        _abrir_solo_lectura(ruta)
    assert not ruta.exists()


# --- Sin bases adjuntas ---


def test_attach_no_crea_archivos(copia, sin_cambios, tmp_path):
    otra = tmp_path / "otra.db"
    with closing(_abrir_solo_lectura(copia)) as conexion:
        with pytest.raises(sqlite3.OperationalError, match="too many attached"):
            conexion.execute(f"ATTACH DATABASE '{otra}' AS otra")
    assert not otra.exists()


def test_vacuum_no_reescribe_la_base(copia, sin_cambios):
    # VACUUM adjunta internamente una base temporal, así que el primero en
    # frenarlo es el límite de bases adjuntas.
    with closing(_abrir_solo_lectura(copia)) as conexion:
        with pytest.raises(sqlite3.OperationalError):
            conexion.execute("VACUUM")


def test_vacuum_into_no_escribe_una_copia(copia, sin_cambios, tmp_path):
    # Con mode=ro solo, VACUUM INTO escribe una copia completa de la base. Con
    # query_only falla, pero el archivo queda creado: solo el límite de bases
    # adjuntas impide que exista.
    destino = tmp_path / "copia_robada.db"
    with closing(_abrir_solo_lectura(copia)) as conexion:
        with pytest.raises(sqlite3.OperationalError):
            conexion.execute(f"VACUUM INTO '{destino}'")
    assert not destino.exists()


# --- query_only ---


def test_no_se_pueden_crear_tablas_temporales(copia, sin_cambios):
    # Las tablas temporales viven en otra base, que mode=ro no cubre.
    with closing(_abrir_solo_lectura(copia)) as conexion:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conexion.execute("CREATE TEMP TABLE x (a)")


# --- Modo defensivo ---


def test_writable_schema_no_se_puede_activar(copia, sin_cambios):
    with closing(_abrir_solo_lectura(copia)) as conexion:
        conexion.execute("PRAGMA writable_schema = ON")
        assert conexion.execute("PRAGMA writable_schema").fetchone() == (0,)


# --- load_extension ---


def test_load_extension_esta_desactivada(copia, sin_cambios):
    # Viene desactivada en Python: no hay una línea de código que quitar. El
    # test deja fijo que nadie la active.
    with closing(_abrir_solo_lectura(copia)) as conexion:
        with pytest.raises(sqlite3.OperationalError, match="not authorized"):
            conexion.execute("SELECT load_extension('extension_inexistente')")


# --- La ruta ---


def test_el_nombre_del_archivo_no_agrega_parametros_a_la_uri(ruta_base, tmp_path):
    # Si la ruta no se codificara, la URI quedaría
    # file:/.../ventas.db?mode=rwc?mode=ro y SQLite abriría (y crearía)
    # ventas.db con permiso de escritura.
    carpeta = tmp_path / "a b#c%20d"
    carpeta.mkdir()
    archivo = carpeta / "ventas.db?mode=rwc"
    shutil.copyfile(ruta_base, archivo)
    with closing(_abrir_solo_lectura(archivo)) as conexion:
        assert conexion.execute("SELECT count(*) FROM regiones").fetchone() == (5,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conexion.execute("INSERT INTO regiones VALUES (9, 'Isla')")
    assert sorted(p.name for p in carpeta.iterdir()) == ["ventas.db?mode=rwc"]


def test_acepta_una_ruta_relativa(copia, monkeypatch):
    monkeypatch.chdir(copia.parent)
    with closing(_abrir_solo_lectura(Path(copia.name))) as conexion:
        assert conexion.execute("SELECT count(*) FROM regiones").fetchone() == (5,)


# --- Las defensas de la conexión sin mode=ro ---


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO regiones VALUES (9, 'Isla')",
        "CREATE TEMP TABLE x (a)",
        "ATTACH DATABASE 'otra.db' AS otra",
    ],
)
def test_bloquear_escrituras_frena_aunque_la_base_este_abierta_para_escribir(
    copia, sin_cambios, monkeypatch, sql
):
    # Simula que mode=ro faltara: la conexión se abre para escribir y solo se
    # aplican las otras defensas de la capa.
    monkeypatch.chdir(copia.parent)
    with closing(sqlite3.connect(copia)) as conexion:
        _bloquear_escrituras(conexion)
        with pytest.raises(sqlite3.OperationalError):
            conexion.execute(sql)


# --- La función pública ---


def test_abrir_conexion_segura_aplica_la_capa_1(copia, sin_cambios, tmp_path):
    with closing(abrir_conexion_segura(copia)) as conexion:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conexion.execute("INSERT INTO regiones VALUES (9, 'Isla')")
        with pytest.raises(sqlite3.OperationalError, match="too many attached"):
            conexion.execute(f"ATTACH DATABASE '{tmp_path / 'otra.db'}' AS otra")
        conexion.execute("PRAGMA writable_schema = ON")
        assert conexion.execute("PRAGMA writable_schema").fetchone() == (0,)
