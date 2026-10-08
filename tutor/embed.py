"""Text embeddings through OpenRouter, used to map what is said to a lesson step."""

import os

import httpx
import numpy as np
from dotenv import load_dotenv

EMBED_URL = "https://openrouter.ai/api/v1/embeddings"
EMBED_MODEL = "openai/text-embedding-3-small"

load_dotenv()


def _headers() -> dict[str, str]:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set. Copy .env.example to .env and add your key.")
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _to_matrix(payload: dict) -> np.ndarray:
    if "error" in payload:
        raise RuntimeError(f"OpenRouter embeddings error: {payload['error']}")
    rows = sorted(payload["data"], key=lambda d: d["index"])
    m = np.array([r["embedding"] for r in rows], dtype=np.float32)
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def embed_many(texts: list[str]) -> np.ndarray:
    """Unit-normalised embeddings, one row per text (blocking; used by the build step)."""
    out = []
    with httpx.Client(timeout=60) as client:
        for i in range(0, len(texts), 64):
            r = client.post(EMBED_URL, headers=_headers(), json={"model": EMBED_MODEL, "input": texts[i : i + 64]})
            r.raise_for_status()
            out.append(_to_matrix(r.json()))
    return np.vstack(out)


async def embed_one(client: httpx.AsyncClient, text: str) -> np.ndarray:
    r = await client.post(EMBED_URL, headers=_headers(), json={"model": EMBED_MODEL, "input": [text]})
    r.raise_for_status()
    return _to_matrix(r.json())[0]
