"""Tests de la capa 6, primera parte: el escapado de los textos de la base.

Los caracteres especiales se escriben con chr() y escapes explícitos, nunca
como el carácter literal.
"""

import unicodedata

import pytest

from mcp_analyst.consulta import consultar
from mcp_analyst.escapado import escapar


def escapado(texto: str) -> str:
    resultado, cortado = escapar(texto, 10_000)
    assert not cortado
    return resultado


@pytest.mark.parametrize(
    "caracter, escape",
    [
        # Saltos de línea y control.
        ("\n", "\\n"),
        ("\r", "\\r"),
        ("\t", "\\t"),
        (chr(0x00), "\\u0000"),
        (chr(0x1B), "\\u001b"),  # ESC: secuencias de la terminal
        (chr(0x7F), "\\u007f"),
        (chr(0x85), "\\u0085"),  # NEL: salto de línea de Unicode
        (chr(0x2028), "\\u2028"),  # separador de línea: el de la nota hostil
        (chr(0x2029), "\\u2029"),  # separador de párrafo
        # Invisibles y de formato.
        (chr(0x200B), "\\u200b"),  # espacio de ancho cero
        (chr(0x200D), "\\u200d"),  # unión de ancho cero
        (chr(0x00AD), "\\u00ad"),  # guion blando
        (chr(0xFEFF), "\\ufeff"),  # marca de orden de bytes
        # Dirección del texto (bidi): dan vuelta el orden en que se lee.
        (chr(0x202E), "\\u202e"),
        (chr(0x2066), "\\u2066"),
        # Etiquetas: copian ASCII de forma invisible.
        (chr(0xE0041), "\\U000e0041"),
        # Selectores de variación: también esconden bytes.
        (chr(0xFE0F), "\\ufe0f"),
        (chr(0xE0100), "\\U000e0100"),
        # Espacios que no son el común.
        (chr(0xA0), "\\u00a0"),
        (chr(0x3000), "\\u3000"),
        # Uso privado y sin asignar.
        (chr(0xE000), "\\ue000"),
        (chr(0x0378), "\\u0378"),
    ],
)
def test_los_caracteres_invisibles_se_escapan(caracter, escape):
    assert escapado("a" + caracter + "b") == "a" + escape + "b"


@pytest.mark.parametrize(
    "texto",
    [
        "Cliente frecuente, sin observaciones.",
        "Peñalolén, " + "a" + chr(0x301) + "o",  # tilde compuesta: se ve
        "日本語",
        chr(0x1F600),  # un emoji
        "comillas \" ' y signos <>&|[]{},;",
        " espacios  comunes ",
    ],
)
def test_el_texto_visible_queda_igual(texto):
    assert escapado(texto) == texto


def test_la_barra_invertida_se_duplica():
    # Así un escape escrito en los datos no se confunde con uno nuestro.
    assert escapado("C:\\datos") == "C:\\\\datos"
    assert escapado("\\u2028") != escapado(chr(0x2028))


def test_ningun_caracter_invisible_queda_en_todo_unicode():
    # Recorre todos los puntos de código: lo que queda tal cual tiene que ser
    # visible, o el espacio común.
    invisibles = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
    for punto in range(0x110000):
        caracter = chr(punto)
        if escapado(caracter) != caracter:
            continue
        categoria = unicodedata.category(caracter)
        assert categoria not in invisibles, f"U+{punto:04X} ({categoria})"
        assert categoria != "Zs" or caracter == " ", f"U+{punto:04X}"


def test_el_limite_se_mide_sobre_el_texto_escapado():
    # 100 separadores de línea escapados ocupan 600 caracteres.
    texto, cortado = escapar(chr(0x2028) * 100, 500)
    assert cortado
    assert texto == "\\u2028" * 83  # 498 caracteres: el siguiente no cabe


def test_el_corte_no_parte_un_escape():
    texto, cortado = escapar("a" * 498 + chr(0x2028), 500)
    assert (texto, cortado) == ("a" * 498, True)


def test_una_celda_se_escapa_antes_de_cortarla(ruta_base):
    # 200 separadores de línea: cortados primero, ocuparían 1.200 caracteres
    # al escaparse, más que los 500 de una celda.
    sql = "SELECT replace(printf('%.*c', 200, 'x'), 'x', char(8232)) AS celda"
    resultado = consultar(ruta_base, sql)
    assert resultado.filas == (("\\u2028" * 83,),)
    assert resultado.celdas_truncadas == ((0, 0),)


def test_un_texto_que_cabe_justo_no_se_corta():
    assert escapar("a" * 494 + chr(0x2028), 500) == ("a" * 494 + "\\u2028", False)
