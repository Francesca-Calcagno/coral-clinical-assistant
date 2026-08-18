"""FastAPI app: espone /query, mantiene aperta la sessione MCP per la durata del processo."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

import anthropic
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse

from .auth import AuthContext, get_auth_context
from .mcp_client import MCPClient
from .pipeline import run_query
from .schemas import QueryRequest, QueryResponse, ToolCall

load_dotenv() # carica le variabili d'ambiente da .env, incluso ANTHROPIC_API_KEY

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


@asynccontextmanager # gestisce la durata dell'app: connette MCP all'avvio, disconnette alla chiusura
async def lifespan(app: FastAPI): # verifica che ANTHROPIC_API_KEY sia presente, altrimenti solleva un errore
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY env var is required")

    mcp = MCPClient()# crea istanza MCPClient, connette al server MCP, e la salva nello stato dell'app per l'uso nelle route
    #l client MCP è l’oggetto che permette a FastAPI di comunicare con server.py.
    await mcp.connect()
    app.state.mcp = mcp
    app.state.anthropic = anthropic.AsyncAnthropic()
    try:
        yield
    finally:
        await mcp.disconnect()


app = FastAPI(
    title="SISCA Backend",
    description="Backend conversazionale per medici, integrato con MCP server SISCA.",
    version="0.1.0",
    lifespan=lifespan,
) #crea l'app FastAPI, specificando il lifespan per gestire la connessione MCP, e definisce le route per /health e /query.

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)# CORS è una regola di sicurezza del browser che controlla se un frontend, ospitato su un dominio o porta diversa, può chiamare il backend.
#IN QUESTO caso serve a permettere al frontend di comunicare con FastAPI anche se girano su indirizzi diversi
#in sviluppo puoi usare "*", in produzione meglio specificare solo il frontend autorizzato

@app.get("/health")# route di health check, utile per monitoraggio e debugging, che restituisce lo stato dell'app e info sugli strumenti MCP disponibili
async def health() -> dict:
    mcp: MCPClient = app.state.mcp
    return {
        "status": "ok",
        "mcp_tools": [t.name for t in mcp.tools],
        "tool_count": len(mcp.tools),
    }


@app.post("/query", response_model=QueryResponse)
async def query(req: QueryRequest, auth_context: AuthContext = Depends(get_auth_context)) -> QueryResponse:
    try:
        pipeline_result = await run_query(
            app.state.anthropic,
            app.state.mcp,
            req.question,
            doctor_id=auth_context.doctor_id,
            conversation_id=req.conversation_id,
        )
        answer, tool_calls, iterations, model, confidence, quality_checks = pipeline_result
    except anthropic.APIError as e:
        raise HTTPException(status_code=502, detail=f"Anthropic API error: {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    return QueryResponse(
        answer=answer,
        tool_calls=[ToolCall(**tc) for tc in tool_calls],
        iterations=iterations,
        model=model,
        confidence=confidence,
        quality_checks=quality_checks,
        **getattr(pipeline_result, "extra_response", {}),
    )


@app.get("/query/stream")
async def query_stream(
    question: str,
    conversation_id: str = "default",
    auth_context: AuthContext = Depends(get_auth_context),
) -> EventSourceResponse:
    async def event_generator() -> AsyncIterator[dict[str, str]]:
        queue: asyncio.Queue[dict[str, str] | None] = asyncio.Queue()

        async def emit_pipeline_event(
            event: str,
            message: str,
            metadata: dict[str, object] | None = None,
        ) -> None:
            payload = {"message": message}
            if metadata:
                payload["metadata"] = metadata
            await queue.put({"event": event, "data": json.dumps(payload, ensure_ascii=False)})

        async def run_pipeline() -> None:
            try:
                answer, _tool_calls, iterations, model, confidence, quality_checks = await run_query(
                    app.state.anthropic,
                    app.state.mcp,
                    question,
                    doctor_id=auth_context.doctor_id,
                    conversation_id=conversation_id,
                    emit_event=emit_pipeline_event,
                )
            except anthropic.APIError as e:
                await queue.put({
                    "event": "error",
                    "data": json.dumps({"message": f"Errore Anthropic: {e}"}, ensure_ascii=False),
                })
                await queue.put({"event": "done", "data": "true"})
                await queue.put(None)
                return
            except Exception as e:
                await queue.put({
                    "event": "error",
                    "data": json.dumps({"message": f"Errore durante l'esecuzione della query: {e}"}, ensure_ascii=False),
                })
                await queue.put({"event": "done", "data": "true"})
                await queue.put(None)
                return

            metadata = {
                "iterations": iterations,
                "model": model,
                "confidence": confidence,
                "quality_checks": quality_checks,
            }

            await queue.put({"event": "answer", "data": answer})
            await queue.put({"event": "metadata", "data": json.dumps(metadata, ensure_ascii=False)})
            await queue.put({"event": "done", "data": "true"})
            await queue.put(None)

        task = asyncio.create_task(run_pipeline())
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield event
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    return EventSourceResponse(event_generator())
