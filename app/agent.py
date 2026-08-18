"""Moduli di supporto per la gestione dei tool e delle risposte del modello."""

from __future__ import annotations

from typing import Any

from .audit import audit_log


def mcp_tools_to_anthropic(mcp_tools: list[Any]) -> list[dict[str, Any]]:
    """Converte i tool MCP nel formato richiesto dall’API Anthropic."""
    return [
        {
            "name": t.name,
            "description": t.description or "",
            "input_schema": t.inputSchema,
        }
        for t in mcp_tools
    ]


def mcp_result_to_text(result: Any) -> tuple[str, bool]:
    """Estrae testo da un risultato MCP e segnala se ci sono errori."""
    parts: list[str] = []
    for block in result.content:
        text = getattr(block, "text", None)
        parts.append(text if text is not None else str(block))
    return "\n".join(parts), bool(getattr(result, "isError", False))


async def call_mcp_tool_with_audit(
    mcp: Any,
    name: str,
    arguments: dict[str, Any],
    *,
    doctor_id: str | None,
    conversation_id: str | None,
    patient_id: str | None = None,
    event_id: str | None = None,
) -> tuple[Any, str, bool]:
    """Invoca un tool MCP e registra subito dopo l'esito nell'audit log.

    Ritorna (mcp_result, text, is_error) cosi' il chiamante non deve
    riparsare il risultato con `mcp_result_to_text`.
    """
    try:
        mcp_result = await mcp.call_tool(name, arguments)
    except Exception:
        audit_log(
            doctor_id,
            conversation_id,
            action_type=f"mcp_tool:{name}",
            patient_id=patient_id,
            event_id=event_id,
            outcome="error",
        )
        raise

    text, is_error = mcp_result_to_text(mcp_result)
    audit_log(
        doctor_id,
        conversation_id,
        action_type=f"mcp_tool:{name}",
        patient_id=patient_id,
        event_id=event_id,
        outcome="error" if is_error else "success",
    )
    return mcp_result, text, is_error
