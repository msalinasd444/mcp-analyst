"""Fixtures compartidas por los tests."""

from pathlib import Path

import pytest

from mcp_analyst.generador import SEMILLA_POR_DEFECTO, generar_base


@pytest.fixture(scope="session")
def ruta_base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """La base de ejemplo con la semilla de la demo, generada una vez por sesión."""
    ruta = tmp_path_factory.mktemp("datos") / "ventas.db"
    generar_base(ruta, SEMILLA_POR_DEFECTO)
    return ruta
