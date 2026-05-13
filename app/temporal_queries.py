"""Query cliniche temporali risolte in modo deterministico su eventi validati."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import json
import re
import unicodedata
from typing import Any

from .date_normalizer import DateRange, normalize_date_expression, server_today


TEMPORAL_TOOL = "list_clinical_events"


@dataclass(frozen=True)
class TemporalIntent:
    name: str
    date_range: DateRange | None = None


def detect_temporal_intent(question: str, now: date | datetime | None = None) -> TemporalIntent | None:
    """Riconosce intenti temporali clinici supportati senza delegarli all'LLM."""
    text = _normalize_text(question)
    clinical = _has_any(text, "ricover", "dimess", "pazient", "ospedal")
    if not clinical:
        return None

    if _has_any(text, "ultimo", "piu recente", "piu recenti", "recenti") and "ricover" in text:
        if _has_any(text, "ricoveri piu recenti", "ricoveri recenti", "piu recenti"):
            return TemporalIntent("admissions_in_range", None)
        return TemporalIntent("latest_admission")

    if _has_any(text, "primo", "meno recente") and "ricover" in text:
        return TemporalIntent("earliest_admission")

    date_range = normalize_date_expression(text, now)

    if "dimess" in text:
        if date_range is not None:
            if date_range.start == date_range.end:
                return TemporalIntent("discharges_on_date", date_range)
            return TemporalIntent("discharges_in_range", date_range)
        return None

    if "ricover" in text:
        if _has_any(text, "ricoverato", "ricoverati") and date_range is not None and date_range.label in {"oggi", "ieri"}:
            return TemporalIntent("admissions_on_date", date_range)
        if date_range is not None:
            if date_range.start == date_range.end:
                return TemporalIntent("admissions_on_date", date_range)
            return TemporalIntent("admissions_in_range", date_range)
        if _has_any(text, "recenti", "piu recenti"):
            return TemporalIntent("admissions_in_range", None)

    return None


async def answer_temporal_query(
    mcp: Any,
    question: str,
    now: date | datetime | None = None,
) -> tuple[str, list[dict[str, Any]], float, list[str]] | None:
    """Risolve una query temporale clinica usando solo dati MCP/API validati."""
    intent = detect_temporal_intent(question, now)
    if intent is None:
        return None

    tool_calls: list[dict[str, Any]] = []
    available_tools = {getattr(tool, "name", "") for tool in getattr(mcp, "tools", [])}
    if TEMPORAL_TOOL not in available_tools:
        answer = (
            "Non posso rispondere in modo sicuro: i tool attuali non espongono una lista "
            "validata di ricoveri o eventi clinici. Servirebbe un tool come "
            "`list_clinical_events` o `list_admissions` con patient_id, nome, cognome, "
            "dateStart, dateEnd, unita operativa e motivo/diagnosi."
        )
        return answer, tool_calls, 0.0, ["Query temporale clinica bloccata: tool eventi non disponibile."]

    try:
        result = await mcp.call_tool(TEMPORAL_TOOL, {})
        records = parse_tool_result_safely(result)
        tool_calls.append({"name": TEMPORAL_TOOL, "arguments": {}, "result": json.dumps(records, ensure_ascii=False)[:1000]})
    except Exception as exc:
        answer = "Non posso rispondere in modo sicuro: gli eventi clinici non sono recuperabili dai tool attuali."
        return answer, tool_calls, 0.0, [f"Query temporale clinica bloccata: errore recupero eventi ({exc})."]

    admissions = [_compact_event(record) for record in records]
    admissions = [record for record in admissions if record.get("dateStart")]

    if intent.name == "latest_admission":
        selected = sorted(admissions, key=lambda item: _parse_datetime(item["dateStart"]), reverse=True)[:1]
        return _single_answer(selected, "ultimo paziente ricoverato"), tool_calls, 1.0, ["Query temporale clinica risolta deterministicamente."]

    if intent.name == "earliest_admission":
        selected = sorted(admissions, key=lambda item: _parse_datetime(item["dateStart"]))[:1]
        return _single_answer(selected, "primo paziente ricoverato"), tool_calls, 1.0, ["Query temporale clinica risolta deterministicamente."]

    if intent.name == "admissions_on_date":
        target_range = intent.date_range or DateRange(server_today(now), server_today(now), "oggi")
        if target_range.label == "oggi" and _asks_currently_admitted(question):
            selected = [record for record in admissions if _is_active_on(record, target_range.start)]
            return _list_answer(selected, f"pazienti ricoverati oggi ({target_range.start.isoformat()})"), tool_calls, 1.0, ["Query temporale clinica risolta deterministicamente."]
        selected = [record for record in admissions if _date_in_range(_parse_datetime(record["dateStart"]).date(), target_range)]
        return _list_answer(selected, f"ricoveri del {target_range.start.isoformat()}"), tool_calls, 1.0, ["Query temporale clinica risolta deterministicamente."]

    if intent.name == "discharges_on_date":
        target_range = intent.date_range or DateRange(server_today(now), server_today(now), "oggi")
        selected = [record for record in admissions if record.get("dateEnd") and _date_in_range(_parse_datetime(record["dateEnd"]).date(), target_range)]
        return _list_answer(selected, f"dimessi del {target_range.start.isoformat()}"), tool_calls, 1.0, ["Query temporale clinica risolta deterministicamente."]

    if intent.name == "admissions_in_range":
        target_range = intent.date_range
        selected = list(admissions)
        if target_range is not None:
            selected = [record for record in selected if _date_in_range(_parse_datetime(record["dateStart"]).date(), target_range)]
        selected = sorted(selected, key=lambda item: _parse_datetime(item["dateStart"]), reverse=True)
        label = f"ricoveri in {target_range.label} ({target_range.start.isoformat()} - {target_range.end.isoformat()})" if target_range else "ricoveri piu recenti"
        return _list_answer(selected[:10], label), tool_calls, 1.0, ["Query temporale clinica risolta deterministicamente."]

    if intent.name == "discharges_in_range":
        target_range = intent.date_range
        selected = [record for record in admissions if record.get("dateEnd")]
        if target_range is not None:
            selected = [record for record in selected if _date_in_range(_parse_datetime(record["dateEnd"]).date(), target_range)]
        selected = sorted(selected, key=lambda item: _parse_datetime(item["dateEnd"]), reverse=True)
        label = f"dimissioni in {target_range.label} ({target_range.start.isoformat()} - {target_range.end.isoformat()})" if target_range else "dimissioni recenti"
        return _list_answer(selected[:10], label), tool_calls, 1.0, ["Query temporale clinica risolta deterministicamente."]

    return None


def parse_tool_result_safely(result: Any) -> list[dict[str, Any]]:
    """Estrae record evento da risultati MCP list/dict, wrapper o testo JSON misto."""
    if getattr(result, "isError", False):
        raise ValueError("tool eventi ha restituito errore")

    if isinstance(result, list):
        return _records_from_value(result)
    if isinstance(result, dict):
        return _records_from_value(result)
    if isinstance(result, str):
        return _records_from_text(result)

    content = getattr(result, "content", None)
    if content is None:
        raise ValueError("formato risultato eventi non supportato")

    records: list[dict[str, Any]] = []
    text_parts: list[str] = []
    for block in content:
        if isinstance(block, list | dict):
            records.extend(_records_from_value(block))
            continue
        text = getattr(block, "text", None)
        if isinstance(text, str):
            text_parts.append(text)
            continue
        if isinstance(block, str):
            text_parts.append(block)

    if text_parts:
        records.extend(_records_from_text("\n".join(text_parts)))

    if not records:
        raise ValueError("nessun evento clinico parsabile nel risultato tool")
    return records


def _records_from_text(raw: str) -> list[dict[str, Any]]:
    text = raw.strip()
    if not text:
        raise ValueError("risultato eventi vuoto")

    try:
        return _records_from_value(json.loads(text))
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    index = 0
    values: list[Any] = []
    while index < len(text):
        while index < len(text) and not _json_value_starts(text[index]):
            index += 1
        if index >= len(text):
            break
        try:
            value, next_index = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            index += 1
            continue
        values.append(value)
        index = next_index

    records: list[dict[str, Any]] = []
    for value in values:
        records.extend(_records_from_value(value, allow_empty=True))

    if not records:
        raise ValueError("risultato eventi non parsabile come JSON")
    return records


def _records_from_value(value: Any, allow_empty: bool = False) -> list[dict[str, Any]]:
    if isinstance(value, list):
        records = [item for item in value if isinstance(item, dict)]
        if records or allow_empty:
            return records
        raise ValueError("lista eventi priva di record validi")

    if isinstance(value, dict):
        wrapped = _unwrap_records(value)
        if wrapped is not None:
            return _records_from_value(wrapped, allow_empty=allow_empty)
        if _looks_like_event_record(value):
            return [value]
        if allow_empty:
            return []
        raise ValueError("wrapper eventi privo di lista riconosciuta")

    if isinstance(value, str):
        return _records_from_text(value)

    if allow_empty:
        return []
    raise ValueError("tipo risultato eventi non supportato")


def _unwrap_records(value: dict[str, Any]) -> Any | None:
    for key in ("events", "clinical_events", "admissions", "data", "result", "records", "items"):
        candidate = value.get(key)
        if isinstance(candidate, list):
            return candidate
        if isinstance(candidate, dict):
            nested = _unwrap_records(candidate)
            if nested is not None:
                return nested
            if _looks_like_event_record(candidate):
                return [candidate]
    content = value.get("content")
    if isinstance(content, list):
        return content
    return None


def _looks_like_event_record(value: dict[str, Any]) -> bool:
    return bool(
        value.get("dateStart")
        or value.get("patient_id")
        or value.get("patientId")
        or (isinstance(value.get("content"), dict) and isinstance(value["content"].get("event"), dict))
    )


def _json_value_starts(char: str) -> bool:
    return char in '[{"-0123456789tnf'


def _compact_event(record: dict[str, Any]) -> dict[str, Any]:
    content = record.get("content") if isinstance(record.get("content"), dict) else record
    event = content.get("event", content)
    patient = content.get("patient", record)
    diagnosis = event.get("diagnosis")
    diagnosis_primary = diagnosis.get("primary") if isinstance(diagnosis, dict) else event.get("diagnosis_primary")
    return {
        "patient_id": record.get("patient_id") or patient.get("internalId") or event.get("patientId") or patient.get("id"),
        "name": record.get("name") or patient.get("name"),
        "surname": record.get("surname") or patient.get("surname"),
        "dateStart": record.get("dateStart") or event.get("dateStart"),
        "dateEnd": record.get("dateEnd") or event.get("dateEnd"),
        "uoDescription": record.get("uoDescription") or event.get("uoDescription"),
        "diagnosis_primary": record.get("diagnosis_primary") or diagnosis_primary,
        "eventReason": record.get("eventReason") or event.get("eventReason"),
    }


def _single_answer(records: list[dict[str, Any]], label: str) -> str:
    if not records:
        return f"Non risultano dati disponibili per {label}."
    record = records[0]
    article = "L'" if label.startswith(("ultimo", "earliest")) else "Il "
    return f"{article}{label} e {record['name']} {record['surname']} ({record['patient_id']}), ricoverato il {record['dateStart']} in {record.get('uoDescription') or 'unita operativa non disponibile'} per {record.get('eventReason') or record.get('diagnosis_primary') or 'motivo non disponibile'}."


def _list_answer(records: list[dict[str, Any]], label: str) -> str:
    if not records:
        return f"Non risultano {label} nei dati disponibili."
    lines = [f"Risultano {len(records)} {label}:"]
    for record in records:
        date_value = record.get("dateEnd") or record.get("dateStart")
        reason = record.get("eventReason") or record.get("diagnosis_primary") or "motivo non disponibile"
        lines.append(f"- {record.get('name')} {record.get('surname')} ({record.get('patient_id')}), {date_value}, {record.get('uoDescription') or 'UO non disponibile'}, {reason}.")
    return "\n".join(lines)


def _is_active_on(record: dict[str, Any], target: date) -> bool:
    start = _parse_datetime(record["dateStart"]).date()
    end_raw = record.get("dateEnd")
    end = _parse_datetime(end_raw).date() if end_raw else None
    return start <= target and (end is None or end >= target)


def _date_in_range(value: date, date_range: DateRange) -> bool:
    return date_range.start <= value <= date_range.end


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _asks_currently_admitted(question: str) -> bool:
    text = _normalize_text(question)
    return _has_any(text, "chi e ricoverato oggi", "chi è ricoverato oggi", "ricoverati oggi")


def _normalize_text(value: str) -> str:
    lowered = _strip_accents(value.casefold())
    cleaned = re.sub(r"[^\w\s]", " ", lowered, flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _has_any(text: str, *needles: str) -> bool:
    return any(needle in text for needle in needles)


def _strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return "".join(char for char in normalized if not unicodedata.combining(char))
