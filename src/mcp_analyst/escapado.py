"""Capa 6: el texto que viene de la base llega al modelo sin caracteres invisibles.

escapar reemplaza cada carácter de control o invisible por un escape visible
(\\n, \\t, \\r o \\uXXXX), y la barra invertida por \\\\, para que un escape
escrito en los datos no se confunda con uno nuestro. Lo que queda son
caracteres que se ven, y el espacio común: un texto no puede cortar una línea,
esconder una instrucción en caracteres que no se ven, ni dar vuelta el orden
en que se lee (bidi).

Se escapa en el origen, al acotar el resultado y al traducir un error, así
que el límite de caracteres se mide sobre lo que el modelo va a ver.

No resuelve todo: un texto visible con una instrucción sigue siendo texto.
Para eso la presentación lo marca como dato (presentacion.py).
"""

import unicodedata

# Control (Cc), formato (Cf: bidi, anchos cero, etiquetas), sustitutos (Cs),
# uso privado (Co), sin asignar (Cn) y separadores de línea y de párrafo.
CATEGORIAS_INVISIBLES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})

# Selectores de variación: son marcas (Mn) que no se ven, y en serie sirven
# para esconder bytes.
SELECTORES_DE_VARIACION = (range(0xFE00, 0xFE10), range(0xE0100, 0xE01F0))

ESCAPES_CORTOS = {"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def escapar(texto: str, limite: int) -> tuple[str, bool]:
    """Escapa texto y lo corta a `limite` caracteres. Devuelve el texto y si
    se cortó.

    Corta entre escapes, nunca en la mitad de uno.
    """
    partes: list[str] = []
    largo = 0
    for caracter in texto:
        pieza = _escape(caracter)
        if largo + len(pieza) > limite:
            return "".join(partes), True
        partes.append(pieza)
        largo += len(pieza)
    return "".join(partes), False


def es_invisible(caracter: str) -> bool:
    """Si el carácter se escapa: no se ve, o no es un espacio común."""
    categoria = unicodedata.category(caracter)
    if categoria in CATEGORIAS_INVISIBLES:
        return True
    if categoria == "Zs":  # espacios: solo el común queda tal cual
        return caracter != " "
    return any(ord(caracter) in rango for rango in SELECTORES_DE_VARIACION)


def _escape(caracter: str) -> str:
    if caracter in ESCAPES_CORTOS:
        return ESCAPES_CORTOS[caracter]
    if es_invisible(caracter):
        punto = ord(caracter)
        return f"\\u{punto:04x}" if punto <= 0xFFFF else f"\\U{punto:08x}"
    return caracter
