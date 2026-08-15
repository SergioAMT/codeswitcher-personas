"""Contrato comun de las fuentes.

Toda fuente hace dos cosas separadas a proposito:

  fetch()     -> baja el crudo y lo deja en disco con fecha. Nunca transforma.
  normalize() -> lee el crudo y devuelve un DataFrame con el esquema comun.

La separacion importa porque cuando un numero no cuadre vas a querer ver
exactamente que devolvio la fuente ese dia, sin re-consultarla.

Esquema comun (formato largo):
    source       str   identificador de la fuente
    as_of        str   fecha ISO de la extraccion
    vintage      str   periodo al que se refiere el dato (ej. "ACS5 2024")
    geo_id       str   codigo de geografia
    geo_name     str   nombre legible
    dimension    str   age | sex | hhsize
    category     str   categoria dentro de la dimension
    value        float conteo de unidades CON vehiculo disponible
    universe     str   households | workers  (importa: no son comparables en crudo)
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Protocol

import pandas as pd

SCHEMA = [
    "source",
    "as_of",
    "vintage",
    "geo_id",
    "geo_name",
    "dimension",
    "category",
    "value",
    "universe",
]

AGE_ORDER = ["15-34", "35-64", "65+"]
SEX_ORDER = ["Male", "Female"]
HHSIZE_ORDER = ["1p", "2p", "3p", "4p+"]


def today() -> str:
    return _dt.date.today().isoformat()


class Source(Protocol):
    name: str

    def fetch(self, **kwargs) -> Path: ...

    def normalize(self, raw_path: Path) -> pd.DataFrame: ...


def raw_path_for(root: Path, source: str, filename: str) -> Path:
    d = root / source / today()
    d.mkdir(parents=True, exist_ok=True)
    return d / filename


def dump_json(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def validate(df: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in SCHEMA if c not in df.columns]
    if missing:
        raise ValueError(f"faltan columnas del esquema comun: {missing}")
    if (df["value"] < 0).any():
        raise ValueError("hay valores negativos; Census usa negativos como codigos de anotacion")
    return df[SCHEMA].reset_index(drop=True)
