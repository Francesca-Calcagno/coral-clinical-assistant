"""Normalizzazione deterministica di espressioni temporali italiane."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
import unicodedata


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date
    label: str


def server_today(now: date | datetime | None = None) -> date:
    """Restituisce la data corrente del server, o una data fissata nei test."""
    if now is None:
        return date.today()
    if isinstance(now, datetime):
        return now.date()
    return now


def normalize_date_expression(expression: str, now: date | datetime | None = None) -> DateRange | None:
    """Converte espressioni temporali supportate in un range inclusivo."""
    today = server_today(now)
    text = _normalize_text(expression)

    if _contains(text, "ultime 24 ore", "ultima 24 ore"):
        return DateRange(today - timedelta(days=1), today, "ultime 24 ore")

    if _contains(text, "ultimi 7 giorni", "ultime 7 giorni", "ultimi sette giorni", "ultime sette giorni"):
        return DateRange(today - timedelta(days=6), today, "ultimi 7 giorni")

    if _contains(text, "settimana scorsa", "scorsa settimana"):
        start = _monday(today) - timedelta(days=7)
        return DateRange(start, start + timedelta(days=6), "settimana scorsa")

    if _contains(text, "questa settimana", "settimana corrente"):
        start = _monday(today)
        return DateRange(start, start + timedelta(days=6), "questa settimana")

    if _contains(text, "questo mese", "mese corrente"):
        start = today.replace(day=1)
        return DateRange(start, _last_day_of_month(today), "questo mese")

    if _contains(text, "domani"):
        target = today + timedelta(days=1)
        return DateRange(target, target, "domani")

    if _contains(text, "ieri"):
        target = today - timedelta(days=1)
        return DateRange(target, target, "ieri")

    if _contains(text, "oggi"):
        return DateRange(today, today, "oggi")

    return None


def _monday(value: date) -> date:
    return value - timedelta(days=value.weekday())


def _last_day_of_month(value: date) -> date:
    if value.month == 12:
        first_next_month = value.replace(year=value.year + 1, month=1, day=1)
    else:
        first_next_month = value.replace(month=value.month + 1, day=1)
    return first_next_month - timedelta(days=1)


def _normalize_text(value: str) -> str:
    lowered = _strip_accents(value.casefold())
    cleaned = re.sub(r"[^\w\s]", " ", lowered, flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _contains(text: str, *phrases: str) -> bool:
    return any(phrase in text for phrase in phrases)


def _strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return "".join(char for char in normalized if not unicodedata.combining(char))
