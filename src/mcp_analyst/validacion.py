"""Capa 2: validación del texto del SQL.

Acepta una sola sentencia, y de lectura: SELECT o WITH ... SELECT. No es la
única defensa: la conexión de solo lectura (capa 1) y el autorizador del motor
(capa 3) bloquean lo que se escape de acá.

Para no confundirse con lo que hay dentro de cadenas, identificadores entre
comillas o comentarios, el texto se separa primero en tokens. Donde SQLite es
permisivo, esta capa es más estricta y rechaza:

- Fuera de cadenas, identificadores entre comillas y comentarios solo se
  aceptan caracteres ASCII imprimibles y los cinco espacios de SQLite. Así no
  hay homoglifos, caracteres invisibles ni espacios Unicode que hagan ver al
  validador algo distinto de lo que ve el motor.
- Un comentario /* sin cerrar se rechaza (SQLite lo acepta).
"""

from dataclasses import dataclass
from enum import Enum

LONGITUD_MAXIMA = 10_000

PRIMERAS_PALABRAS_PERMITIDAS = frozenset({"SELECT", "WITH"})

# No pueden aparecer fuera de cadenas, identificadores entre comillas o
# comentarios. END no está porque aparece en CASE ... END; un END al principio
# ya lo rechaza la regla de la primera palabra. REPLACE se permite solo como la
# función replace(...).
PALABRAS_PROHIBIDAS = frozenset(
    {
        "ALTER", "ANALYZE", "ATTACH", "BEGIN", "COMMIT", "CREATE", "DELETE",
        "DETACH", "DROP", "EXPLAIN", "INSERT", "PRAGMA", "REINDEX", "RELEASE",
        "REPLACE", "ROLLBACK", "SAVEPOINT", "TRANSACTION", "UPDATE", "VACUUM",
    }
)  # fmt: skip

# Los únicos caracteres que SQLite trata como espacio entre tokens.
ESPACIOS = frozenset(" \t\n\f\r")


class ConsultaRechazada(Exception):
    """La consulta no pasó la validación. El mensaje se puede mostrar al modelo."""


class Tipo(Enum):
    PALABRA = "palabra"  # palabra clave o identificador sin comillas
    CADENA = "cadena"
    IDENTIFICADOR_CITADO = "identificador entre comillas"
    NUMERO = "número"
    SIMBOLO = "símbolo"


@dataclass(frozen=True)
class Token:
    tipo: Tipo
    texto: str


def validar_consulta(sql: str) -> None:
    """Lanza ConsultaRechazada si `sql` no es una sola sentencia de lectura."""
    if len(sql) > LONGITUD_MAXIMA:
        raise ConsultaRechazada(
            f"La consulta supera el máximo de {LONGITUD_MAXIMA} caracteres."
        )
    if "\x00" in sql:
        raise ConsultaRechazada("La consulta contiene un carácter nulo.")

    tokens = _sin_punto_y_coma_final(_tokenizar(sql))
    if not tokens:
        raise ConsultaRechazada("La consulta está vacía.")
    if any(_es_simbolo(t, ";") for t in tokens):
        raise ConsultaRechazada(
            "Solo se permite una sentencia: el punto y coma solo puede ir al final."
        )
    if _palabra_clave(tokens[0]) not in PRIMERAS_PALABRAS_PERMITIDAS:
        raise ConsultaRechazada(
            "Solo se permiten consultas de lectura: "
            "la consulta tiene que empezar con SELECT o WITH."
        )
    for actual, siguiente in zip(tokens, [*tokens[1:], None], strict=True):
        palabra = _palabra_clave(actual)
        if palabra not in PALABRAS_PROHIBIDAS:
            continue
        if palabra == "REPLACE" and siguiente and _es_simbolo(siguiente, "("):
            continue  # la función replace(...), que es de lectura
        raise ConsultaRechazada(
            f"Solo se permiten consultas de lectura: no se permite {palabra}."
        )


def _sin_punto_y_coma_final(tokens: list[Token]) -> list[Token]:
    if tokens and _es_simbolo(tokens[-1], ";"):
        return tokens[:-1]
    return tokens


def _es_simbolo(token: Token, texto: str) -> bool:
    return token.tipo is Tipo.SIMBOLO and token.texto == texto


def _palabra_clave(token: Token) -> str | None:
    """La palabra en mayúsculas, o None si el token no es una palabra."""
    if token.tipo is Tipo.PALABRA:
        return token.texto.upper()
    return None


def _es_ascii_imprimible(c: str) -> bool:
    return c.isascii() and c.isprintable()


def _empieza_palabra(c: str) -> bool:
    return c.isascii() and (c.isalpha() or c == "_")


def _sigue_palabra(c: str) -> bool:
    return c.isascii() and (c.isalnum() or c in "_$")


def _es_digito(c: str) -> bool:
    return c.isascii() and c.isdigit()


def _tokenizar(sql: str) -> list[Token]:
    """Separa `sql` en tokens. Descarta espacios y comentarios."""
    tokens = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c in ESPACIOS:
            i += 1
        elif sql.startswith("--", i):
            fin = sql.find("\n", i)
            i = n if fin == -1 else fin + 1
        elif sql.startswith("/*", i):
            fin = sql.find("*/", i + 2)
            if fin == -1:
                raise ConsultaRechazada("Hay un comentario /* sin cerrar.")
            i = fin + 2
        elif c == "'":
            i = _leer_entre_comillas(sql, i, "'", Tipo.CADENA, tokens)
        elif c in '"`':
            i = _leer_entre_comillas(sql, i, c, Tipo.IDENTIFICADOR_CITADO, tokens)
        elif c == "[":
            fin = sql.find("]", i + 1)
            if fin == -1:
                raise ConsultaRechazada("Hay un identificador entre [ ] sin cerrar.")
            tokens.append(Token(Tipo.IDENTIFICADOR_CITADO, sql[i : fin + 1]))
            i = fin + 1
        elif not _es_ascii_imprimible(c):
            # Por ejemplo chr(0xA0), chr(0x200B) o chr(0x17F): en Python,
            # (chr(0x17F) + "elect").upper() da "SELECT", y para SQLite es un
            # identificador. Mejor no tener que razonar sobre esos casos.
            raise ConsultaRechazada(
                f"Hay un carácter no permitido (U+{ord(c):04X}) fuera de una cadena "
                "o de un identificador entre comillas. Los nombres con acentos van "
                'entre comillas dobles, por ejemplo "año".'
            )
        elif _es_digito(c):
            # Dígitos y puntos. Lo que venga pegado (1e5, 0x1F) queda como otra
            # palabra: así ninguna palabra clave se esconde dentro de un número.
            j = i
            while j < n and (_es_digito(sql[j]) or sql[j] == "."):
                j += 1
            tokens.append(Token(Tipo.NUMERO, sql[i:j]))
            i = j
        elif _empieza_palabra(c):
            j = i + 1
            while j < n and _sigue_palabra(sql[j]):
                j += 1
            tokens.append(Token(Tipo.PALABRA, sql[i:j]))
            i = j
        else:
            tokens.append(Token(Tipo.SIMBOLO, c))
            i += 1
    return tokens


def _leer_entre_comillas(
    sql: str, inicio: int, comilla: str, tipo: Tipo, tokens: list[Token]
) -> int:
    """Agrega el token que empieza en `inicio` y devuelve dónde sigue el texto.

    Dos comillas seguidas dentro del texto son una comilla escapada.
    """
    i = inicio + 1
    while True:
        fin = sql.find(comilla, i)
        if fin == -1:
            if tipo is Tipo.CADENA:
                raise ConsultaRechazada("Hay una cadena sin cerrar.")
            raise ConsultaRechazada(f"Hay un identificador entre {comilla} sin cerrar.")
        if sql.startswith(comilla * 2, fin):
            i = fin + 2
            continue
        tokens.append(Token(tipo, sql[inicio : fin + 1]))
        return fin + 1
