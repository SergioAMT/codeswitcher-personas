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

# Capa 1, quien es. Con esto solo se reparten los asientos.
VARS_QUIEN = ["AGEP", "SEX", "NP", "WGTP"]

# Capa 2, en que situacion esta. La demografia no genera necesidades de seguro,
# las genera la situacion, y sin estas variables hay que adivinarla. Cada una
# entra por una razon concreta:
#
#   VEH    cuantos vehiculos. Es lo que mas separa a los seis segmentos: la
#          mujer de 65+ que vive sola tiene UNO en el 87% de los casos, el
#          hombre de 35-64 tiene tres o mas en el 49%. Son dos productos
#          distintos y sin esto se ven iguales.
#   HUPAC  hijos en casa por tramo de edad. El valor 2 y el 3 incluyen el tramo
#          6-17, que es el mejor proxy disponible de un conductor adolescente a
#          punto de entrar en la poliza. OJO: es 6-17, no 16-17, asi que
#          sobreestima. Es proxy, no medicion.
#   HINCP  ingreso del hogar. Separa "quiero lo minimo legal" de "quiero
#          cobertura buena". Hay que ajustarlo con ADJINC.
#   ADJINC factor para llevar el ingreso a dolares constantes. Viene como entero
#          con 6 decimales implicitos. Sin esto los ingresos de anios distintos
#          del quinquenio no son comparables entre si.
#   JWMNP  minutos de viaje al trabajo. Proxy de kilometraje, que es la queja
#          central de los mayores: "manejo poquisimo y pago igual". El valor 0
#          NO es dato faltante, significa que no trabaja o trabaja desde casa,
#          que es justo la senal que interesa.
#   ESR    situacion laboral. El 6 es "fuera de la fuerza laboral", que es lo
#          que convierte "65 anios" en "ingreso fijo".
#   TEN    propiedad de la vivienda. El 1 es con hipoteca y el 2 es pagada: la
#          diferencia entre tener una cuota mensual encima o no tenerla.
VARS_SITUACION = ["VEH", "HUPAC", "HINCP", "ADJINC", "JWMNP", "ESR", "TEN"]

VARS = VARS_QUIEN + VARS_SITUACION

HOUSEHOLDER = "20"  # RELSHIPP: Reference person

SEX_MAP = {1: "Male", 2: "Female"}

# Codigos que hay que leer como categoria, no como numero. Documentados contra
# https://api.census.gov/data/2024/acs/acs5/pums/variables.json
TEN_MAP = {
    1: "Owned with mortgage",
    2: "Owned free and clear",
    3: "Rented",
    4: "Occupied without rent",
}
ESR_NOT_IN_LABOR_FORCE = 6
HUPAC_TEEN = (2, 3)  # con hijos de 6 a 17, solos o junto a menores de 6

# JWMNP: 0 = no trabaja o trabaja desde casa. 888 = suprimido en algunas PUMAs.
JWMNP_NO_COMMUTE = 0
JWMNP_SUPPRESSED = 888

# HINCP: -60000 es N/A (vivienda vacia o grupo colectivo), no un ingreso.
HINCP_NA = -60000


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

        # Se convierte solo lo que vino. Un crudo bajado antes de ampliar VARS
        # no trae las variables de situacion, y joint() tiene que seguir
        # corriendo con el en vez de reventar hasta que se rebaje.
        for c in VARS:
            if c in df.columns:
                df[c] = pd.to_numeric(df[c], errors="coerce")

        # VEH = -1 es "N/A (grupo colectivo o vivienda vacia)", no "sin carro"
        df = df[(df.VEH >= 1) & (df.WGTP > 0)].dropna(subset=["AGEP", "SEX", "NP"])
        return df, payload["vintage"], payload["fetched_at"]

    def _segment(self, df: pd.DataFrame) -> pd.DataFrame:
        """Agrega las columnas de segmento sobre las que se agrupa todo."""
        df = df.copy()
        df["age"] = pd.cut(df.AGEP, [14, 34, 64, 200], labels=AGE_ORDER)
        df["sex"] = df.SEX.map(SEX_MAP)
        df["hh"] = pd.cut(df.NP, [0, 1, 2, 3, 999], labels=HHSIZE_ORDER)
        return df.dropna(subset=["age", "sex", "hh"])

    def situation(self, raw_path: Path) -> pd.DataFrame:
        """Capa 2: en que situacion esta cada segmento.

        Un renglon por combinacion de edad, sexo y tamano de hogar, con las
        variables que de verdad determinan una poliza. Todo ponderado por WGTP:
        sin ponderar, los porcentajes no significan nada.

        Los centinelas se tratan como categoria y no como dato faltante, que es
        el error facil aqui. JWMNP = 0 significa que no hay viaje al trabajo, y
        eso es exactamente la senal que interesa para el argumento de
        kilometraje bajo; tratarlo como nulo la borraria.
        """
        df, vintage, as_of = self._frame(raw_path)

        faltan = [c for c in VARS_SITUACION if c not in df.columns]
        if faltan:
            raise RuntimeError(
                "El crudo de PUMS no trae las variables de situacion: "
                f"{', '.join(faltan)}.\n"
                "Fue bajado antes de ampliar VARS. Corre 'personas fetch' de nuevo."
            )

        df = self._segment(df)

        # Ingreso a dolares constantes.
        #
        # OJO con ADJINC. El diccionario lo documenta como entero con 6 decimales
        # implicitos (1222017), pero la API de PUMS lo devuelve ya convertido a
        # decimal (1.222017). Verificado contra el crudo de 2024. Dividir entre
        # un millon "como dice la documentacion" deja todos los ingresos en cero,
        # que fue exactamente el sintoma. Se acepta cualquiera de las dos formas
        # para no depender de que no cambien de opinion.
        adj = df.ADJINC.where(df.ADJINC < 100, df.ADJINC / 1_000_000)
        df["income"] = df.HINCP.where(df.HINCP > HINCP_NA) * adj

        # Sin viaje al trabajo: no trabaja o trabaja desde casa. El 888 esta
        # suprimido en algunas PUMAs y no se puede afirmar nada de el.
        commute = df.JWMNP.where(df.JWMNP != JWMNP_SUPPRESSED)
        df["commute_known"] = commute.notna()
        df["no_commute"] = commute == JWMNP_NO_COMMUTE
        df["commute_min"] = commute.where(commute > JWMNP_NO_COMMUTE)

        df["teen_at_home"] = df.HUPAC.isin(HUPAC_TEEN)
        df["retired"] = df.ESR == ESR_NOT_IN_LABOR_FORCE
        df["owns_free"] = df.TEN == 2
        df["has_mortgage"] = df.TEN == 1
        df["rents"] = df.TEN == 3

        def _agg(g: pd.DataFrame) -> pd.Series:
            w = g.WGTP
            tot = w.sum()

            def share(mask) -> float:
                return float(w[mask].sum() / tot * 100)

            def share_known(mask, known) -> float:
                """Porcentaje sobre los que tienen dato, no sobre el total.

                Hace falta para JWMNP: el 888 esta suprimido y no se puede
                afirmar ni que viaja ni que no. Dejarlo en el denominador
                subestimaria el porcentaje sin viaje.
                """
                den = w[known].sum()
                return float(w[mask & known].sum() / den * 100) if den else float("nan")

            def wmean(col) -> float:
                s = g[col]
                ok = s.notna()
                return float((s[ok] * w[ok]).sum() / w[ok].sum()) if ok.any() else float("nan")

            def wmedian(col) -> float:
                s = g[col]
                ok = s.notna()
                if not ok.any():
                    return float("nan")
                order = s[ok].sort_values()
                cum = w[ok].loc[order.index].cumsum() / w[ok].sum()
                return float(order[cum >= 0.5].iloc[0])

            return pd.Series(
                {
                    "hogares": float(tot),
                    "registros": int(len(g)),
                    "veh_medio": wmean("VEH"),
                    "veh_1_pct": share(g.VEH == 1),
                    "veh_3mas_pct": share(g.VEH >= 3),
                    "ingreso_mediano": wmedian("income"),
                    "sin_viaje_pct": share_known(g.no_commute, g.commute_known),
                    "viaje_medio_min": wmean("commute_min"),
                    "hijos_6_17_pct": share(g.teen_at_home),
                    "fuera_laboral_pct": share(g.retired),
                    "casa_pagada_pct": share(g.owns_free),
                    "con_hipoteca_pct": share(g.has_mortgage),
                    "alquila_pct": share(g.rents),
                }
            )

        out = (
            df.groupby(["age", "sex", "hh"], observed=True)
            .apply(_agg, include_groups=False)
            .reset_index()
        )
        out["as_of"] = as_of
        out["vintage"] = vintage
        return out.sort_values("hogares", ascending=False).reset_index(drop=True)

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
