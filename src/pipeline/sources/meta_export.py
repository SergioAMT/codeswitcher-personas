"""Exports manuales de Meta Ads Manager (xlsx).

Puente mientras no haya acceso a la Marketing API. El export se baja a mano
desde Ads Manager y se suelta en data/raw/meta_manual/. Este modulo detecta que
desglose trae cada archivo y devuelve la distribucion observada.

QUE APORTA
El Censo dice quien tiene carro. Esto dice a quien le llego el anuncio y quien
respondio, que no es lo mismo. Medido sobre el periodo 1-14 ago 2026, los
mayores de 65 se llevaron el 48.7% de las impresiones contra el 27.1% que son
en la poblacion. La desviacion es estadisticamente significativa.

QUE NO APORTA
El export por edad viene SIN cruzar con genero. Para tener la semilla completa
haria falta el breakdown "Age and gender" junto. Mientras tanto solo se corrige
la edad y el reparto interno de cada tramo lo sigue aportando PUMS.

ADVERTENCIA DE CIRCULARIDAD
Las impresiones son entrega, o sea decisiones del algoritmo de Meta, no puro
interes del publico. Meta entrega mas a quien responde, y eso genera mas
respuesta, que refuerza la entrega. Por eso el default es `impressions` y no
`clicks`: clicks amplifica el mismo sesgo una vuelta mas. Con mas volumen
conviene revisar los dos y comparar.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from ..config import RAW_DIR
from .base import AGE_ORDER

MANUAL_DIR = RAW_DIR / "meta_manual"

# Tramos de Meta -> tramos de ACS/PUMS
AGE_MAP = {
    "18-24": "15-34",
    "25-34": "15-34",
    "35-44": "35-64",
    "45-54": "35-64",
    "55-64": "35-64",
    "65+": "65+",
}

METRICS = ("Impressions", "Link clicks")


def _read_all(folder: Path = MANUAL_DIR) -> list[tuple[Path, pd.DataFrame]]:
    if not folder.is_dir():
        return []
    out = []
    for f in sorted(folder.glob("*.xlsx")):
        try:
            out.append((f, pd.read_excel(f)))
        except Exception:
            continue
    return out


def available(folder: Path = MANUAL_DIR) -> bool:
    return any("Age" in df.columns for _, df in _read_all(folder))


def age_distribution(
    metric: str = "Impressions", folder: Path = MANUAL_DIR
) -> tuple[pd.Series, dict]:
    """Distribucion observada por tramo de edad, normalizada a 1."""
    if metric not in METRICS:
        raise ValueError(f"metrica debe ser una de {METRICS}")

    frames = [df for _, df in _read_all(folder) if "Age" in df.columns]
    if not frames:
        raise RuntimeError(
            f"No hay export con desglose 'Age' en {folder}.\n"
            "Bajalo de Ads Manager con Breakdowns > By Delivery > Age."
        )

    df = pd.concat(frames, ignore_index=True)
    df[metric] = pd.to_numeric(df[metric], errors="coerce").fillna(0)
    df["bucket"] = df["Age"].map(AGE_MAP)

    unmapped = sorted(set(df.loc[df["bucket"].isna(), "Age"].dropna().unique()))
    df = df.dropna(subset=["bucket"])

    grouped = df.groupby("bucket")[metric].sum().reindex(AGE_ORDER).fillna(0.0)
    total = grouped.sum()
    if total <= 0:
        raise ValueError(f"el export no tiene '{metric}' mayor que cero")

    meta = {
        "metric": metric,
        "total": float(total),
        "rows": int(len(df)),
        "period": f"{df['Reporting starts'].min()} a {df['Reporting ends'].max()}",
        "unmapped_buckets": unmapped,
    }
    return grouped / total, meta
