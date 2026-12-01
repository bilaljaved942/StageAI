"""Vercel function for the web demo: the AI furniture designer (Groq).

Routes (vercel.json rewrites /api/designer/* here):
  GET  /api/designer/status
  POST /api/designer/chat
Everything else in the web demo runs in the visitor's browser (see web/sw.js).
Needs the GROQ_API_KEY environment variable in the Vercel project.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("STAGEAI_WEB", "1")

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from stageai import designer  # noqa: E402

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def _err(status: int, code: str, message: str, fix: str = "") -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "fix": fix}}, status_code=status,
                        headers={"Cache-Control": "no-store"})


@app.exception_handler(designer.DesignerError)
async def _designer_err(_: Request, e: designer.DesignerError):
    return _err(e.status, e.code, e.message, e.fix)


@app.api_route("/{path:path}", methods=["GET", "POST"])
async def route(path: str, request: Request):
    last = path.rstrip("/").rsplit("/", 1)[-1]
    if last == "status" and request.method == "GET":
        if not os.environ.get("GROQ_API_KEY"):  # never try a local Ollama on the server
            st = {"available": False, "model": "", "url": "", "message": "The AI designer isn't set up on this site.",
                  "fix": "Add GROQ_API_KEY to the Vercel project settings"}
        else:
            st = await run_in_threadpool(designer.status)
        return JSONResponse(st, headers={"Cache-Control": "no-store"})
    if last == "chat" and request.method == "POST":
        if not os.environ.get("GROQ_API_KEY"):
            return _err(503, "llm_unavailable", "The AI designer isn't set up on this site.")
        body = await request.body()
        if len(body) > 64_000:
            return _err(413, "too_large", "The request is too large.")
        try:
            req = designer.ChatRequest.model_validate_json(body)
        except ValidationError as e:
            return _err(400, "invalid_data", str(e.errors()[0].get("msg", "Invalid request.")))
        out = await run_in_threadpool(designer.design, req)
        return JSONResponse(out, headers={"Cache-Control": "no-store"})
    return _err(404, "not_found", "Not found.")
