"""Entrada de linea de comandos.

    personas fetch  --geo us:1
    personas build  --geo us:1 --slots 13
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import config
from .personas import build_markdown
from .sources import meta_ads, meta_export, reddit
from .sources.census import CensusACS
from .sources.census_pums import CensusPUMS
from .store import load_duckdb, write_parquet
from .weights import marginals_by_geo, rescale_age, spread_report, weighting_table


def _latest_raw(source: str) -> Path:
    root = config.RAW_DIR / source
    if not root.exists():
        raise SystemExit(f"no hay crudo de '{source}'. Corre primero: personas fetch")
    # el mas reciente por mtime, no por orden alfabetico: en un mismo dia puede
    # haber varias extracciones con geografias distintas
    files = sorted(root.glob("*/*.json*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise SystemExit(f"no hay archivos crudos en {root}")
    return files[0]


def cmd_fetch(args: argparse.Namespace) -> int:
    config.ensure_dirs()
    src = CensusACS()
    print(f"Census ACS {src.year}, geografia {args.geo} ...")
    raw = src.fetch(geo=args.geo)
    print(f"  crudo -> {raw}")

    df = src.normalize(raw)
    path = write_parquet(df, src.name, df["as_of"].iloc[0])
    print(f"  normalizado -> {path}  ({len(df)} filas)")

    if args.geo.startswith("state:") and "*" not in args.geo and not args.no_pums:
        states = args.geo.split(":", 1)[1].split(",")
        print(f"\nPUMS microdatos, {len(states)} estados (esto tarda unos minutos) ...")
        pums = CensusPUMS()
        praw = pums.fetch(states)
        print(f"  crudo -> {praw}")
    elif not args.no_pums:
        print("\nPUMS: se omite (solo aplica a geografias por estado)")

    if meta_ads.available():
        m = meta_ads.MetaAdsInsights()
        print("Meta Insights ...")
        try:
            mraw = m.fetch()
            print(f"  crudo -> {mraw}")
        except Exception as exc:  # no tumbar el pipeline por una fuente opcional
            print(f"  omitida: {exc}")
    else:
        print("Meta Insights: sin credenciales, se omite (la tabla asumira independencia)")

    load_duckdb()
    print(f"DuckDB -> {config.DUCKDB_PATH}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    config.ensure_dirs()
    src = CensusACS()
    raw = _latest_raw(src.name)
    df = src.normalize(raw)

    geos = df[["geo_id", "geo_name"]].drop_duplicates().sort_values("geo_name")
    spread = None
    geo_list = None

    if args.geo_id:
        geo_id = args.geo_id
        match = geos[geos["geo_id"] == geo_id]
        if match.empty:
            raise SystemExit(
                f"geo_id '{geo_id}' no esta en el crudo. Disponibles: "
                + ", ".join(f"{r.geo_id}={r.geo_name}" for r in geos.itertuples())
            )
        geo_name = match["geo_name"].iloc[0]
    elif len(geos) > 1:
        # sin --geo-id se agrega todo: sumar conteos y luego normalizar equivale
        # a ponderar por poblacion, que es lo que queremos
        geo_id = None
        geo_list = geos["geo_name"].tolist()
        geo_name = f"{len(geo_list)} estados de campana"
        spread = spread_report(marginals_by_geo(df))
    else:
        geo_id = geos["geo_id"].iloc[0]
        geo_name = geos["geo_name"].iloc[0]

    measured = None
    try:
        pums = CensusPUMS()
        arr, pmeta = pums.joint(_latest_raw(pums.name))
        measured = (
            arr,
            f"cruce real de microdatos {pmeta['vintage']} "
            f"({pmeta['records']:,} jefes de hogar con vehiculo, mismo universo "
            "para las tres dimensiones)",
        )
        print(
            f"PUMS: conjunto medido sobre {pmeta['records']:,} registros "
            f"({pmeta['households']:,.0f} hogares). Sin supuesto de independencia."
        )
    except SystemExit:
        print("PUMS: no hay crudo, se cae al supuesto de independencia.")
    except Exception as exc:
        print(f"PUMS no utilizable ({exc}); se cae al supuesto de independencia.")

    if measured is not None and meta_export.available():
        try:
            dist, mmeta = meta_export.age_distribution(args.meta_metric)
            arr, basis = measured
            measured = (
                rescale_age(arr, dist),
                basis + f"; edad reescalada con entrega real de Meta "
                f"({mmeta['metric']}, {mmeta['total']:,.0f} en {mmeta['period']})",
            )
            pretty = ", ".join(f"{k} {v*100:.1f}%" for k, v in dist.items())
            print(f"Meta export: edad observada -> {pretty}")
        except Exception as exc:
            print(f"Export de Meta no utilizable ({exc}); se usa solo el censo.")

    seed = None
    if meta_ads.available():
        try:
            m = meta_ads.MetaAdsInsights()
            seed = m.seed(_latest_raw(m.name))
            print("Semilla de Meta aplicada: la tabla ya no asume independencia.")
        except Exception as exc:
            print(f"Semilla de Meta no utilizable ({exc}); se sigue sin ella.")

    dims = tuple(d.strip() for d in args.dims.split(",") if d.strip())
    table, marg, joint = weighting_table(
        df, args.slots, geo_id=geo_id, seed=seed, dims=dims, measured_joint=measured
    )
    if len(table) > args.slots / 2:
        print(
            f"AVISO: {len(table)} segmentos para {args.slots} slots. El reparto va a "
            "degenerar en un slot por segmento. Usa menos dimensiones en --dims."
        )

    # el vintage sale del crudo, no de la clase: la procedencia sigue al dato
    vintage = df["vintage"].iloc[0]
    md = build_markdown(
        table, marg, geo_name, vintage, args.slots, spread=spread, geo_list=geo_list
    )
    config.VAULT_OUT.mkdir(parents=True, exist_ok=True)
    out_md = config.VAULT_OUT / "personas-ponderadas.md"
    out_csv = config.VAULT_OUT / "tabla-ponderacion.csv"
    out_md.write_text(md, encoding="utf-8")
    table.to_csv(out_csv, index=False)
    if spread is not None:
        spread.to_csv(config.VAULT_OUT / "dispersion-por-estado.csv", index=False)
        marginals_by_geo(df).to_csv(
            config.VAULT_OUT / "marginales-por-estado.csv", index=False
        )

    # Capa 2, la situacion de cada segmento. Sale aparte a proposito: no entra
    # en el reparto de asientos, sirve para escribir las personas con datos en
    # vez de con imaginacion. Si el crudo es viejo, avisa y sigue.
    try:
        pums = CensusPUMS()
        sit = pums.situation(_latest_raw(pums.name))
        out_sit = config.VAULT_OUT / "situacion-por-segmento.csv"
        sit.to_csv(out_sit, index=False)
        print(f"Capa de situacion: {len(sit)} segmentos -> {out_sit}")
    except Exception as exc:
        print(f"Capa de situacion no disponible ({exc})")

    print(f"\nSupuesto: {joint.assumption}")
    print(f"IPF: {joint.iterations} iteraciones, error max {joint.max_error:.2e}\n")
    print(table[table["slots"] > 0].to_string(index=False))
    print(f"\n-> {out_md}")
    print(f"-> {out_csv}")
    return 0


def _clip(text: str, n: int = 420) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[:n].rstrip() + "..."


def cmd_corpus(args: argparse.Namespace) -> int:
    """Corpus de lenguaje real para llenar la capa cualitativa de las personas."""
    config.ensure_dirs()
    src = reddit.RedditCorpus(limit=args.limit)

    if args.reuse:
        raw = _latest_raw(src.name)
        print(f"reusando crudo: {raw}")
    else:
        if not reddit.available():
            raise SystemExit(
                "Faltan REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET.\n"
                "Crea una app tipo 'script' (gratis) en https://www.reddit.com/prefs/apps\n"
                "y guardalas en ~/.config/codeswitcher-personas/.env"
            )
        print(f"Reddit: r/{', r/'.join(src.subreddits)} ...")
        raw = src.fetch()
        print(f"  crudo -> {raw}")

    df = src.normalize(raw)
    if df.empty:
        raise SystemExit("Reddit no devolvio nada")

    assigned = df[df["age_bucket"].notna() & df["sex"].notna()]
    print(
        f"\n{len(df)} textos ({(df['kind']=='post').sum()} posts, "
        f"{(df['kind']=='comment').sum()} comentarios)"
    )
    print(f"con edad declarada: {df['age_bucket'].notna().sum()}")
    print(f"con sexo declarado: {df['sex'].notna().sum()}")
    print(f"con ambos (asignables a segmento): {len(assigned)}")

    out_csv = config.VAULT_OUT / "corpus-reddit.csv"
    df.to_csv(out_csv, index=False)

    lines = [
        "# Corpus de lenguaje real — nicho auto insurance",
        "",
        f"Fuente: Reddit, r/{', r/'.join(src.subreddits)}. Extraido {df['as_of'].iloc[0]}.",
        f"{len(df)} textos, {len(assigned)} asignables a un segmento.",
        "",
        "Las citas se asignan a un segmento **solo por autodeclaracion explicita**",
        "(\"I'm 34\", \"28F\", \"my wife and I\"). Nunca por inferencia de estilo.",
        "Lo que no trae senal queda sin asignar y sigue sirviendo como lenguaje del nicho.",
        "",
    ]

    for (age, sex), g in assigned.groupby(["age_bucket", "sex"]):
        lines += [f"## Segmento {sex} {age}  ({len(g)} citas)", ""]
        for _, r in g.nlargest(min(8, len(g)), "score").iterrows():
            lines += [
                f"- \"{_clip(r['text'])}\"",
                f"  — r/{r['subreddit']}, {int(r['score'])} puntos, "
                f"hogar declarado: {r['hhsize_hint'] or 'n/d'}. [origen]({r['permalink']})",
                "",
            ]

    unassigned = df[df["age_bucket"].isna() | df["sex"].isna()]
    lines += [
        f"## Sin asignar ({len(unassigned)} textos)",
        "",
        "Lenguaje general del nicho: dolores y objeciones sin demografia declarada.",
        "",
    ]
    for _, r in unassigned.nlargest(min(25, len(unassigned)), "score").iterrows():
        lines += [
            f"- \"{_clip(r['text'], 300)}\"",
            f"  — r/{r['subreddit']}, {int(r['score'])} puntos. [origen]({r['permalink']})",
            "",
        ]

    out_md = config.VAULT_OUT / "citas-por-segmento.md"
    out_md.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n-> {out_md}\n-> {out_csv}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="personas", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="baja el crudo de las fuentes disponibles")
    f.add_argument("--geo", default="us:1", help="us:1 | state:12 | state:*")
    f.add_argument(
        "--no-pums", action="store_true",
        help="omite los microdatos PUMS (el conjunto vuelve a asumir independencia)")
    f.set_defaults(func=cmd_fetch)

    b = sub.add_parser("build", help="construye la tabla y los prompts de persona")
    b.add_argument("--slots", type=int, default=config.FOCUS_GROUP_SLOTS)
    b.add_argument("--geo-id", default=None, help="geo_id especifico si bajaste varios")
    b.add_argument(
        "--meta-metric", default="Impressions", choices=["Impressions", "Link clicks"],
        help="metrica del export de Meta para reescalar la edad. Impressions es "
             "entrega; Link clicks amplifica el sesgo del algoritmo una vuelta mas")
    b.add_argument(
        "--dims",
        default="age,sex",
        help="dimensiones de segmentacion. Mas dimensiones = mas segmentos y "
        "reparto degenerado. Opciones: age, sex, hhsize",
    )
    b.set_defaults(func=cmd_build)

    c = sub.add_parser("corpus", help="corpus de lenguaje real desde Reddit")
    c.add_argument("--limit", type=int, default=40, help="posts por busqueda")
    c.add_argument(
        "--reuse", action="store_true", help="reprocesa el ultimo crudo sin volver a bajar"
    )
    c.set_defaults(func=cmd_corpus)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
