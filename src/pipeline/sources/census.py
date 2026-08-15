"""Census ACS 5-year: la columna vertebral del pipeline.

Usamos tres cruces que dan directamente "unidades CON vehiculo disponible" por
dimension demografica. Eso importa: no queremos la demografia de la poblacion
general, queremos la de quien tiene carro, que es quien necesita seguro.

    B25045  Tenure by Vehicles Available by Age of Householder   -> edad
    B08014  Sex of Workers by Vehicles Available                 -> sexo
    B08201  Household Size by Vehicles Available                 -> tamano de hogar

ADVERTENCIA METODOLOGICA (no la borres, sostiene todo lo de aguas abajo):
B25045 y B08201 cuentan HOGARES; B08014 cuenta TRABAJADORES de 16+. Son
universos distintos y sus totales no se pueden sumar ni comparar en crudo.
Por eso aguas abajo cada marginal se convierte a proporcion antes de combinarse.
Estamos combinando distribuciones, no conteos.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import requests

from ..config import ACS_YEAR, RAW_DIR, census_api_key
from .base import dump_json, raw_path_for, today, validate

BASE = "https://api.census.gov/data/{year}/acs/acs5"

# variable -> (dimension, categoria, signo). El signo permite expresar restas.
AGE_VARS = {
    "B25045_008E": ("age", "15-34", +1),
    "B25045_017E": ("age", "15-34", +1),
    "B25045_009E": ("age", "35-64", +1),
    "B25045_018E": ("age", "35-64", +1),
    "B25045_010E": ("age", "65+", +1),
    "B25045_019E": ("age", "65+", +1),
}

SEX_VARS = {
    "B08014_008E": ("sex", "Male", +1),    # total hombres
    "B08014_009E": ("sex", "Male", -1),    # menos los que no tienen vehiculo
    "B08014_015E": ("sex", "Female", +1),
    "B08014_016E": ("sex", "Female", -1),
}

HHSIZE_VARS = {
    "B08201_007E": ("hhsize", "1p", +1),
    "B08201_008E": ("hhsize", "1p", -1),
    "B08201_013E": ("hhsize", "2p", +1),
    "B08201_014E": ("hhsize", "2p", -1),
    "B08201_019E": ("hhsize", "3p", +1),
    "B08201_020E": ("hhsize", "3p", -1),
    "B08201_025E": ("hhsize", "4p+", +1),
    "B08201_026E": ("hhsize", "4p+", -1),
}

ALL_VARS = {**AGE_VARS, **SEX_VARS, **HHSIZE_VARS}

UNIVERSE = {"age": "households", "sex": "workers", "hhsize": "households"}

# Census marca valores no disponibles con codigos negativos grandes.
NULL_FLOOR = -100_000_000


class CensusACS:
    name = "census_acs"

    def __init__(self, year: int = ACS_YEAR):
        self.year = year
        self.vintage = f"ACS5 {year}"

    def fetch(self, geo: str = "us:1", raw_root: Path = RAW_DIR) -> Path:
        """geo: 'us:1', 'state:12', o 'state:*'."""
        geo_for = geo.replace(" ", "%20")
        variables = ",".join(sorted(ALL_VARS))
        url = BASE.format(year=self.year)
        params = {"get": f"NAME,{variables}", "for": geo_for, "key": census_api_key()}

        resp = requests.get(url, params=params, timeout=90)
        if resp.status_code != 200 or not resp.text.lstrip().startswith("["):
            raise RuntimeError(
                f"Census respondio {resp.status_code}. "
                f"Cuerpo: {resp.text[:300]}"
            )

        payload = {
            "vintage": self.vintage,
            "geo": geo,
            "fetched_at": today(),
            "url": resp.url.split("&key=")[0],
            "rows": resp.json(),
        }
        slug = geo.replace(":", "-").replace("*", "all")
        return dump_json(raw_path_for(raw_root, self.name, f"acs-{slug}.json"), payload)

    def normalize(self, raw_path: Path) -> pd.DataFrame:
        payload = json.loads(raw_path.read_text(encoding="utf-8"))
        rows = payload["rows"]
        header, body = rows[0], rows[1:]
        raw = pd.DataFrame(body, columns=header)

        geo_cols = [c for c in raw.columns if c not in ALL_VARS and c != "NAME"]

        records = []
        for _, row in raw.iterrows():
            geo_id = "".join(str(row[c]) for c in geo_cols)
            geo_name = row["NAME"]

            acc: dict[tuple[str, str], float] = {}
            for var, (dim, cat, sign) in ALL_VARS.items():
                if var not in row:
                    continue
                val = pd.to_numeric(row[var], errors="coerce")
                if pd.isna(val) or val < NULL_FLOOR:
                    continue
                acc[(dim, cat)] = acc.get((dim, cat), 0.0) + sign * float(val)

            for (dim, cat), value in acc.items():
                records.append(
                    {
                        "source": self.name,
                        "as_of": payload["fetched_at"],
                        "vintage": payload["vintage"],
                        "geo_id": geo_id,
                        "geo_name": geo_name,
                        "dimension": dim,
                        "category": cat,
                        "value": max(value, 0.0),
                        "universe": UNIVERSE[dim],
                    }
                )

        return validate(pd.DataFrame.from_records(records))
