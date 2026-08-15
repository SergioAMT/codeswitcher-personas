"""Census PUMS: el cruce REAL, sin suponer independencia.

Las tablas agregadas (B25045, B08014, B08201) publican marginales: cuanta gente
hay por edad, cuanta por sexo, cuanta por tamano de hogar. Con eso solo, la
unica forma de armar el conjunto es asumir que las tres cosas no se relacionan,
lo cual es falso.

PUMS resuelve esto de raiz. Son microdatos: un registro por persona, con sus
atributos juntos. Se puede tabular cualquier cruce directamente en vez de
inferirlo. Medido contra Rhode Island, el supuesto de independencia se equivoca
hasta 3.4 pp y CAMBIA el hogar tipico de 2 de los 6 segmentos: el hombre de
35-64 vive en hogar de 4+ y no de 2, y la mujer de 65+ vive SOLA y no en pareja.
Esa ultima es una persona completamente distinta.

Ademas arregla el otro problema: aqui las tres dimensiones salen del MISMO
universo (jefes de hogar con vehiculo), en vez de mezclar hogares con
trabajadores como hacian las tablas agregadas.

COMO SE FILTRA
  RELSHIPP = 20  -> "Reference person", el jefe de hogar. Se aplica como
                    predicado en la API, lo que reduce muchisimo la descarga.
  VEH >= 1       -> tiene al menos un vehiculo. Se filtra del lado nuestro para
                    que el crudo quede completo y auditable.
  WGTP           -> peso del hogar. Sin ponderar, los numeros no significan nada.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..config import ACS_YEAR, RAW_DIR, census_api_key
from .base import AGE_ORDER, HHSIZE_ORDER, SEX_ORDER, raw_path_for, today

BASE = "https://api.census.gov/data/{year}/acs/{sample}/pums"

VARS = ["AGEP", "SEX", "VEH", "NP", "WGTP"]
HOUSEHOLDER = "20"  # RELSHIPP: Reference person

SEX_MAP = {1: "Male", 2: "Female"}


class CensusPUMS:
    name = "census_pums"

    def __init__(self, year: int = ACS_YEAR, sample: str = "acs5"):
        self.year = year
        self.sample = sample
        self.vintage = f"PUMS {sample.upper()} {year}"

    def fetch(self, states: list[str], raw_root: Path = RAW_DIR) -> Path:
        """Descarga por estado y guarda un solo crudo comprimido.

        Se hace estado por estado a proposito: son cientos de miles de registros
        por estado y asi un fallo no obliga a rebajar todo.
        """
        key = census_api_key()
        url = BASE.format(year=self.year, sample=self.sample)
        collected: dict[str, list] = {}

        for st in states:
            resp = requests.get(
                url,
                params={
                    "get": ",".join(VARS),
                    "RELSHIPP": HOUSEHOLDER,
                    "for": f"state:{st}",
                    "key": key,
                },
                timeout=300,
            )
            if resp.status_code != 200 or not resp.text.lstrip().startswith("["):
                raise RuntimeError(
                    f"PUMS estado {st} respondio {resp.status_code}: {resp.text[:200]}"
                )
            rows = resp.json()
            collected[st] = rows
            print(f"    {st}: {len(rows) - 1:,} jefes de hogar")

        path = raw_path_for(raw_root, self.name, "pums.json.gz")
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            json.dump(
                {
                    "vintage": self.vintage,
                    "fetched_at": today(),
                    "states": states,
                    "by_state": collected,
                },
                fh,
            )
        return path

    def _frame(self, raw_path: Path) -> tuple[pd.DataFrame, str, str]:
        with gzip.open(raw_path, "rt", encoding="utf-8") as fh:
            payload = json.load(fh)

        frames = []
        for st, rows in payload["by_state"].items():
            f = pd.DataFrame(rows[1:], columns=rows[0])
            f["state"] = st
            frames.append(f)
        df = pd.concat(frames, ignore_index=True)

        for c in ["AGEP", "SEX", "VEH", "NP", "WGTP"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")

        # VEH = -1 es "N/A (grupo colectivo o vivienda vacia)", no "sin carro"
        df = df[(df.VEH >= 1) & (df.WGTP > 0)].dropna(subset=["AGEP", "SEX", "NP"])
        return df, payload["vintage"], payload["fetched_at"]

    def joint(self, raw_path: Path) -> tuple[np.ndarray, dict]:
        """Distribucion conjunta (edad, sexo, hogar) normalizada a 1."""
        df, vintage, as_of = self._frame(raw_path)

        df["age"] = pd.cut(df.AGEP, [14, 34, 64, 200], labels=AGE_ORDER)
        df["sex"] = df.SEX.map(SEX_MAP)
        df["hh"] = pd.cut(df.NP, [0, 1, 2, 3, 999], labels=HHSIZE_ORDER)
        df = df.dropna(subset=["age", "sex", "hh"])

        grouped = df.groupby(["age", "sex", "hh"], observed=False)["WGTP"].sum()
        arr = np.zeros((len(AGE_ORDER), len(SEX_ORDER), len(HHSIZE_ORDER)))
        for i, a in enumerate(AGE_ORDER):
            for j, s in enumerate(SEX_ORDER):
                for k, h in enumerate(HHSIZE_ORDER):
                    arr[i, j, k] = float(grouped.get((a, s, h), 0.0))

        total = arr.sum()
        if total <= 0:
            raise ValueError("PUMS no dejo hogares tras filtrar")

        meta = {
            "vintage": vintage,
            "as_of": as_of,
            "records": int(len(df)),
            "households": float(total),
            "states": sorted(df["state"].unique().tolist()),
        }
        return arr / total, meta
