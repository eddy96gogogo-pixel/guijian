"""OpenAI 兼容的本地嵌入服务（CPU）：bge-small-zh-v1.5。

部署在 GPU 服务器上，端口 8003。
接口：GET /health、GET /v1/models、POST /v1/embeddings
"""
from __future__ import annotations

import os
import time

import torch
from fastapi import FastAPI
from pydantic import BaseModel
from transformers import AutoModel, AutoTokenizer

MODEL_DIR = os.environ.get("EMBED_MODEL_PATH", "/opt/agent_voice/models/bge-small-zh-v1.5")
MAX_LEN = int(os.environ.get("EMBED_MAX_LEN", "512"))

app = FastAPI(title="bge-embed-server")

_tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR)
_model = AutoModel.from_pretrained(MODEL_DIR)
_model.eval()


class EmbeddingRequest(BaseModel):
    model: str | None = "bge-small-zh-v1.5"
    input: str | list[str]


@torch.no_grad()
def _embed(texts: list[str]) -> list[list[float]]:
    batch = _tokenizer(
        texts, padding=True, truncation=True, max_length=MAX_LEN, return_tensors="pt"
    )
    outputs = _model(**batch)
    cls = outputs.last_hidden_state[:, 0]
    normed = torch.nn.functional.normalize(cls, p=2, dim=1)
    return normed.tolist()


@app.get("/health")
def health():
    return {"ok": True, "model": MODEL_DIR}


@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": "bge-small-zh-v1.5", "object": "model", "owned_by": "local"}]}


@app.post("/v1/embeddings")
def embeddings(body: EmbeddingRequest):
    texts = body.input if isinstance(body.input, list) else [body.input]
    texts = [t or " " for t in texts]
    t0 = time.time()
    vectors = _embed(texts)
    return {
        "object": "list",
        "model": body.model or "bge-small-zh-v1.5",
        "data": [
            {"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)
        ],
        "usage": {"prompt_tokens": 0, "total_tokens": 0},
        "elapsed_ms": round((time.time() - t0) * 1000),
    }
