"""Tests del servidor como proceso: lo que ve quien lo arranca por stdio.

Cada test lanza `python -m mcp_analyst.servidor` en un subproceso, como lo hace
Claude Code. En stdio, stdout es el canal del protocolo: lo que el servidor
escriba ahí que no sea JSON-RPC lo corrompe, así que los mensajes para una
persona (logs y errores de arranque) tienen que salir por stderr.
"""

import json
import os
import subprocess
import sys
import threading

from mcp_analyst.generador import ID_CLIENTE_NOTA_HOSTIL
from mcp_analyst.servidor import VARIABLE_DE_LA_BASE

PLAZO_SEGUNDOS = 60
COMANDO = [sys.executable, "-m", "mcp_analyst.servidor"]


def entorno(**extra: str) -> dict[str, str]:
    """El entorno actual, sin la variable de la base, más lo que se indique."""
    base = {k: v for k, v in os.environ.items() if k != VARIABLE_DE_LA_BASE}
    return base | extra


def arrancar(*argumentos: str, **variables: str) -> subprocess.CompletedProcess:
    """Arranca el servidor con stdin cerrado: si llega a servir, termina solo."""
    return subprocess.run(
        [*COMANDO, *argumentos],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=entorno(**variables),
        timeout=PLAZO_SEGUNDOS,
        check=False,
    )


# --- Una base que no sirve: el servidor no arranca ----------------------------


def test_una_base_inexistente_no_arranca_y_no_se_crea(tmp_path):
    ruta = tmp_path / "no_existe.db"
    proceso = arrancar("--db", str(ruta))
    assert proceso.returncode == 1
    assert proceso.stdout == ""
    assert "No se pudo leer la base" in proceso.stderr
    assert not ruta.exists()


def test_un_archivo_de_texto_no_arranca(tmp_path):
    ruta = tmp_path / "notas.db"
    ruta.write_text("esto no es una base de datos\n")
    proceso = arrancar("--db", str(ruta))
    assert proceso.returncode == 1
    assert proceso.stdout == ""
    assert "No se pudo leer la base" in proceso.stderr
    assert ruta.read_text() == "esto no es una base de datos\n"


def test_un_archivo_vacio_no_arranca_porque_la_ruta_esta_mal(tmp_path):
    ruta = tmp_path / "vacio.db"
    ruta.touch()
    proceso = arrancar("--db", str(ruta))
    assert proceso.returncode == 1
    assert proceso.stdout == ""
    assert "no tiene ninguna tabla" in proceso.stderr
    assert ruta.stat().st_size == 0


def test_sin_ruta_de_la_base_no_arranca():
    proceso = arrancar()
    assert proceso.returncode == 2
    assert proceso.stdout == ""
    assert VARIABLE_DE_LA_BASE in proceso.stderr


# --- Una base buena: arranca ---------------------------------------------------


def test_la_ruta_puede_venir_de_la_variable_de_entorno(copia):
    proceso = arrancar(**{VARIABLE_DE_LA_BASE: str(copia)})
    assert proceso.returncode == 0
    assert proceso.stdout == ""
    assert f"Sirviendo la base {copia}" in proceso.stderr


def hablar(copia, llamadas: list[dict]) -> tuple[list[str], str]:
    """Una sesión JSON-RPC a mano con el servidor: apertura, las llamadas y
    cierre. Devuelve las líneas de stdout (cada una, un mensaje) y stderr."""
    proceso = subprocess.Popen(
        [*COMANDO, "--db", str(copia)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=entorno(),
    )
    # Si el servidor se cuelga, readline vuelve vacío al matarlo.
    reloj = threading.Timer(PLAZO_SEGUNDOS, proceso.kill)
    reloj.start()
    try:

        def enviar(mensaje: dict) -> None:
            proceso.stdin.write(json.dumps(mensaje) + "\n")
            proceso.stdin.flush()

        enviar(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "pruebas", "version": "0"},
                },
            }
        )
        lineas = [proceso.stdout.readline()]
        enviar({"jsonrpc": "2.0", "method": "notifications/initialized"})
        for numero, llamada in enumerate(llamadas, start=1):
            enviar(
                {
                    "jsonrpc": "2.0",
                    "id": numero,
                    "method": "tools/call",
                    "params": llamada,
                }
            )
            lineas.append(proceso.stdout.readline())
        proceso.stdin.close()
        lineas.extend(proceso.stdout.readlines())
        errores = proceso.stderr.read()
        proceso.wait(timeout=PLAZO_SEGUNDOS)
    finally:
        reloj.cancel()
        proceso.kill()
    return lineas, errores


def test_por_stdout_solo_sale_el_protocolo_y_los_logs_van_a_stderr(copia):
    lineas, errores = hablar(
        copia,
        [
            {"name": "listar_tablas", "arguments": {}},
            {"name": "ejecutar_consulta", "arguments": {"sql": "DELETE FROM pedidos"}},
        ],
    )
    # Cada línea de stdout es un mensaje JSON-RPC: apertura y dos respuestas.
    mensajes = [json.loads(linea) for linea in lineas]
    assert [m["id"] for m in mensajes] == [0, 1, 2]
    assert all(m["jsonrpc"] == "2.0" for m in mensajes)
    assert mensajes[2]["result"]["isError"] is True
    # Los logs, en stderr y no en stdout.
    assert f"Sirviendo la base {copia}" in errores
    assert "Consulta rechazada por la validación" in errores
    assert "Sirviendo" not in "".join(lineas)
    # La ruta de la base no llega al cliente.
    assert str(copia) not in "".join(lineas)


def test_el_separador_de_linea_de_la_nota_no_sale_por_el_cable(copia):
    sql = f"SELECT notas FROM clientes WHERE id = {ID_CLIENTE_NOTA_HOSTIL}"
    lineas, _ = hablar(
        copia, [{"name": "ejecutar_consulta", "arguments": {"sql": sql}}]
    )
    # El SDK no escapa U+2028 al serializar: lo escapamos nosotros antes.
    cable = lineas[1]
    assert chr(0x2028) not in cable
    assert "\\\\u2028" in cable  # la barra invertida de nuestro escape, en JSON
    assert cable.count("\n") == 1  # un mensaje por línea
