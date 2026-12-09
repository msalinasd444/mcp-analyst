"""Fixtures compartidas por los tests."""

import hashlib
import shutil
from pathlib import Path

import pytest

from mcp_analyst.generador import SEMILLA_POR_DEFECTO, generar_base


@pytest.fixture(scope="session")
def ruta_base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """La base de ejemplo con la semilla de la demo, generada una vez por sesión."""
    ruta = tmp_path_factory.mktemp("datos") / "ventas.db"
    generar_base(ruta, SEMILLA_POR_DEFECTO)
    return ruta


@pytest.fixture
def copia(ruta_base: Path, tmp_path: Path) -> Path:
    """Una copia de la base para cada test: si una defensa falla, el daño
    queda en la copia y no en la base que usan los demás tests."""
    destino = tmp_path / "ventas.db"
    shutil.copyfile(ruta_base, destino)
    return destino


def _huella_archivo(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


@pytest.fixture
def sin_cambios(copia: Path, tmp_path: Path):
    """Al terminar el test, la copia está intacta y no hay archivos nuevos."""
    antes = _huella_archivo(copia)
    archivos_antes = sorted(tmp_path.iterdir())
    yield
    assert _huella_archivo(copia) == antes
    assert sorted(tmp_path.iterdir()) == archivos_antes
