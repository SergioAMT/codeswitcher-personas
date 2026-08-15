"""GA4 Data API: demografia de quien llega a la landing.

Gratis, pero con dos condiciones que no dependen de nosotros:
  1. Google Signals debe estar activo en la propiedad.
  2. Con trafico bajo, GA4 SUPRIME filas por umbral de privacidad. Vas a ver
     huecos y no son un bug: son datos que Google decide no revelar.

Por eso GA4 entra como contraste, nunca como fuente unica. Si contradice a Meta,
gana Meta, que tiene volumen y no aplica umbral sobre datos propios de campana.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..config import RAW_DIR
from .base import dump_json, raw_path_for, today

AGE_MAP = {
    "18-24": "15-34",
    "25-34": "15-34",
    "35-44": "35-64",
    "45-54": "35-64",
    "55-64": "35-64",
    "65+": "65+",
}


def available() -> bool:
    return bool(os.getenv("GA4_PROPERTY_ID") and os.getenv("GOOGLE_APPLICATION_CREDENTIALS"))


class GA4Demographics:
    name = "ga4_demographics"
    vintage = "GA4 Data API"

    def fetch(self, days: int = 90, raw_root: Path = RAW_DIR) -> Path:
        if not available():
            raise RuntimeError(
                "Faltan GA4_PROPERTY_ID o GOOGLE_APPLICATION_CREDENTIALS."
            )
        try:
            from google.analytics.data_v1beta import BetaAnalyticsDataClient
            from google.analytics.data_v1beta.types import (
                DateRange,
                Dimension,
                Metric,
                RunReportRequest,
            )
        except ImportError as exc:  # dependencia opcional
            raise RuntimeError(
                "Falta el paquete: uv add google-analytics-data"
            ) from exc

        client = BetaAnalyticsDataClient()
        request = RunReportRequest(
            property=f"properties/{os.getenv('GA4_PROPERTY_ID')}",
            dimensions=[Dimension(name="userAgeBracket"), Dimension(name="userGender")],
            metrics=[Metric(name="activeUsers")],
            date_ranges=[DateRange(start_date=f"{days}daysAgo", end_date="today")],
        )
        response = client.run_report(request)
        rows = [
            {
                "age": r.dimension_values[0].value,
                "gender": r.dimension_values[1].value,
                "active_users": int(r.metric_values[0].value or 0),
            }
            for r in response.rows
        ]
        return dump_json(
            raw_path_for(raw_root, self.name, f"ga4-{days}d.json"),
            {"vintage": self.vintage, "fetched_at": today(), "rows": rows},
        )
