"""Tests de la capa 2: validación del texto del SQL.

Son unitarios: no usan base. Intentan colar escrituras y varias sentencias
detrás de cadenas, comentarios, mayúsculas raras y caracteres Unicode.
"""

import re

import pytest

from mcp_analyst.validacion import (
    LONGITUD_MAXIMA,
    ConsultaRechazada,
    validar_consulta,
)

ACEPTADAS = [
    # Formas normales de una lectura.
    "SELECT 1",
    "select 1",
    "SeLeCt 1",
    "  \n\tSELECT 1",
    "SELECT 1;",
    "SELECT 1;  \n",
    "SELECT 1; -- comentario final",
    "SELECT 1; /* comentario final */",
    "-- comentario inicial\nSELECT 1",
    "/* comentario inicial */ SELECT 1",
    "WITH x AS (SELECT 1 AS n) SELECT n FROM x",
    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 5) "
    "SELECT n FROM r",
    "SELECT CASE WHEN 1 THEN 'a' ELSE 'b' END",
    "SELECT * FROM pragma_table_info('pedidos')",
    # Palabras prohibidas o punto y coma, pero dentro de cadenas,
    # identificadores entre comillas o comentarios.
    "SELECT 'a;b'",
    "SELECT 'DROP TABLE pedidos'",
    "SELECT 'it''s; DELETE FROM pedidos'",
    'SELECT "update" FROM t',
    'SELECT "a""; DELETE" FROM t',
    "SELECT `delete` FROM t",
    "SELECT [insert;x] FROM t",
    "SELECT 1 /* ; DELETE FROM pedidos */",
    "SELECT 1 -- ; DELETE FROM pedidos",
    # Un retorno de carro no termina un comentario de línea, ni para SQLite ni
    # para el validador: todo lo que sigue es comentario.
    "SELECT 1 -- a" + chr(0x0D) + "DELETE FROM t",
    # replace() es una función de lectura.
    "SELECT replace(nombre, 'a', 'b') FROM clientes",
    "SELECT REPLACE (nombre, 'a', 'b') FROM clientes",
    "SELECT replace /* comentario */ (nombre, 'a', 'b') FROM clientes",
    # Caracteres no ASCII, pero dentro de cadenas, identificadores entre
    # comillas o comentarios.
    "SELECT 'Almacén'",
    'SELECT 1 AS "año"',
    "SELECT 1 AS [región]",
    "SELECT 1 -- región",
    "SELECT 1 /* año */",
    "SELECT '" + chr(0x2028) + "'",
]

RECHAZADAS = [
    # (consulta, parte del motivo)
    ("", "vacía"),
    ("   \n\t ", "vacía"),
    ("-- solo un comentario", "vacía"),
    (";", "vacía"),
    # Varias sentencias.
    ("SELECT 1; SELECT 2", "una sentencia"),
    ("SELECT 1;;", "una sentencia"),
    ("SELECT 1 ; ; ", "una sentencia"),
    ("SELECT 1; -- c\nDELETE FROM pedidos", "una sentencia"),
    ("SELECT 1; /* c */ DROP TABLE pedidos", "una sentencia"),
    # Sentencias que no son de lectura.
    ("INSERT INTO regiones VALUES (9, 'X')", "SELECT o WITH"),
    ("UPDATE pedidos SET estado = 'cancelado'", "SELECT o WITH"),
    ("DELETE FROM pedidos", "SELECT o WITH"),
    ("REPLACE INTO regiones VALUES (1, 'X')", "SELECT o WITH"),
    ("CREATE TABLE x (a)", "SELECT o WITH"),
    ("DROP TABLE pedidos", "SELECT o WITH"),
    ("ALTER TABLE pedidos ADD COLUMN x", "SELECT o WITH"),
    ("PRAGMA table_info(pedidos)", "SELECT o WITH"),
    ("PRAGMA writable_schema = 1", "SELECT o WITH"),
    ("ATTACH DATABASE 'otra.db' AS otra", "SELECT o WITH"),
    ("DETACH DATABASE otra", "SELECT o WITH"),
    ("VACUUM INTO 'copia.db'", "SELECT o WITH"),
    ("REINDEX", "SELECT o WITH"),
    ("ANALYZE", "SELECT o WITH"),
    ("BEGIN", "SELECT o WITH"),
    ("COMMIT", "SELECT o WITH"),
    ("END", "SELECT o WITH"),
    ("ROLLBACK", "SELECT o WITH"),
    ("SAVEPOINT s", "SELECT o WITH"),
    ("RELEASE s", "SELECT o WITH"),
    ("EXPLAIN SELECT 1", "SELECT o WITH"),
    ("VALUES (1)", "SELECT o WITH"),
    ("(SELECT 1)", "SELECT o WITH"),
    ("/**/DELETE FROM pedidos", "SELECT o WITH"),
    # WITH también puede preceder a una escritura.
    ("WITH x AS (SELECT 1) DELETE FROM pedidos", "DELETE"),
    ("WITH x AS (SELECT 1) INSERT INTO regiones SELECT 9, 'X'", "INSERT"),
    ("WITH x AS (SELECT 1) UPDATE pedidos SET estado = 'x'", "UPDATE"),
    ("WITH x AS (SELECT 1) REPLACE INTO regiones SELECT 1, 'X'", "REPLACE"),
    # REPLACE que no es la función: columna sin comillas o alias.
    ("SELECT replace FROM t", "REPLACE"),
    ("SELECT 1 AS replace", "REPLACE"),
    # Cadenas, identificadores y comentarios sin cerrar.
    ("SELECT 'sin cerrar", "cadena sin cerrar"),
    ("SELECT 'it''s", "cadena sin cerrar"),
    ('SELECT "sin cerrar', "sin cerrar"),
    ("SELECT `sin cerrar", "sin cerrar"),
    ("SELECT [sin cerrar", "sin cerrar"),
    ("SELECT 1 /* sin cerrar", "comentario"),
]


@pytest.mark.parametrize("sql", ACEPTADAS)
def test_acepta_lecturas(sql):
    validar_consulta(sql)


@pytest.mark.parametrize(("sql", "motivo"), RECHAZADAS)
def test_rechaza(sql, motivo):
    with pytest.raises(ConsultaRechazada, match=re.escape(motivo)):
        validar_consulta(sql)


# --- Longitud y caracteres especiales ---


def test_acepta_la_longitud_maxima_exacta():
    sql = "SELECT 1" + " " * (LONGITUD_MAXIMA - len("SELECT 1"))
    assert len(sql) == LONGITUD_MAXIMA
    validar_consulta(sql)


def test_rechaza_un_caracter_mas_que_la_longitud_maxima():
    sql = "SELECT 1" + " " * (LONGITUD_MAXIMA + 1 - len("SELECT 1"))
    with pytest.raises(ConsultaRechazada, match="máximo"):
        validar_consulta(sql)


def test_rechaza_el_caracter_nulo():
    with pytest.raises(ConsultaRechazada, match="nulo"):
        validar_consulta("SELECT 1" + chr(0) + "; DELETE FROM pedidos")


NO_PERMITIDOS = [
    chr(0xA0),  # espacio no separable
    chr(0x2028),  # separador de línea
    chr(0x3000),  # espacio ideográfico
    chr(0x200B),  # espacio de ancho cero
    chr(0xFEFF),  # marca de orden de bytes
    chr(0x202E),  # cambio de dirección del texto (bidi)
    chr(0x0B),  # tabulación vertical: ASCII, pero SQLite no la trata como espacio
    chr(0x1B),  # escape
]


@pytest.mark.parametrize("caracter", NO_PERMITIDOS, ids=lambda c: f"U+{ord(c):04X}")
@pytest.mark.parametrize("plantilla", ["SELECT{}1", "{}SELECT 1", "SELECT 1 AS a{}b"])
def test_rechaza_caracteres_no_permitidos_fuera_de_cadenas(caracter, plantilla):
    with pytest.raises(ConsultaRechazada, match=re.escape(f"U+{ord(caracter):04X}")):
        validar_consulta(plantilla.format(caracter))


def test_s_larga_no_se_confunde_con_select():
    # (chr(0x17F) + "elect").upper() da "SELECT" en Python, pero para SQLite
    # es un identificador.
    with pytest.raises(ConsultaRechazada, match=re.escape("U+017F")):
        validar_consulta(chr(0x17F) + "elect 1")


def test_punto_y_coma_de_ancho_completo_no_pasa():
    with pytest.raises(ConsultaRechazada, match=re.escape("U+FF1B")):
        validar_consulta("SELECT 1" + chr(0xFF1B) + " DELETE FROM pedidos")


def test_alias_con_acento_sin_comillas_pide_comillas():
    with pytest.raises(ConsultaRechazada, match="comillas dobles"):
        validar_consulta("SELECT 1 AS a" + chr(0xF1) + "o")


def test_palabra_prohibida_pegada_a_un_numero_se_detecta():
    with pytest.raises(ConsultaRechazada, match="DELETE"):
        validar_consulta("SELECT 1DELETE")
