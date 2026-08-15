"""Genera los prompts de persona listos para pegar en el focus group.

Regla de diseno, y es la razon de ser de todo esto: la capa demografica se
RELLENA con data medible; la capa cualitativa se deja EXPLICITAMENTE VACIA.

Los perfiles actuales fallaron porque un modelo se invento la biografia completa.
Aqui el generador se niega a inventar dolores, objeciones y lenguaje: los marca
como huecos a llenar con citas reales de reviews y comentarios. Un hueco visible
es honesto; una biografia inventada se lee como dato y contamina la calibracion.
"""

from __future__ import annotations

import pandas as pd

AGE_PROSE = {
    "15-34": "entre 20 y 34 anos",
    "35-64": "entre 35 y 64 anos",
    "65+": "de 65 anos o mas",
}
SEX_PROSE = {"Male": "hombre", "Female": "mujer"}
HH_PROSE = {
    "1p": "vive solo",
    "2p": "vive en pareja o con otra persona",
    "3p": "hogar de tres personas",
    "4p+": "hogar de cuatro o mas personas",
}


def _label(row: pd.Series) -> str:
    return f"{row['sex'][0]}{row['age']}-{row['hhsize']}"


def persona_prompt(row: pd.Series, geo_name: str, vintage: str) -> str:
    age = AGE_PROSE[row["age"]]
    sex = SEX_PROSE[row["sex"]]
    hh = HH_PROSE[row["hhsize"]]
    share = row["share"] * 100
    hh_note = (
        " (perfil de hogar mas probable del segmento, no una restriccion medida)"
        if row.get("hhsize_modal", False)
        else ""
    )

    return f"""### Persona {_label(row)}  ({row['slots']} de los slots)

**Base demografica (medida, no inventada)**
Eres un/a {sex} {age}, {hh}{hh_note}, con al menos un vehiculo disponible en el
hogar, residente en {geo_name}. Tu perfil representa aproximadamente el
{share:.1f}% de la poblacion con vehiculo. Fuente: {vintage}.

**Contexto de consumo**
Estas viendo este anuncio en el feed de Facebook, en el telefono, sin buscarlo.
Reaccionas en los primeros tres segundos o sigues scrolleando.

**Capa cualitativa: LLENAR CON DATA REAL, NO INVENTAR**
- Dolor principal con su seguro actual: [cita textual de review o comentario]
- Objecion principal ante una oferta nueva: [cita textual]
- Nivel de escepticismo ante publicidad de seguros: [derivar de comentarios]
- Como habla del tema, palabras que usa: [tomar del corpus, no parafrasear]

**Como evaluar**
Puntua del 1 al 10 y explica en primera persona. Se especifico sobre que te hizo
detenerte o seguir. Si el anuncio no aplica a tu situacion, dilo y puntua bajo:
no premies un anuncio bien hecho que no es para ti.
"""


def build_markdown(
    table: pd.DataFrame,
    marginals: dict[str, pd.Series],
    geo_name: str,
    vintage: str,
    slots: int,
    spread: pd.DataFrame | None = None,
    geo_list: list[str] | None = None,
) -> str:
    active = table[table["slots"] > 0].copy()
    dropped = table[table["slots"] == 0]

    lines = [
        "# Personas ponderadas del focus group — nicho auto insurance",
        "",
        f"Geografia: **{geo_name}**  |  Fuente demografica: **{vintage}**  "
        f"|  Slots: **{slots}**",
        "",
        "## Supuesto que sostiene esta tabla",
        "",
        f"> {table.attrs.get('assumption', 'n/d')}",
        "",
    ]

    if not table.attrs.get("seeded", False):
        lines += [
            "Esto significa que la tabla trata edad, sexo y tamano de hogar como",
            "independientes entre si, cosa que no es cierta en la realidad. Es lo",
            "mejor que se puede afirmar con marginales publicos. Se corrige sola en",
            "cuanto entren los datos de Meta Insights como semilla.",
            "",
        ]

    lines += ["## Reparto de slots", "", "| Persona | Edad | Sexo | Hogar | % audiencia | Slots |", "|---|---|---|---|---|---|"]
    for _, r in active.iterrows():
        lines.append(
            f"| {_label(r)} | {r['age']} | {r['sex']} | {r['hhsize']} "
            f"| {r['share']*100:.1f}% | {r['slots']} |"
        )
    lines += [
        "",
        f"Segmentos con cero slots: {len(dropped)} "
        f"(suman {dropped['share'].sum()*100:.1f}% de la audiencia).",
        "",
        "## Marginales de origen",
        "",
    ]
    for dim, series in marginals.items():
        pretty = ", ".join(f"{k} {v*100:.1f}%" for k, v in series.items())
        lines.append(f"- **{dim}**: {pretty}")

    if geo_list:
        lines += [
            "",
            f"Agregado sobre {len(geo_list)} geografias, ponderado por poblacion: ",
            ", ".join(sorted(geo_list)) + ".",
        ]

    if spread is not None and not spread.empty:
        worst = spread.iloc[0]
        lines += [
            "",
            "## Dispersion entre geografias",
            "",
            "Agregar varios estados en un solo set de personas solo vale si sus",
            "distribuciones se parecen. Rango entre el estado mas bajo y el mas alto:",
            "",
            "| Dimension | Categoria | Min | Max | Rango |",
            "|---|---|---|---|---|",
        ]
        for _, r in spread.iterrows():
            lines.append(
                f"| {r['dimension']} | {r['category']} "
                f"| {r['min']*100:.1f}% ({r['min_geo']}) "
                f"| {r['max']*100:.1f}% ({r['max_geo']}) "
                f"| {r['rango_pp']:.1f} pp |"
            )
        lines += [
            "",
            f"Mayor dispersion: **{worst['dimension']}/{worst['category']}**, "
            f"{worst['rango_pp']:.1f} puntos porcentuales entre "
            f"{worst['min_geo']} y {worst['max_geo']}.",
            "",
            "Regla practica: bajo 10 pp el agregado es razonable; sobre 15 pp conviene",
            "un set de personas aparte para los estados extremos.",
        ]

    lines += ["", "## Prompts listos para pegar", ""]
    for _, r in active.iterrows():
        lines.append(persona_prompt(r, geo_name, vintage))

    return "\n".join(lines)
