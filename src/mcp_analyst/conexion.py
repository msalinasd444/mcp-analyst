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

Capa 4: límites del motor. Ningún valor puede pasar de 1 MB, SQLite no puede
usar más de 100 MB de memoria, y todo lo que se ejecute en la conexión tiene
un plazo de 2 s, que cubre también la lectura de las filas. Los límites del
resultado (filas, columnas y caracteres) están en consulta.py.

El límite de memoria es un PRAGMA, así que se aplica antes del autorizador,
que lo negaría. Vale para todo el proceso, no solo para esta conexión.
"""

import sqlite3
import time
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

# Capa 4: plazo de cada conexión, tamaño máximo de un valor y memoria de SQLite.
PLAZO_SEGUNDOS = 2.0
LIMITE_BYTES_POR_VALOR = 1_000_000
LIMITE_MEMORIA_BYTES = 100_000_000
# Cada cuántas instrucciones de la máquina virtual de SQLite se mira el reloj.
INSTRUCCIONES_ENTRE_CONTROLES = 1_000


def abrir_conexion_segura(ruta: Path) -> sqlite3.Connection:
    """Abre la base con todas las capas de seguridad del motor."""
    conexion = _abrir_solo_lectura(ruta)
    try:
        # Antes del autorizador: negaría el PRAGMA hard_heap_limit.
        _limitar_memoria(conexion, LIMITE_MEMORIA_BYTES)
        # Después de la capa 1: el autorizador negaría el PRAGMA query_only
        # que aplica _bloquear_escrituras.
        _instalar_autorizador(conexion)
        # Al final: el plazo empieza a correr justo antes de devolverla.
        _aplicar_limites(conexion, PLAZO_SEGUNDOS)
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


def _limitar_memoria(conexion: sqlite3.Connection, limite_bytes: int) -> None:
    """Capa 4: memoria máxima que puede usar SQLite.

    Si una sentencia necesita más, falla con MemoryError de Python, que no es
    un sqlite3.Error; la conexión sigue sirviendo.

    PRAGMA hard_heap_limit vale para todo el proceso, no solo para esta
    conexión: las conexiones que se abran después ya lo tienen. Y un PRAGMA
    solo puede bajarlo: subirlo, ponerlo en 0 o en un número negativo no lo
    cambia. Por eso los tests que usan un límite más chico corren en otro
    proceso.

    El límite cubre la memoria de SQLite, no la de Python. Pero las celdas de
    una fila conviven en la memoria de SQLite, así que también acota la copia
    en Python de una fila, y consulta.py lee las filas de a una.
    """
    conexion.execute(f"PRAGMA hard_heap_limit = {int(limite_bytes)}")


def _aplicar_limites(conexion: sqlite3.Connection, plazo_segundos: float) -> None:
    """Capa 4: tamaño máximo de cada valor y plazo para toda la conexión.

    Un valor de más de LIMITE_BYTES_POR_VALOR falla con "string or blob too
    big". SQLite llama al progress handler cada INSTRUCCIONES_ENTRE_CONTROLES
    instrucciones; cuando vence el plazo devuelve True y SQLite interrumpe la
    sentencia con "interrupted".

    El plazo es absoluto: cuenta desde ahora, vale para todas las sentencias
    de la conexión y cubre también la lectura de las filas. Por eso cada
    consulta usa una conexión nueva. Una sentencia de menos instrucciones que
    INSTRUCCIONES_ENTRE_CONTROLES (como SELECT 1) termina aunque el plazo haya
    vencido, porque es instantánea.

    El plazo es un parámetro para que los tests usen uno corto;
    abrir_conexion_segura siempre pasa PLAZO_SEGUNDOS.
    """
    conexion.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, LIMITE_BYTES_POR_VALOR)
    vence = time.monotonic() + plazo_segundos

    def plazo_vencido() -> bool:
        return time.monotonic() > vence

    conexion.set_progress_handler(plazo_vencido, INSTRUCCIONES_ENTRE_CONTROLES)
