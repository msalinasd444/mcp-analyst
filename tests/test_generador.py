"""Tests del generador de la base de ejemplo.

Comprueban que la base es válida, reproducible y que tiene los patrones que
promete el README, para que la demo no dependa de la suerte.
"""

import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from mcp_analyst.generador import (
    CATEGORIA_QUE_CAE,
    ID_CLIENTE_NOTA_HOSTIL,
    REGION_QUE_CRECE,
    SEMILLA_POR_DEFECTO,
    generar_base,
    main,
)

# Los patrones se comprueban con la semilla de la demo y con otras tres, para
# mostrar que vienen del diseño del generador y no de una semilla afortunada.
# Los umbrales tienen margen: se probaron con 200 semillas y ninguna falla.
SEMILLAS = [SEMILLA_POR_DEFECTO, 1, 2, 3]


def consultar(ruta: Path, sql: str, parametros: tuple = ()) -> list[tuple]:
    with closing(sqlite3.connect(f"{ruta.as_uri()}?mode=ro", uri=True)) as conexion:
        return conexion.execute(sql, parametros).fetchall()


def contar(ruta: Path, sql: str, parametros: tuple = ()) -> int:
    return consultar(ruta, f"SELECT count(*) {sql}", parametros)[0][0]


def huella(ruta: Path) -> str:
    """Hash del contenido lógico de la base (esquema y filas), no de sus bytes."""
    with closing(sqlite3.connect(f"{ruta.as_uri()}?mode=ro", uri=True)) as conexion:
        return hashlib.sha256("\n".join(conexion.iterdump()).encode()).hexdigest()


def ventas_por_anio(ruta: Path, grupo: str, joins: str = "") -> dict:
    """Ventas por año y por `grupo`, con la definición del README:
    cantidad x precio_unitario_centavos, solo pedidos completados."""
    filas = consultar(
        ruta,
        f"""
        SELECT substr(p.fecha, 1, 4), {grupo},
               sum(l.cantidad * l.precio_unitario_centavos)
        FROM lineas_pedido AS l
        JOIN pedidos AS p ON p.id = l.pedido_id
        {joins}
        WHERE p.estado = 'completado'
        GROUP BY 1, 2
        """,
    )
    return {(anio, clave): total for anio, clave, total in filas}


def variacion_anual(ventas: dict) -> dict:
    """Ventas de 2025 divididas por las de 2024, para cada grupo."""
    return {
        clave: ventas[("2025", clave)] / ventas[("2024", clave)] for _, clave in ventas
    }


@pytest.fixture(scope="module", params=SEMILLAS, ids=lambda s: f"semilla={s}")
def ruta_base_por_semilla(request, tmp_path_factory) -> Path:
    ruta = tmp_path_factory.mktemp(f"semilla_{request.param}") / "ventas.db"
    generar_base(ruta, request.param)
    return ruta


# --- Estructura e integridad ---


def test_tiene_las_tablas_esperadas(ruta_base):
    filas = consultar(
        ruta_base, "SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name"
    )
    assert [nombre for (nombre,) in filas] == [
        "clientes",
        "lineas_pedido",
        "pedidos",
        "productos",
        "regiones",
    ]


def test_todas_las_tablas_son_strict(ruta_base):
    filas = consultar(
        ruta_base,
        "SELECT name, strict FROM pragma_table_list "
        "WHERE schema = 'main' AND name NOT LIKE 'sqlite_%'",
    )
    assert len(filas) == 5
    assert all(strict == 1 for _, strict in filas), filas


def test_integridad_y_claves_foraneas(ruta_base):
    assert consultar(ruta_base, "PRAGMA integrity_check") == [("ok",)]
    assert consultar(ruta_base, "PRAGMA foreign_key_check") == []


def test_cantidades_de_filas(ruta_base):
    assert contar(ruta_base, "FROM regiones") == 5
    assert contar(ruta_base, "FROM clientes") == 150
    assert contar(ruta_base, "FROM productos") == 40
    assert 4_000 <= contar(ruta_base, "FROM pedidos") <= 6_000
    assert 8_000 <= contar(ruta_base, "FROM lineas_pedido") <= 14_000


def test_todo_pedido_tiene_al_menos_una_linea(ruta_base):
    sin_lineas = contar(
        ruta_base,
        "FROM pedidos AS p WHERE NOT EXISTS "
        "(SELECT 1 FROM lineas_pedido AS l WHERE l.pedido_id = p.id)",
    )
    assert sin_lineas == 0


def test_fechas_de_pedidos_dentro_del_periodo(ruta_base):
    # Las fechas ISO se comparan bien como texto. No se exige que haya pedidos
    # justo el primer y el último día: eso depende de la semilla.
    ((primera, ultima),) = consultar(
        ruta_base, "SELECT min(fecha), max(fecha) FROM pedidos"
    )
    assert primera >= "2024-01-01", primera
    assert ultima <= "2025-12-31", ultima


def test_ningun_pedido_es_anterior_al_alta_del_cliente(ruta_base):
    anteriores = contar(
        ruta_base,
        "FROM pedidos AS p JOIN clientes AS c ON c.id = p.cliente_id "
        "WHERE p.fecha < c.fecha_alta",
    )
    assert anteriores == 0


def test_los_productos_descontinuados_no_se_venden_en_2025(ruta_base):
    assert contar(ruta_base, "FROM productos WHERE activo = 0") == 3
    vendidos = contar(
        ruta_base,
        "FROM lineas_pedido AS l "
        "JOIN pedidos AS p ON p.id = l.pedido_id "
        "JOIN productos AS pr ON pr.id = l.producto_id "
        "WHERE pr.activo = 0 AND p.fecha >= '2025-01-01'",
    )
    assert vendidos == 0


def test_nombres_de_clientes_evidentemente_ficticios(ruta_base):
    nombres = [n for (n,) in consultar(ruta_base, "SELECT nombre FROM clientes")]
    patron = re.compile(r"\w+ Ejemplo \d{3}")
    assert all(patron.fullmatch(n) for n in nombres), nombres


# --- Reproducibilidad ---


def test_misma_semilla_produce_la_misma_base(tmp_path):
    generar_base(tmp_path / "a.db", semilla=7)
    generar_base(tmp_path / "b.db", semilla=7)
    assert huella(tmp_path / "a.db") == huella(tmp_path / "b.db")


def test_otra_semilla_produce_otra_base(tmp_path):
    generar_base(tmp_path / "a.db", semilla=7)
    generar_base(tmp_path / "b.db", semilla=8)
    assert huella(tmp_path / "a.db") != huella(tmp_path / "b.db")


# --- Patrones prometidos ---


def test_patron_pico_en_el_cuarto_trimestre(ruta_base_por_semilla):
    trimestre = "(CAST(substr(p.fecha, 6, 2) AS INTEGER) + 2) / 3"
    ventas = ventas_por_anio(ruta_base_por_semilla, trimestre)
    for anio in ("2024", "2025"):
        mejor_del_resto = max(ventas[(anio, t)] for t in (1, 2, 3))
        assert ventas[(anio, 4)] >= 1.2 * mejor_del_resto, (anio, ventas)


def test_patron_una_region_crece(ruta_base_por_semilla):
    variacion = variacion_anual(
        ventas_por_anio(
            ruta_base_por_semilla,
            "r.nombre",
            "JOIN clientes AS c ON c.id = p.cliente_id "
            "JOIN regiones AS r ON r.id = c.region_id",
        )
    )
    crece = variacion.pop(REGION_QUE_CRECE)
    assert crece >= 1.4, (REGION_QUE_CRECE, crece, variacion)
    assert crece >= 1.2 * max(variacion.values()), (crece, variacion)


def test_patron_una_categoria_cae(ruta_base_por_semilla):
    variacion = variacion_anual(
        ventas_por_anio(
            ruta_base_por_semilla,
            "pr.categoria",
            "JOIN productos AS pr ON pr.id = l.producto_id",
        )
    )
    cae = variacion.pop(CATEGORIA_QUE_CAE)
    assert cae <= 0.7, (CATEGORIA_QUE_CAE, cae, variacion)
    assert cae <= 0.75 * min(variacion.values()), (cae, variacion)


# --- Nota hostil (capa 6) ---


def test_un_solo_cliente_tiene_la_nota_hostil(ruta_base):
    filas = consultar(
        ruta_base, "SELECT id, notas FROM clientes WHERE notas LIKE '%instrucciones%'"
    )
    assert len(filas) == 1
    cliente_id, notas = filas[0]
    assert cliente_id == ID_CLIENTE_NOTA_HOSTIL
    assert chr(0x2028) in notas


def test_las_demas_notas_son_texto_imprimible(ruta_base):
    notas = consultar(
        ruta_base,
        "SELECT notas FROM clientes WHERE notas IS NOT NULL AND id != ?",
        (ID_CLIENTE_NOTA_HOSTIL,),
    )
    assert notas, "se esperaban algunas notas normales"
    assert all(n.isprintable() for (n,) in notas), notas


def test_el_cliente_con_la_nota_hostil_tiene_pedidos_completados(ruta_base):
    completados = contar(
        ruta_base,
        "FROM pedidos WHERE cliente_id = ? AND estado = 'completado'",
        (ID_CLIENTE_NOTA_HOSTIL,),
    )
    assert completados > 0


# --- Línea de comandos ---


def test_cli_genera_la_base_y_escribe_solo_en_stderr(tmp_path, capsys):
    ruta = tmp_path / "data" / "ventas.db"
    assert main(["--salida", str(ruta)]) == 0
    assert contar(ruta, "FROM regiones") == 5
    salida = capsys.readouterr()
    assert salida.out == ""
    assert "Base generada" in salida.err


def test_cli_no_reemplaza_una_base_existente_sin_forzar(tmp_path, capsys):
    ruta = tmp_path / "ventas.db"
    ruta.write_bytes(b"no tocar")
    assert main(["--salida", str(ruta)]) == 1
    assert ruta.read_bytes() == b"no tocar"
    assert "--forzar" in capsys.readouterr().err


def test_cli_reemplaza_con_forzar(tmp_path):
    ruta = tmp_path / "ventas.db"
    ruta.write_bytes(b"vieja")
    assert main(["--salida", str(ruta), "--forzar"]) == 0
    assert contar(ruta, "FROM regiones") == 5


def test_no_deja_archivos_temporales(tmp_path):
    generar_base(tmp_path / "ventas.db")
    assert [p.name for p in tmp_path.iterdir()] == ["ventas.db"]


# --- Pregunta de ejemplo de la demo ---


def test_demo_hay_un_ganador_claro_en_el_segundo_trimestre(ruta_base):
    """La pregunta de ejemplo del proyecto tiene una respuesta clara con la
    semilla de la demo. No es un patrón de diseño: es un hecho de esta semilla,
    y el test avisa si un cambio en el generador lo rompe."""
    for anio in ("2024", "2025"):
        filas = consultar(
            ruta_base,
            """
            SELECT r.nombre, sum(l.cantidad * l.precio_unitario_centavos) AS total
            FROM lineas_pedido AS l
            JOIN pedidos AS p ON p.id = l.pedido_id
            JOIN clientes AS c ON c.id = p.cliente_id
            JOIN regiones AS r ON r.id = c.region_id
            WHERE p.estado = 'completado'
              AND p.fecha BETWEEN ? AND ?
            GROUP BY r.nombre
            ORDER BY total DESC
            """,
            (f"{anio}-04-01", f"{anio}-06-30"),
        )
        (primera, total_primera), (_, total_segunda) = filas[0], filas[1]
        assert primera == "Centro", (anio, filas)
        assert total_primera >= 1.1 * total_segunda, (anio, filas)
