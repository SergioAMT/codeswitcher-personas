"""Meta Marketing API: quien REALMENTE reacciona a los anuncios.

Esta es la pieza que convierte el ejercicio en algo real. Census te dice quien
tiene carro en el pais; esto te dice quien hizo clic en los anuncios de ustedes.

Aporta el cruce edad x genero JUNTO (breakdowns=age,gender), que es exactamente
la semilla que le falta al IPF. Sin esta fuente, la tabla asume independencia.

Requiere: app de Meta, token de system user y permiso ads_read sobre la cuenta.
Es gratis, pero depende de que el dueno de la cuenta publicitaria de acceso.
Sin credenciales el pipeline sigue corriendo y solo reporta que no hay semilla.

NOTA: escrito contra la referencia de la Graph API pero SIN PROBAR todavia,
porque no hay credenciales en este entorno. Verificar el mapeo de buckets
etarios contra la primera respuesta real antes de confiar en los numeros.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..config import RAW_DIR
from .base import AGE_ORDER, HHSIZE_ORDER, SEX_ORDER, dump_json, raw_path_for, today

API_VERSION = "v21.0"
BASE = "https://graph.facebook.com/{v}/act_{account}/insights"

# Meta entrega estos buckets; los colapsamos a los tres de ACS (B25045).
META_AGE_MAP = {
    "18-24": "15-34",
    "25-34": "15-34",
    "35-44": "35-64",
    "45-54": "35-64",
    "55-64": "35-64",
    "65+": "65+",
}
META_SEX_MAP = {"male": "Male", "female": "Female"}


def available() -> bool:
    return bool(os.getenv("META_ACCESS_TOKEN") and os.getenv("META_AD_ACCOUNT_ID"))


class MetaAdsInsights:
    name = "meta_ads_insights"

    def __init__(self, date_preset: str = "last_90d", metric: str = "impressions"):
        self.date_preset = date_preset
        self.metric = metric
        self.vintage = f"Meta Insights {date_preset}"

    def fetch(self, raw_root: Path = RAW_DIR) -> Path:
        token = os.getenv("META_ACCESS_TOKEN")
        account = os.getenv("META_AD_ACCOUNT_ID", "").removeprefix("act_")
        if not token or not account:
            raise RuntimeError(
                "Faltan META_ACCESS_TOKEN o META_AD_ACCOUNT_ID. "
                "Se necesita permiso ads_read sobre la cuenta publicitaria."
            )

        params = {
            "level": "account",
            "fields": f"{self.metric},clicks,spend",
            "breakdowns": "age,gender",
            "date_preset": self.date_preset,
            "limit": 500,
            "access_token": token,
        }
        rows: list[dict] = []
        url = BASE.format(v=API_VERSION, account=account)
        while url:
            resp = requests.get(url, params=params, timeout=90)
            if resp.status_code != 200:
                raise RuntimeError(f"Meta respondio {resp.status_code}: {resp.text[:300]}")
            payload = resp.json()
            rows.extend(payload.get("data", []))
            url = payload.get("paging", {}).get("next")
            params = {}  # la url de paginacion ya trae todo

        return dump_json(
            raw_path_for(raw_root, self.name, f"insights-{self.date_preset}.json"),
            {"vintage": self.vintage, "fetched_at": today(), "rows": rows},
        )

    def seed(self, raw_path: Path) -> np.ndarray:
        """Semilla (edad, sexo, hogar) para el IPF.

        Meta no sabe el tamano del hogar, asi que el cruce observado edad x sexo
        se reparte plano sobre esa tercera dimension. El IPF despues lo corrige
        contra el marginal de hogar de Census.
        """
        payload = json.loads(raw_path.read_text(encoding="utf-8"))
        df = pd.DataFrame(payload["rows"])
        if df.empty:
            raise ValueError("Meta devolvio cero filas")

        df["age_b"] = df["age"].map(META_AGE_MAP)
        df["sex_b"] = df["gender"].map(META_SEX_MAP)
        df[self.metric] = pd.to_numeric(df[self.metric], errors="coerce").fillna(0.0)
        # gender 'unknown' y edades fuera de mapa se descartan a proposito
        df = df.dropna(subset=["age_b", "sex_b"])

        grid = df.groupby(["age_b", "sex_b"])[self.metric].sum().unstack(fill_value=0.0)
        grid = grid.reindex(index=AGE_ORDER, columns=SEX_ORDER).fillna(0.0)

        seed = np.repeat(
            grid.to_numpy()[:, :, None], len(HHSIZE_ORDER), axis=2
        ).astype(float)
        if seed.sum() <= 0:
            raise ValueError("la semilla de Meta suma cero")
        # el IPF no tolera ceros duros: bloquean la celda para siempre
        seed[seed == 0] = seed[seed > 0].min() * 1e-3
        return seed / seed.sum()
