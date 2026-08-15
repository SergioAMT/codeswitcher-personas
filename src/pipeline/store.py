"""Capa de almacenamiento: parquet como verdad, DuckDB como motor de consulta.

DuckDB porque a esta escala montar una base de datos seria una tonteria: es un
solo archivo, habla SQL completo y lee parquet directo.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from .config import DUCKDB_PATH, PARQUET_DIR


def write_parquet(df: pd.DataFrame, source: str, as_of: str) -> Path:
    out = PARQUET_DIR / f"source={source}" / f"as_of={as_of}"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "data.parquet"
    df.to_parquet(path, index=False)
    return path


def load_duckdb() -> Path:
    """(Re)construye la vista unificada sobre todo lo normalizado."""
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DUCKDB_PATH))
    try:
        pattern = str(PARQUET_DIR / "**" / "*.parquet")
        con.execute("DROP VIEW IF EXISTS marginals")
        con.execute(
            f"CREATE VIEW marginals AS SELECT * FROM read_parquet('{pattern}', "
            "hive_partitioning=true, union_by_name=true)"
        )
        # materializa la ultima extraccion por fuente, que es lo que se consulta
        con.execute("DROP TABLE IF EXISTS latest")
        con.execute(
            """
            CREATE TABLE latest AS
            SELECT * FROM marginals m
            WHERE m.as_of = (
                SELECT max(as_of) FROM marginals x WHERE x.source = m.source
            )
            """
        )
    finally:
        con.close()
    return DUCKDB_PATH


def query(sql: str) -> pd.DataFrame:
    con = duckdb.connect(str(DUCKDB_PATH), read_only=True)
    try:
        return con.execute(sql).fetchdf()
    finally:
        con.close()
