"""Tests de la capa 4: límites de tiempo, de tamaño y del resultado.

Los límites del motor se prueban solos, con _aplicar_limites sobre una
conexión en memoria y un plazo corto. El camino completo se prueba con
ejecutar_consulta sobre la base de ejemplo, y los límites del resultado con
_acotar, que no necesita base.

Si faltara el plazo, una consulta infinita colgaría la suite. Por eso los
tests que las usan tienen una red de seguridad: un temporizador que llama a
interrupt() desde otro hilo. Con el plazo puesto nunca llega a actuar; sin él,
la consulta se interrumpe más tarde y el test falla por tiempo.

Los tests del límite de memoria con un valor más chico corren en otro proceso:
el límite vale para todo el proceso y no se puede volver a subir.
"""

import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
import tracemalloc
from contextlib import closing, contextmanager, suppress

import pytest

from mcp_analyst import conexion as modulo_conexion
from mcp_analyst import consulta
from mcp_analyst.conexion import _aplicar_limites, abrir_conexion_segura
from mcp_analyst.consulta import _acotar, ejecutar_consulta
from mcp_analyst.validacion import ConsultaRechazada

PLAZO_DE_PRUEBA = 0.2
RED_DE_SEGURIDAD_SEGUNDOS = 6

INFINITA = "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) "
CONTAR_INFINITO = INFINITA + "SELECT count(*) FROM r"
# Unas 100.000 instrucciones: dispara el progress handler, pero tarda milésimas.
SUMAR_10000 = (
    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 10000) "
    "SELECT sum(n) FROM r"
)


def _interrumpir(conexion: sqlite3.Connection) -> None:
    with suppress(sqlite3.ProgrammingError):  # la conexión ya se cerró
        conexion.interrupt()


@contextmanager
def red_de_seguridad(conexion: sqlite3.Connection):
    temporizador = threading.Timer(RED_DE_SEGURIDAD_SEGUNDOS, _interrumpir, [conexion])
    temporizador.start()
    try:
        yield
    finally:
        temporizador.cancel()


@pytest.fixture
def con_limites():
    """Una conexión en memoria con solo la capa 4, y un plazo corto."""
    conexion = sqlite3.connect(":memory:")
    _aplicar_limites(conexion, PLAZO_DE_PRUEBA)
    with red_de_seguridad(conexion):
        yield conexion
    conexion.close()


@pytest.fixture
def conexiones(monkeypatch):
    """Las conexiones que abre ejecutar_consulta, cada una con su red de seguridad.

    Envuelve la abrir_conexion_segura real: la conexión es la misma que en
    producción, y el test puede ver después si quedó cerrada.
    """
    abiertas: list[sqlite3.Connection] = []
    temporizadores: list[threading.Timer] = []

    def abrir_y_vigilar(ruta):
        conexion = abrir_conexion_segura(ruta)
        temporizador = threading.Timer(
            RED_DE_SEGURIDAD_SEGUNDOS, _interrumpir, [conexion]
        )
        temporizador.start()
        abiertas.append(conexion)
        temporizadores.append(temporizador)
        return conexion

    monkeypatch.setattr(consulta, "abrir_conexion_segura", abrir_y_vigilar)
    yield abiertas
    for temporizador in temporizadores:
        temporizador.cancel()


def esta_cerrada(conexion: sqlite3.Connection) -> bool:
    try:
        conexion.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return True
    return False


def en_otro_proceso(codigo: str) -> list[str]:
    """Corre código Python en un proceso nuevo y devuelve las líneas que imprime.

    hard_heap_limit vale para todo el proceso y un PRAGMA solo puede bajarlo:
    un límite chico puesto en el proceso de pytest quedaría puesto para todos
    los tests que vienen después.
    """
    salida = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(codigo)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return salida.stdout.splitlines()


# --- Límites del motor: _aplicar_limites sola --------------------------------


def test_el_plazo_corta_una_consulta_infinita(con_limites):
    inicio = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        con_limites.execute(CONTAR_INFINITO).fetchall()
    assert time.monotonic() - inicio < 1


def test_el_plazo_cubre_tambien_la_lectura_de_filas(con_limites):
    # La primera fila sale enseguida y execute vuelve; la segunda no llega
    # nunca. El plazo tiene que cortar mientras se leen las filas.
    cursor = con_limites.execute(INFINITA + "SELECT n FROM r WHERE n = 1 OR n < 0")
    inicio = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        cursor.fetchmany(2)
    assert time.monotonic() - inicio < 1


def test_el_plazo_cuenta_desde_que_se_abre_la_conexion(con_limites):
    assert con_limites.execute(SUMAR_10000).fetchone() == (50005000,)
    time.sleep(PLAZO_DE_PRUEBA + 0.1)
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        con_limites.execute(SUMAR_10000).fetchone()


def test_un_valor_de_1_mb_se_permite(con_limites):
    sql = "SELECT length(randomblob(1000000))"
    assert con_limites.execute(sql).fetchone() == (1_000_000,)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT randomblob(1000001)",
        "SELECT zeroblob(1000001)",
        "SELECT printf('%.*c', 600000, 'x') || printf('%.*c', 600000, 'y')",
        "SELECT replace(printf('%.*c', 1000, 'x'), 'x', printf('%.*c', 1001, 'y'))",
        "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r "
        "WHERE n < 200000) SELECT group_concat('xxxxxx', '') FROM r",
    ],
)
def test_un_valor_de_mas_de_1_mb_se_rechaza(con_limites, sql):
    with pytest.raises(sqlite3.DataError, match="string or blob too big"):
        con_limites.execute(sql).fetchall()


def test_abrir_conexion_segura_aplica_el_limite_de_tamano(copia):
    with closing(abrir_conexion_segura(copia)) as conexion:
        assert conexion.getlimit(sqlite3.SQLITE_LIMIT_LENGTH) == 1_000_000


def test_el_limite_de_memoria_corta_una_fila_demasiado_grande():
    # Las 30 celdas de 1 MB de una fila conviven en la memoria de SQLite: con
    # un límite de 20 MB, la fila no se puede armar.
    salida = en_otro_proceso("""
        import sqlite3
        from mcp_analyst.conexion import _limitar_memoria

        conexion = sqlite3.connect(":memory:")
        _limitar_memoria(conexion, 20_000_000)
        try:
            conexion.execute("SELECT " + ", ".join(["randomblob(1000000)"] * 30))
            print("terminó")
        except Exception as error:
            print(type(error).__name__)
        print(conexion.execute("SELECT 1").fetchone())
    """)
    # MemoryError de Python, no un sqlite3.Error; la conexión sigue sirviendo.
    assert salida == ["MemoryError", "(1,)"]


def test_el_limite_de_memoria_vale_para_todo_el_proceso_y_solo_baja():
    salida = en_otro_proceso("""
        import sqlite3
        from mcp_analyst.conexion import _limitar_memoria

        _limitar_memoria(sqlite3.connect(":memory:"), 20_000_000)
        otra = sqlite3.connect(":memory:")
        print(otra.execute("PRAGMA hard_heap_limit").fetchone()[0])
        _limitar_memoria(otra, 100_000_000)
        print(otra.execute("PRAGMA hard_heap_limit").fetchone()[0])
    """)
    assert salida == ["20000000", "20000000"]


def test_abrir_conexion_segura_limita_la_memoria(copia):
    with closing(abrir_conexion_segura(copia)) as conexion:
        # El autorizador niega leer el PRAGMA en la conexión segura.
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            conexion.execute("PRAGMA hard_heap_limit")
    # El límite vale para todo el proceso: se lee desde otra conexión.
    with closing(sqlite3.connect(":memory:")) as otra:
        assert otra.execute("PRAGMA hard_heap_limit").fetchone() == (100_000_000,)


# --- El camino completo: ejecutar_consulta -----------------------------------


def test_ejecutar_consulta_corta_a_los_2_segundos(ruta_base, conexiones):
    inicio = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        ejecutar_consulta(ruta_base, CONTAR_INFINITO)
    assert 1.9 < time.monotonic() - inicio < 4


def test_una_consulta_de_infinitas_filas_devuelve_las_primeras_200(
    ruta_base, conexiones
):
    resultado = ejecutar_consulta(ruta_base, INFINITA + "SELECT n FROM r")
    assert resultado.filas == tuple((n,) for n in range(1, 201))
    assert resultado.corte_de_filas == "filas"


def test_ejecutar_consulta_lee_las_filas_de_a_una(ruta_base, conexiones):
    # 201 filas con un BLOB de 1 MB cada una: si se guardaran todas antes de
    # acotarlas, serían 201 MB en la memoria de Python.
    sql = INFINITA + "SELECT zeroblob(1000000) FROM r"
    tracemalloc.start()
    try:
        resultado = ejecutar_consulta(ruta_base, sql)
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert resultado.filas[0] == ("<BLOB de 1000000 bytes>",)
    assert resultado.corte_de_filas == "filas"
    assert pico < 20_000_000


def test_exactamente_200_filas_no_se_cortan(ruta_base, conexiones):
    sql = "SELECT id FROM pedidos ORDER BY id LIMIT 200"
    resultado = ejecutar_consulta(ruta_base, sql)
    assert len(resultado.filas) == 200
    assert resultado.corte_de_filas is None


@pytest.mark.parametrize(
    "sql, falla",
    [
        ("SELECT count(*) FROM pedidos", False),
        ("SELECT randomblob(1000001)", True),
    ],
)
def test_la_conexion_se_cierra_siempre(ruta_base, conexiones, sql, falla):
    if falla:
        with pytest.raises(sqlite3.DataError):
            ejecutar_consulta(ruta_base, sql)
    else:
        ejecutar_consulta(ruta_base, sql)
    assert len(conexiones) == 1
    assert esta_cerrada(conexiones[0])


def test_cada_consulta_tiene_su_propio_plazo(ruta_base, conexiones, monkeypatch):
    monkeypatch.setattr(modulo_conexion, "PLAZO_SEGUNDOS", PLAZO_DE_PRUEBA)
    ejecutar_consulta(ruta_base, "SELECT 1")
    time.sleep(PLAZO_DE_PRUEBA + 0.1)
    # El plazo de la primera conexión ya venció; la segunda tiene uno nuevo.
    assert ejecutar_consulta(ruta_base, SUMAR_10000).filas == ((50005000,),)


def test_ejecutar_consulta_valida_el_texto_antes_de_abrir_la_base(
    ruta_base, conexiones
):
    # El autorizador deja pasar esta sentencia: solo la rechaza la capa 2.
    with pytest.raises(ConsultaRechazada):
        ejecutar_consulta(ruta_base, "PRAGMA table_info(pedidos)")
    assert conexiones == []


def test_ejecutar_consulta_devuelve_nombres_y_tipos(ruta_base, conexiones):
    sql = "SELECT 1 AS entero, 1.5 AS decimal, NULL AS nulo, 'a' AS texto"
    resultado = ejecutar_consulta(ruta_base, sql)
    assert resultado.columnas == ("entero", "decimal", "nulo", "texto")
    assert resultado.filas == ((1, 1.5, None, "a"),)
    assert resultado.corte_de_filas is None


# --- Límites del resultado: _acotar sola -------------------------------------


def test_mas_de_50_columnas_se_omiten():
    nombres = [f"c{j}" for j in range(51)]
    resultado = _acotar(nombres, [tuple(range(51))])
    assert resultado.columnas == tuple(nombres[:50])
    assert resultado.filas == (tuple(range(50)),)
    assert resultado.columnas_omitidas == 1


def test_50_columnas_no_se_omiten():
    nombres = [f"c{j}" for j in range(50)]
    resultado = _acotar(nombres, [tuple(range(50))])
    assert len(resultado.columnas) == 50
    assert resultado.columnas_omitidas == 0


def test_las_celdas_de_mas_de_500_caracteres_se_cortan_e_indican():
    filas = [("a" * 500, "b" * 501), ("c" * 501, None)]
    resultado = _acotar(["x", "y"], filas)
    assert resultado.filas == (("a" * 500, "b" * 500), ("c" * 500, None))
    assert resultado.celdas_truncadas == ((0, 1), (1, 0))


def test_los_nombres_de_columna_largos_se_cortan_e_indican():
    # Un nombre puede ser más largo que la consulta: SELECT * repite los de
    # cada tabla del FROM.
    resultado = _acotar(["a" * 501, "b"], [(1, 2)])
    assert resultado.columnas == ("a" * 500, "b")
    assert resultado.nombres_truncados == (0,)


def test_el_total_de_caracteres_corta_filas():
    # 1 carácter del nombre + 99 filas de 500 = 49.501; la fila 100 llegaría
    # a 50.001.
    filas = [("x" * 500,)] * 150
    resultado = _acotar(["c"], filas)
    assert len(resultado.filas) == 99
    assert resultado.corte_de_filas == "caracteres"


def test_la_primera_fila_siempre_cabe():
    nombres = [f"{j:02d}" + "n" * 498 for j in range(50)]
    fila = tuple("v" * 600 for _ in range(50))
    resultado = _acotar(nombres, [fila, fila])
    assert len(resultado.filas) == 1
    assert resultado.corte_de_filas == "caracteres"


def test_un_blob_se_describe_por_su_tamano():
    resultado = _acotar(["datos"], [(bytes(range(10)),)])
    assert resultado.filas == (("<BLOB de 10 bytes>",),)


def test_sin_cortes_no_se_indica_nada():
    resultado = _acotar(["a", "b"], [(1, "x"), (2, None)])
    assert resultado.filas == ((1, "x"), (2, None))
    assert resultado.corte_de_filas is None
    assert resultado.columnas_omitidas == 0
    assert resultado.nombres_truncados == ()
    assert resultado.celdas_truncadas == ()
