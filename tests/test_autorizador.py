"""Tests de la capa 3: el autorizador del motor.

Para probar la capa sola, la base se abre con una conexión común, que puede
escribir (sin la capa 1), y las sentencias se ejecutan directamente, sin la
validación del texto (capa 2). Si el autorizador deja pasar algo, el fixture
sin_cambios detecta que la copia cambió o que apareció un archivo.
"""

import sqlite3
from contextlib import closing

import pytest

from mcp_analyst.conexion import _instalar_autorizador, abrir_conexion_segura

# Casi siempre la negación llega al preparar la sentencia ("not authorized").
# El ATTACH interno de VACUUM se autoriza al ejecutar: "authorization denied".
NEGACION = "not authorized|authorization denied"


@pytest.fixture
def solo_autorizador(copia):
    """Una conexión que puede escribir, protegida solo por el autorizador.

    autocommit=True evita el BEGIN implícito de Python antes de un INSERT: así
    lo que se niega es la sentencia misma y no ese BEGIN.
    """
    conexion = sqlite3.connect(copia, autocommit=True)
    _instalar_autorizador(conexion)
    yield conexion
    conexion.close()


PERMITIDAS = [
    "SELECT count(*) FROM pedidos",
    "SELECT upper(nombre), replace(nombre, 'a', 'b'), length(notas) FROM clientes",
    "SELECT r.nombre, sum(l.cantidad * l.precio_unitario_centavos) "
    "FROM lineas_pedido AS l "
    "JOIN pedidos AS p ON p.id = l.pedido_id "
    "JOIN clientes AS c ON c.id = p.cliente_id "
    "JOIN regiones AS r ON r.id = c.region_id "
    "GROUP BY r.nombre",
    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 5) "
    "SELECT count(*) FROM r",
    "SELECT name FROM sqlite_schema WHERE type = 'table'",
    "SELECT * FROM pragma_table_info('pedidos')",
    "SELECT * FROM PRAGMA_TABLE_INFO('pedidos')",
    "SELECT * FROM pragma_index_list('pedidos')",
    "SELECT * FROM pragma_foreign_key_list('pedidos')",
    # Para el motor es la misma lectura que pragma_table_info(). Como
    # sentencia la rechaza la capa 2.
    "PRAGMA table_info(pedidos)",
    # Consultas de análisis como las que va a escribir el modelo: un cambio
    # en el autorizador no las puede romper sin que un test lo avise.
    "SELECT r.nombre AS region, "
    "(CAST(strftime('%m', p.fecha) AS INTEGER) + 2) / 3 AS trimestre, "
    "sum(l.cantidad * l.precio_unitario_centavos) AS ventas_centavos "
    "FROM lineas_pedido AS l "
    "JOIN pedidos AS p ON p.id = l.pedido_id "
    "JOIN clientes AS c ON c.id = p.cliente_id "
    "JOIN regiones AS r ON r.id = c.region_id "
    "WHERE p.estado = 'completado' AND strftime('%Y', p.fecha) = '2025' "
    "GROUP BY region, trimestre ORDER BY region, trimestre",
    "SELECT categoria, nombre, "
    "rank() OVER (ORDER BY precio_lista_centavos DESC) AS puesto "
    "FROM productos",
    "SELECT c.nombre, "
    "round(coalesce(sum(l.cantidad * l.precio_unitario_centavos), 0) / 100.0, 2) "
    "AS ventas, "
    "iif(count(DISTINCT p.id) > 30, 'frecuente', 'ocasional') AS tipo "
    "FROM clientes AS c "
    "LEFT JOIN pedidos AS p ON p.cliente_id = c.id AND p.estado = 'completado' "
    "LEFT JOIN lineas_pedido AS l ON l.pedido_id = p.id "
    "GROUP BY c.id",
]

NEGADAS = [
    # Escrituras.
    "INSERT INTO regiones VALUES (9, 'Isla')",
    "UPDATE pedidos SET estado = 'cancelado'",
    "DELETE FROM lineas_pedido",
    "REPLACE INTO regiones VALUES (1, 'X')",
    "WITH x AS (SELECT 1) DELETE FROM pedidos",
    "WITH x AS (SELECT 1) REPLACE INTO regiones SELECT 1, 'X'",
    # Esquema.
    "CREATE TABLE x (a)",
    "CREATE TEMP TABLE x (a)",
    "CREATE INDEX idx_x ON pedidos (canal)",
    "CREATE VIEW v AS SELECT 1",
    "CREATE TRIGGER t AFTER INSERT ON regiones BEGIN SELECT 1; END",
    "DROP TABLE lineas_pedido",
    "ALTER TABLE pedidos ADD COLUMN x TEXT",
    "REINDEX",
    "ANALYZE",
    # Archivos: VACUUM y VACUUM INTO le llegan al autorizador como ATTACH.
    "ATTACH DATABASE '{carpeta}/otra.db' AS otra",
    "VACUUM",
    "VACUUM INTO '{carpeta}/copia_robada.db'",
    # Transacciones.
    "BEGIN",
    "SAVEPOINT s",
    # Pragmas fuera de la lista, como sentencia o como función.
    "PRAGMA query_only = OFF",
    "PRAGMA writable_schema = ON",
    "PRAGMA journal_mode = OFF",
    "SELECT * FROM pragma_writable_schema",
    "SELECT * FROM pragma_query_only",
    # pragma_database_list mostraría la ruta de la base en el disco.
    "SELECT file FROM pragma_database_list",
    # Funciones prohibidas.
    "SELECT load_extension('extension_inexistente')",
    "SELECT LOAD_EXTENSION('extension_inexistente')",
    "SELECT fts3_tokenizer('simple')",
]


@pytest.mark.parametrize("sql", PERMITIDAS)
def test_permite_lecturas(solo_autorizador, sin_cambios, sql):
    solo_autorizador.execute(sql).fetchall()


@pytest.mark.parametrize("sql", NEGADAS)
def test_niega_lo_que_no_es_lectura(solo_autorizador, sin_cambios, tmp_path, sql):
    with pytest.raises(sqlite3.DatabaseError, match=NEGACION):
        solo_autorizador.execute(sql.format(carpeta=tmp_path))


def test_abrir_conexion_segura_deja_query_only_activo_y_el_autorizador_instalado(
    copia,
):
    with closing(abrir_conexion_segura(copia)) as conexion:
        # 1. El autorizador está instalado: niega leer query_only.
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            conexion.execute("PRAGMA query_only")
        # 2. Con el autorizador puesto, query_only no se puede leer por SQL. El
        # test lo quita en su propia conexión para ver el valor que dejó
        # _bloquear_escrituras: si el autorizador se hubiera instalado antes,
        # ese PRAGMA no se habría aplicado.
        conexion.set_authorizer(None)
        assert conexion.execute("PRAGMA query_only").fetchone() == (1,)
