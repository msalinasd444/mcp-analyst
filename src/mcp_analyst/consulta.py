"""El camino completo de una consulta, y los límites del resultado (capa 4).

ejecutar_consulta valida el texto (capa 2), abre una conexión nueva con todas
las capas del motor (1, 3 y los límites de la capa 4), lee las filas de a una
mientras las acota y cierra la conexión siempre, con try/finally. Deja de leer
en cuanto el resultado se corta, así que lee como mucho LIMITE_FILAS + 1
filas, y en memoria solo quedan las filas ya acotadas y la que se está
leyendo. El modelo recibe un resultado legible, con todo lo que se cortó
indicado.

Todo ejecutar_consulta (abrir, ejecutar y cerrar) corre en un solo hilo: una
conexión de sqlite3 no se puede usar desde otro hilo.

ejecutar_consulta deja salir los errores tal como los producen la validación o
SQLite. consultar es la entrada pública: la misma consulta, con los errores
traducidos a mensajes claros (capa 5).
"""

import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from mcp_analyst.conexion import abrir_conexion_segura
from mcp_analyst.errores import MENSAJE_INTERNO, ConsultaFallida, traducir_error
from mcp_analyst.escapado import escapar
from mcp_analyst.validacion import ConsultaRechazada, validar_consulta

logger = logging.getLogger(__name__)

LIMITE_FILAS = 200
LIMITE_COLUMNAS = 50
LIMITE_CARACTERES_POR_CELDA = 500
LIMITE_CARACTERES_TOTAL = 50_000

Valor = int | float | str | None


@dataclass(frozen=True)
class Resultado:
    """Lo que devuelve una consulta, ya acotado.

    corte_de_filas dice por qué faltan filas: "filas" si la consulta tenía más
    de LIMITE_FILAS, "caracteres" si la fila siguiente pasaba de
    LIMITE_CARACTERES_TOTAL, o None si están todas. Los nombres de columna y
    las celdas de texto llegan escapados (capa 6) y cortados a
    LIMITE_CARACTERES_POR_CELDA; sus posiciones quedan en nombres_truncados
    (columna) y celdas_truncadas (fila, columna).
    """

    columnas: tuple[str, ...]
    filas: tuple[tuple[Valor, ...], ...]
    corte_de_filas: Literal["filas", "caracteres"] | None
    columnas_omitidas: int
    nombres_truncados: tuple[int, ...]
    celdas_truncadas: tuple[tuple[int, int], ...]


def consultar(ruta: Path, sql: str) -> Resultado:
    """Ejecuta una consulta de lectura. Solo lanza ConsultaFallida.

    El mensaje de ConsultaFallida es para el modelo: claro, sin rutas
    internas ni trazas. El mensaje de SQLite, que puede traer datos de la
    base, va aparte, en detalle_sqlite. El resto (la ruta de la base, el
    error original y la traza) va al registro, que sale por stderr: en stdio,
    stdout es el canal del protocolo.
    """
    try:
        return ejecutar_consulta(ruta, sql)
    except ConsultaRechazada as error:
        # Los mensajes del validador son nuestros: claros y sin datos.
        logger.info("Consulta rechazada por la validación: %s", error)
        raise ConsultaFallida(str(error)) from None
    except (sqlite3.Error, MemoryError) as error:
        logger.warning("La consulta falló en SQLite (base: %s): %r", ruta, error)
        raise traducir_error(error) from None
    except Exception:
        logger.exception("Error inesperado en una consulta (base: %s)", ruta)
        raise ConsultaFallida(MENSAJE_INTERNO) from None


def ejecutar_consulta(ruta: Path, sql: str) -> Resultado:
    """Valida y ejecuta una consulta de lectura, y devuelve el resultado acotado."""
    validar_consulta(sql)
    conexion = abrir_conexion_segura(ruta)
    try:
        cursor = conexion.execute(sql)
        nombres = [descripcion[0] for descripcion in cursor.description]
        # El cursor se recorre de a una fila, y _acotar deja de pedir filas
        # al cortar: una consulta con infinitas filas también termina.
        return _acotar(nombres, cursor)
    finally:
        conexion.close()


def _acotar(nombres: list[str], filas: Iterable[tuple]) -> Resultado:
    """Aplica los límites de columnas, celdas, filas y caracteres en total.

    Recorre las filas de a una y deja de pedirlas en cuanto corta: no guarda
    ninguna fila sin acotar. Lee como mucho LIMITE_FILAS + 1: la de más dice
    que había más.

    El total suma los nombres de columna y el texto de cada celda. El
    encabezado ocupa como mucho 50 columnas de 500 caracteres (25.000), y una
    fila lo mismo: si la consulta tiene filas, la primera siempre se muestra.
    """
    columnas: list[str] = []
    nombres_truncados: list[int] = []
    for j, nombre in enumerate(nombres[:LIMITE_COLUMNAS]):
        nombre, cortado = _acotar_celda(nombre)
        columnas.append(nombre)
        if cortado:
            nombres_truncados.append(j)
    usados = sum(len(nombre) for nombre in columnas)

    filas_acotadas: list[tuple[Valor, ...]] = []
    celdas_truncadas: list[tuple[int, int]] = []
    corte: Literal["filas", "caracteres"] | None = None
    for i, fila in enumerate(filas):
        if i == LIMITE_FILAS:
            corte = "filas"
            break
        valores: list[Valor] = []
        cortadas: list[tuple[int, int]] = []
        for j, valor in enumerate(fila[:LIMITE_COLUMNAS]):
            valor, cortado = _acotar_celda(valor)
            valores.append(valor)
            if cortado:
                cortadas.append((i, j))
        largo = sum(_largo(valor) for valor in valores)
        if usados + largo > LIMITE_CARACTERES_TOTAL:
            corte = "caracteres"
            break
        usados += largo
        filas_acotadas.append(tuple(valores))
        celdas_truncadas.extend(cortadas)

    return Resultado(
        columnas=tuple(columnas),
        filas=tuple(filas_acotadas),
        corte_de_filas=corte,
        columnas_omitidas=max(0, len(nombres) - LIMITE_COLUMNAS),
        nombres_truncados=tuple(nombres_truncados),
        celdas_truncadas=tuple(celdas_truncadas),
    )


def _acotar_celda(valor: Valor | bytes) -> tuple[Valor, bool]:
    """Escapa y corta un texto a LIMITE_CARACTERES_POR_CELDA, y describe un BLOB.

    El texto se escapa antes de cortarlo (capa 6): el límite se mide sobre lo
    que el modelo va a ver, y un texto lleno de caracteres invisibles no puede
    multiplicar su tamaño al escaparse. Un BLOB llega como "<BLOB de N
    bytes>", sin su contenido: si el modelo lo necesita, puede pedir
    hex(columna), que llega como texto y se corta como cualquier otra celda.
    Devuelve el valor y si se cortó.
    """
    if isinstance(valor, bytes):
        return f"<BLOB de {len(valor)} bytes>", False
    if isinstance(valor, str):
        return escapar(valor, LIMITE_CARACTERES_POR_CELDA)
    return valor, False


def _largo(valor: Valor) -> int:
    """Lo que ocupa una celda en el total: el largo de su texto; NULL, 4."""
    return 4 if valor is None else len(str(valor))
