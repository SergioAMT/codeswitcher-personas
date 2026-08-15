"""FHWA Highway Statistics, tabla DL-22: licencias de conducir por edad y sexo.

No hay API, pero los archivos viven en URLs estables por ano. Es un fetch anual.

Para que sirve: Census te dice quien tiene carro en el hogar. DL-22 te dice
quien tiene licencia, que es el universo real de "puede contratar un seguro".
Se usa como contraste del marginal de edad, no como insumo principal, porque su
corte etario no coincide con el de ACS.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import requests

from ..config import RAW_DIR
from .base import raw_path_for, today

URL = "https://www.fhwa.dot.gov/policyinformation/statistics/{year}/xls/dl22.xlsx"


class FHWALicenses:
    name = "fhwa_dl22"

    def __init__(self, year: int = 2023):
        self.year = year
        self.vintage = f"FHWA DL-22 {year}"

    def fetch(self, raw_root: Path = RAW_DIR) -> Path:
        resp = requests.get(URL.format(year=self.year), timeout=120)
        resp.raise_for_status()
        path = raw_path_for(raw_root, self.name, f"dl22-{self.year}.xlsx")
        path.write_bytes(resp.content)
        return path

    def normalize(self, raw_path: Path) -> pd.DataFrame:
        """Devuelve el crudo tabulado sin forzarlo al esquema comun.

        El layout de DL-22 cambia entre anos (filas de titulo, notas al pie), asi
        que aqui no adivinamos: entregamos la hoja parseada para inspeccion y que
        el analisis decida. Se consume como contraste manual, no automatizado.
        """
        df = pd.read_excel(raw_path, sheet_name=0, header=None)
        df.attrs["vintage"] = self.vintage
        df.attrs["as_of"] = today()
        return df
