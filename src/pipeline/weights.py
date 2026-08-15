"""De marginales a tabla de ponderacion y reparto de slots.

SE HONESTO CON ESTO, es el corazon del entregable:

ACS publica marginales (edad x vehiculo, sexo x vehiculo, hogar x vehiculo) pero
no la distribucion conjunta. Con solo marginales y una semilla uniforme, IPF
converge exactamente al producto exterior, o sea a la hipotesis de independencia.
No hay magia: hoy el conjunto ASUME que edad, sexo y tamano de hogar son
independientes entre si, lo cual es falso (los hogares de 4+ personas sesgan
joven, por ejemplo).

Entonces por que implementar IPF y no solo multiplicar? Porque el dia que Meta
Insights entregue el cruce real de edad x genero (su breakdown lo da junto), ese
cruce entra como SEMILLA y el IPF lo rastrilla contra los marginales de Census.
Ahi el resultado deja de ser independencia y pasa a ser una estimacion real.
El codigo esta listo para ese dia; mientras tanto reporta su propio supuesto.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .sources.base import AGE_ORDER, HHSIZE_ORDER, SEX_ORDER

DIMS = {"age": AGE_ORDER, "sex": SEX_ORDER, "hhsize": HHSIZE_ORDER}
DIM_AXIS = {"age": 0, "sex": 1, "hhsize": 2}


@dataclass
class Joint:
    array: np.ndarray            # shape (3, 2, 4), suma 1.0
    seeded: bool                 # True si el conjunto NO es puro supuesto
    iterations: int
    max_error: float
    basis: str = ""              # de donde sale el conjunto

    @property
    def assumption(self) -> str:
        if self.basis:
            return self.basis
        if self.seeded:
            return "IPF rastrillado sobre semilla externa (edad x genero observado)"
        return "independencia entre edad, sexo y tamano de hogar (sin semilla)"


def joint_from_array(arr: np.ndarray, basis: str) -> Joint:
    """Conjunto medido directamente, sin inferencia. No hace falta IPF."""
    shape = (len(AGE_ORDER), len(SEX_ORDER), len(HHSIZE_ORDER))
    if arr.shape != shape:
        raise ValueError(f"el conjunto debe tener forma {shape}, llego {arr.shape}")
    total = arr.sum()
    if total <= 0:
        raise ValueError("el conjunto suma cero")
    return Joint(
        array=arr / total, seeded=True, iterations=0, max_error=0.0, basis=basis
    )


def marginals(df: pd.DataFrame, geo_id: str | None = None) -> dict[str, pd.Series]:
    """Convierte conteos a proporciones por dimension.

    Normalizar a proporcion es lo que permite combinar B08014 (trabajadores) con
    B25045/B08201 (hogares) sin mezclar universos incompatibles.
    """
    if geo_id is not None:
        df = df[df["geo_id"] == geo_id]
    if df.empty:
        raise ValueError(f"sin filas para geo_id={geo_id}")

    out: dict[str, pd.Series] = {}
    for dim, order in DIMS.items():
        sub = df[df["dimension"] == dim].groupby("category")["value"].sum()
        missing = [c for c in order if c not in sub.index]
        if missing:
            raise ValueError(f"dimension '{dim}' incompleta, faltan: {missing}")
        sub = sub.reindex(order)
        total = sub.sum()
        if total <= 0:
            raise ValueError(f"dimension '{dim}' suma cero")
        out[dim] = sub / total
    return out


def rescale_age(joint: np.ndarray, target: pd.Series) -> np.ndarray:
    """Ajusta SOLO el marginal de edad, conservando el resto de la estructura.

    POR QUE ASI Y NO CON IPF SOBRE LAS TRES DIMENSIONES:
    el IPF mantiene fijos los marginales que le des. Si le fijas el de tamano de
    hogar mientras mueves la edad hacia los mayores, que viven en hogares
    chicos, la masa de hogares grandes tiene que irse a alguna parte y termina
    empujada hacia los jovenes. El resultado decia que los de 15-34 viven en
    hogares de 4+, que es un artefacto del metodo y no un hallazgo.

    Reescalar por tramo de edad evita eso: dentro de cada tramo se respeta
    intacto el cruce sexo x hogar que midio PUMS, y solo cambia cuanto pesa el
    tramo completo. Es la operacion correcta cuando la fuente nueva solo
    observa una de las tres dimensiones.
    """
    if len(target) != joint.shape[0]:
        raise ValueError("el objetivo de edad no calza con el conjunto")

    out = joint.copy().astype(float)
    for i in range(joint.shape[0]):
        current = joint[i].sum()
        if current > 0:
            out[i] = joint[i] / current * float(target.iloc[i])
        elif target.iloc[i] > 0:
            raise ValueError(
                f"el tramo de edad {i} no existe en el censo pero si en el objetivo"
            )
    total = out.sum()
    if total <= 0:
        raise ValueError("el conjunto reescalado suma cero")
    return out / total


def marginals_by_geo(df: pd.DataFrame) -> pd.DataFrame:
    """Marginales por geografia, para medir cuanto se parecen entre si.

    Agregar varios estados en un solo set de personas solo es defendible si sus
    distribuciones no divergen demasiado. Esto lo hace verificable en vez de
    asumirlo: si un estado se sale del rango, se ve.
    """
    rows = []
    for geo_id, g in df.groupby("geo_id"):
        try:
            m = marginals(g)
        except ValueError:
            continue  # geografia incompleta, se reporta por ausencia
        for dim, series in m.items():
            for cat, val in series.items():
                rows.append(
                    {
                        "geo_id": geo_id,
                        "geo_name": g["geo_name"].iloc[0],
                        "dimension": dim,
                        "category": cat,
                        "share": float(val),
                    }
                )
    return pd.DataFrame(rows)


def spread_report(by_geo: pd.DataFrame) -> pd.DataFrame:
    """Rango min-max por categoria y quien marca los extremos."""
    out = []
    for (dim, cat), g in by_geo.groupby(["dimension", "category"]):
        lo = g.loc[g["share"].idxmin()]
        hi = g.loc[g["share"].idxmax()]
        out.append(
            {
                "dimension": dim,
                "category": cat,
                "min": lo["share"],
                "min_geo": lo["geo_name"],
                "max": hi["share"],
                "max_geo": hi["geo_name"],
                "rango_pp": (hi["share"] - lo["share"]) * 100,
            }
        )
    return pd.DataFrame(out).sort_values("rango_pp", ascending=False).reset_index(drop=True)


def ipf(
    targets: dict[str, pd.Series],
    seed: np.ndarray | None = None,
    max_iter: int = 200,
    tol: float = 1e-10,
) -> Joint:
    """Iterative proportional fitting sobre un arreglo (edad, sexo, hogar)."""
    shape = (len(AGE_ORDER), len(SEX_ORDER), len(HHSIZE_ORDER))
    seeded = seed is not None
    arr = np.ones(shape) if seed is None else np.array(seed, dtype=float)

    if arr.shape != shape:
        raise ValueError(f"la semilla debe tener forma {shape}, llego {arr.shape}")
    if arr.sum() <= 0:
        raise ValueError("la semilla suma cero")
    arr = arr / arr.sum()

    iterations, err = 0, float("inf")
    for iterations in range(1, max_iter + 1):
        err = 0.0
        for dim, axis in DIM_AXIS.items():
            target = targets[dim].to_numpy()
            other = tuple(a for a in range(arr.ndim) if a != axis)
            current = arr.sum(axis=other)
            err = max(err, float(np.abs(current - target).max()))
            # evita division por cero en celdas vacias
            factor = np.divide(
                target, current, out=np.zeros_like(target), where=current > 0
            )
            arr = arr * np.expand_dims(factor, axis=other)
        arr = arr / arr.sum()
        if err < tol:
            break

    return Joint(array=arr, seeded=seeded, iterations=iterations, max_error=err)


def allocate_slots(
    joint: Joint, slots: int, dims: tuple[str, ...] = ("age", "sex")
) -> pd.DataFrame:
    """Reparte los slots por resto mayor (Hare) sobre las dimensiones elegidas.

    POR QUE `dims` NO SON SIEMPRE LAS TRES:
    con 3x2x4 = 24 segmentos y 13 slots, toda celda queda con cuota menor a 1.3 y
    el reparto degenera en "un slot a cada uno de los 13 mayores". Eso no pondera
    nada, solo ordena. Para que el peso signifique algo, el numero de segmentos
    tiene que ser bastante menor que los slots. Con age x sex son 6 segmentos y
    13 slots, y ahi si aparecen asignaciones de 3 y 4 que reflejan la audiencia.

    Las dimensiones no elegidas no se tiran: se reportan como el valor modal
    condicional dentro de cada segmento, o sea el perfil mas probable, y sirven
    como atributo descriptivo de la persona.
    """
    for d in dims:
        if d not in DIM_AXIS:
            raise ValueError(f"dimension desconocida: {d}")

    keep = tuple(DIM_AXIS[d] for d in dims)
    drop = tuple(a for a in range(3) if a not in keep)

    collapsed = joint.array.sum(axis=drop) if drop else joint.array
    quota = collapsed.ravel() * slots
    base = np.floor(quota).astype(int)
    remainder = slots - base.sum()
    if remainder > 0:
        order = np.argsort(-(quota - base))
        base[order[:remainder]] += 1

    axis_names = {v: k for k, v in DIM_AXIS.items()}
    kept_orders = [DIMS[axis_names[a]] for a in keep]

    rows = []
    for flat_idx, cell in enumerate(np.ndindex(collapsed.shape)):
        row: dict[str, object] = {}
        for pos, a in enumerate(keep):
            row[axis_names[a]] = kept_orders[pos][cell[pos]]

        # valor modal de las dimensiones descartadas, condicionado a esta celda
        for a in drop:
            sl: list[object] = [slice(None)] * 3
            for pos, ka in enumerate(keep):
                sl[ka] = cell[pos]
            sub = joint.array[tuple(sl)]
            axis_in_sub = sum(1 for x in drop if x < a)
            profile = sub.sum(
                axis=tuple(i for i in range(sub.ndim) if i != axis_in_sub)
            ) if sub.ndim > 1 else sub
            row[axis_names[a]] = DIMS[axis_names[a]][int(np.argmax(profile))]
            row[f"{axis_names[a]}_modal"] = True

        row["share"] = float(collapsed.ravel()[flat_idx])
        row["exact_quota"] = float(quota[flat_idx])
        row["slots"] = int(base[flat_idx])
        rows.append(row)

    df = pd.DataFrame(rows).sort_values("share", ascending=False).reset_index(drop=True)
    df.attrs["assumption"] = joint.assumption
    df.attrs["seeded"] = joint.seeded
    df.attrs["ipf_iterations"] = joint.iterations
    df.attrs["ipf_max_error"] = joint.max_error
    df.attrs["alloc_dims"] = dims
    df.attrs["descriptive_dims"] = tuple(axis_names[a] for a in drop)
    return df


def weighting_table(
    df: pd.DataFrame,
    slots: int,
    geo_id: str | None = None,
    seed: np.ndarray | None = None,
    dims: tuple[str, ...] = ("age", "sex"),
    measured_joint: tuple[np.ndarray, str] | None = None,
) -> tuple[pd.DataFrame, dict[str, pd.Series], Joint]:
    """Los marginales se calculan siempre, porque sirven de contexto en el
    reporte aunque el conjunto venga medido de PUMS."""
    marg = marginals(df, geo_id=geo_id)
    if measured_joint is not None:
        arr, basis = measured_joint
        joint = joint_from_array(arr, basis)
    else:
        joint = ipf(marg, seed=seed)
    return allocate_slots(joint, slots, dims=dims), marg, joint
