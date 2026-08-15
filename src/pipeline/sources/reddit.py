"""Reddit: corpus de lenguaje real para la capa cualitativa de las personas.

QUE APORTA Y QUE NO
Reddit NO da demografia. Da dolores, objeciones y sobre todo el lenguaje literal
con que la gente habla de su seguro de auto. Es el insumo para llenar los huecos
que el generador de personas deja marcados a proposito.

COMO SE ASIGNA UNA CITA A UN SEGMENTO
Solo por AUTODECLARACION EXPLICITA: "I'm 34", "28F", "my wife and I", "I live
alone". Nunca por inferencia de estilo de escritura, que es adivinar con cara de
dato. Lo que no trae senal explicita queda sin asignar, y esta bien: igual sirve
como lenguaje general del nicho.

ACCESO
Reddit bloquea todo sin autenticar (403 tanto en .json como en oauth). Hace falta
una app tipo "script", gratis, en https://www.reddit.com/prefs/apps
Se usa grant_type=client_credentials: token de solo lectura, sin tu contrasena.

AVISO DE TERMINOS
La Data API de Reddit permite uso no comercial en el tier gratuito. Este uso es
investigacion de mercado para campanas pagas, o sea comercial, y eso requiere
acuerdo con Reddit. Revisalo antes de escalar el volumen o de publicar el corpus.
Para uso interno y exploratorio el volumen aqui es minimo y con rate limit sano.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import pandas as pd
import requests

from ..config import RAW_DIR
from .base import dump_json, raw_path_for, today

TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API = "https://oauth.reddit.com"
USER_AGENT = "codeswitcher-personas/0.1 (investigacion de audiencia)"

SUBREDDITS = ["Insurance", "personalfinance", "askcarsales", "financialindependence"]

QUERIES = [
    "car insurance rate increase",
    "auto insurance quote",
    "switched car insurance",
    "car insurance too expensive",
    "shopping for car insurance",
    "car insurance claim denied",
]

# Pausa entre llamadas. El limite es 100 req/min; esto se queda muy por debajo.
SLEEP_SECONDS = 1.2

# --- Extraccion de senal demografica autodeclarada ---------------------------

# El token edad+sexo va SIN espacio a proposito ("28F", no "25 f"). Con espacio
# se cuela cualquier cosa: "deductible is 25 f", "car has 50 m miles". El
# lookbehind de $ evita capturar montos tipo "$25M".
AGESEX_TIGHT = re.compile(r"(?<![$\d])\b(\d{2})([mMfF])\b")

AGE_PATTERNS = [
    re.compile(r"\bi'?m\s+(\d{2})\b", re.I),
    re.compile(r"\bi\s+am\s+(\d{2})\b", re.I),
    re.compile(r"\b(\d{2})\s*(?:yo|y/o|years?\s+old)\b", re.I),
    AGESEX_TIGHT,
    re.compile(r"\bat\s+(\d{2})\s*,", re.I),
]

# Solo autodeclaracion. Deliberadamente NO se infiere sexo a partir de "my wife"
# o "my husband": eso es inferencia disfrazada de dato y ademas asume que la
# pareja es heterosexual. Esas frases solo cuentan como senal de hogar.
SEX_PATTERNS = [
    (re.compile(r"\bi'?m\s+a\s+(?:man|guy|male)\b", re.I), "Male"),
    (re.compile(r"\bi'?m\s+a\s+(?:woman|girl|female)\b", re.I), "Female"),
]

HH_MULTI = re.compile(r"\bmy\s+(?:wife|husband|partner|spouse)\b", re.I)
HH_KIDS = re.compile(r"\bmy\s+(?:kids?|children|son|daughter|toddler|baby)\b", re.I)
HH_ALONE = re.compile(r"\b(?:i\s+live\s+alone|living\s+alone|single\s+person\s+household)\b", re.I)


def _age_bucket(age: int) -> str | None:
    if 15 <= age <= 34:
        return "15-34"
    if 35 <= age <= 64:
        return "35-64"
    if 65 <= age <= 99:
        return "65+"
    return None


def extract_signals(text: str) -> dict[str, object]:
    """Solo lo declarado. Lo ausente se devuelve como None, nunca inferido."""
    out: dict[str, object] = {
        "age_bucket": None,
        "age_raw": None,
        "sex": None,
        "hhsize_hint": None,
        "signal_count": 0,
    }
    if not text:
        return out

    for pat in AGE_PATTERNS:
        m = pat.search(text)
        if m:
            age = int(m.group(1))
            bucket = _age_bucket(age)
            if bucket:
                out["age_bucket"], out["age_raw"] = bucket, age
                break

    # el token tigh "28F" declara ambas cosas a la vez
    m = AGESEX_TIGHT.search(text)
    if m and _age_bucket(int(m.group(1))):
        out["sex"] = "Male" if m.group(2).lower() == "m" else "Female"
    else:
        for pat, label in SEX_PATTERNS:
            if pat.search(text):
                out["sex"] = label
                break

    if HH_KIDS.search(text):
        out["hhsize_hint"] = "3p+"
    elif HH_MULTI.search(text):
        out["hhsize_hint"] = "2p+"
    elif HH_ALONE.search(text):
        out["hhsize_hint"] = "1p"

    out["signal_count"] = sum(
        1 for k in ("age_bucket", "sex", "hhsize_hint") if out[k] is not None
    )
    return out


# --- Conector ----------------------------------------------------------------


def available() -> bool:
    return bool(os.getenv("REDDIT_CLIENT_ID") and os.getenv("REDDIT_CLIENT_SECRET"))


class RedditCorpus:
    name = "reddit_corpus"
    vintage = "Reddit Data API"

    def __init__(self, subreddits: list[str] | None = None, limit: int = 40):
        self.subreddits = subreddits or SUBREDDITS
        self.limit = limit

    def _token(self) -> str:
        cid = os.getenv("REDDIT_CLIENT_ID")
        secret = os.getenv("REDDIT_CLIENT_SECRET")
        if not cid or not secret:
            raise RuntimeError(
                "Faltan REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET.\n"
                "Crea una app tipo 'script' (gratis) en https://www.reddit.com/prefs/apps"
            )
        resp = requests.post(
            TOKEN_URL,
            auth=(cid, secret),
            data={"grant_type": "client_credentials"},
            headers={"User-Agent": USER_AGENT},
            timeout=30,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Reddit token fallo {resp.status_code}: {resp.text[:200]}")
        return resp.json()["access_token"]

    def _get(self, token: str, path: str, **params) -> dict | list:
        resp = requests.get(
            f"{API}{path}",
            headers={"Authorization": f"bearer {token}", "User-Agent": USER_AGENT},
            params=params,
            timeout=45,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Reddit {path} respondio {resp.status_code}: {resp.text[:200]}")
        time.sleep(SLEEP_SECONDS)
        return resp.json()

    def fetch(self, with_comments: bool = True, raw_root: Path = RAW_DIR) -> Path:
        token = self._token()
        posts: list[dict] = []
        seen: set[str] = set()

        for sub in self.subreddits:
            for q in QUERIES:
                data = self._get(
                    token,
                    f"/r/{sub}/search",
                    q=q,
                    restrict_sr=1,
                    sort="top",
                    t="year",
                    limit=self.limit,
                )
                for child in data.get("data", {}).get("children", []):
                    d = child.get("data", {})
                    if d.get("id") and d["id"] not in seen:
                        seen.add(d["id"])
                        d["_query"] = q
                        posts.append(d)

        comments: list[dict] = []
        if with_comments:
            # los mas votados primero: donde esta la senal
            top = sorted(posts, key=lambda p: p.get("score", 0), reverse=True)[:60]
            for p in top:
                try:
                    listing = self._get(
                        token, f"/comments/{p['id']}", limit=50, depth=1, sort="top"
                    )
                except RuntimeError:
                    continue
                if len(listing) < 2:
                    continue
                for child in listing[1].get("data", {}).get("children", []):
                    d = child.get("data", {})
                    if d.get("body") and d.get("body") not in ("[deleted]", "[removed]"):
                        d["_post_id"] = p["id"]
                        d["_subreddit"] = p.get("subreddit")
                        comments.append(d)

        return dump_json(
            raw_path_for(raw_root, self.name, "reddit.json"),
            {
                "vintage": self.vintage,
                "fetched_at": today(),
                "subreddits": self.subreddits,
                "queries": QUERIES,
                "posts": posts,
                "comments": comments,
            },
        )

    def normalize(self, raw_path: Path) -> pd.DataFrame:
        payload = json.loads(raw_path.read_text(encoding="utf-8"))
        rows = []

        for p in payload.get("posts", []):
            text = f"{p.get('title', '')}\n\n{p.get('selftext', '')}".strip()
            rows.append(
                {
                    "kind": "post",
                    "id": p.get("id"),
                    "subreddit": p.get("subreddit"),
                    "score": p.get("score", 0),
                    "created_utc": p.get("created_utc"),
                    "permalink": f"https://reddit.com{p.get('permalink', '')}",
                    "text": text,
                }
            )

        for c in payload.get("comments", []):
            rows.append(
                {
                    "kind": "comment",
                    "id": c.get("id"),
                    "subreddit": c.get("_subreddit"),
                    "score": c.get("score", 0),
                    "created_utc": c.get("created_utc"),
                    "permalink": f"https://reddit.com{c.get('permalink', '')}"
                    if c.get("permalink")
                    else f"https://reddit.com/comments/{c.get('_post_id')}",
                    "text": c.get("body", ""),
                }
            )

        df = pd.DataFrame(rows)
        if df.empty:
            return df

        signals = df["text"].apply(extract_signals).apply(pd.Series)
        df = pd.concat([df, signals], axis=1)
        df["as_of"] = payload["fetched_at"]
        df["vintage"] = payload["vintage"]
        df["chars"] = df["text"].str.len()
        return df.sort_values("score", ascending=False).reset_index(drop=True)
