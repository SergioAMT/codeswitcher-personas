"""Rutas y configuracion.

El codigo y la data intermedia viven FUERA de Google Drive: un venv y archivos
parquet regenerandose dentro de una carpeta sincronizada es una mala idea.
Solo los entregables finales se escriben al vault.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Secretos fuera de Drive. Se intenta primero ~/.config, luego el .env local.
_CONFIG_ENV = Path.home() / ".config" / "codeswitcher-personas" / ".env"
if _CONFIG_ENV.exists():
    load_dotenv(_CONFIG_ENV)
else:
    load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PARQUET_DIR = DATA_DIR / "parquet"
DUCKDB_PATH = DATA_DIR / "personas.duckdb"

def _find_vault() -> Path:
    """Ubica la carpeta de entregables sin hardcodear la cuenta de nadie.

    Orden: variable de entorno, luego autodeteccion del Drive montado. El
    fallback local existe para que el pipeline corra en una maquina sin Drive
    (CI, otro equipo) en vez de reventar al importar.
    """
    override = os.getenv("VAULT_OUT")
    if override:
        return Path(override).expanduser()

    subpath = "My Drive/Sergio Vault/Codeswitcher/focus-group-personas"
    for drive in sorted((Path.home() / "Library/CloudStorage").glob("GoogleDrive-*")):
        if (drive / "My Drive/Sergio Vault").is_dir():
            return drive / subpath

    return PROJECT_ROOT / "out"


VAULT_OUT = _find_vault()

# ACS 5-year mas reciente publicado.
ACS_YEAR = int(os.getenv("ACS_YEAR", "2024"))

# Slots que permite la herramienta de focus group.
FOCUS_GROUP_SLOTS = int(os.getenv("FOCUS_GROUP_SLOTS", "13"))


def census_api_key() -> str:
    key = os.getenv("CENSUS_API_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "Falta CENSUS_API_KEY. La API de Census ya no acepta consultas anonimas.\n"
            "Pedila gratis (llega por correo en segundos): "
            "https://api.census.gov/data/key_signup.html\n"
            f"Luego guardala en {_CONFIG_ENV}"
        )
    return key


def ensure_dirs() -> None:
    for d in (RAW_DIR, PARQUET_DIR, VAULT_OUT):
        d.mkdir(parents=True, exist_ok=True)
