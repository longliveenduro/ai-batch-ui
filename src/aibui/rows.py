"""Ergebniszeilen: die Parser für Gemini (parse_line für den Batch, parse_interaction für den Hintergrund-Modus) und
die Sortierung. Die gemeinsame Zeilenform aller Modi und Anbieter ist Row in records.py: Auch die Parser für OpenAI
(parse_openai_line) und Claude (parse_claude_line) bauen ihre Zeile mit new_row()."""
import json
from typing import Any

from .records import Row, new_row


def pick(d: Any, *names: str, default: Any = 0) -> Any:
    for n in names:
        if d.get(n) is not None:
            return d[n]
    return default


def _row_error(error, text, finish):
    """Fehler der Zeile, oder Hinweis auf die fehlende Antwort, wenn kein Text vorliegt."""
    if error:
        return error
    return None if text else f"Keine Antwort (finishReason: {finish})"


def parse_line(o, prompts) -> Row:
    """Eine Ergebniszeile des Batches (JSONL) in eine Tabellenzeile überführen."""
    resp = o.get("response") or {}
    usage = pick(resp, "usageMetadata", "usage_metadata", default={})
    cand = (resp.get("candidates") or [{}])[0]
    parts = (cand.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    reason = pick(cand, "finishReason", "finish_reason", default="unbekannt")
    return new_row(
        key=o.get("key", "?"),
        prompt=prompts.get(o.get("key"), ""),
        text=text,
        model=pick(resp, "modelVersion", "model_version", default="unbekannt"),
        finish=reason,
        usage=usage,
        error=_row_error(o.get("error"), text, reason),
        in_=pick(usage, "promptTokenCount", "prompt_token_count"),
        cached=pick(usage, "cachedContentTokenCount", "cached_content_token_count",
                    "totalCachedTokens", "total_cached_tokens"),
        think=pick(usage, "thoughtsTokenCount", "thoughts_token_count"),
        out=pick(usage, "candidatesTokenCount", "candidates_token_count"),
    )


def sort_rows(rows: list[Row]) -> list[Row]:
    """Zeilen nach der Nummer im Schlüssel ordnen (prompt-1, prompt-2, …). Ein Schlüssel ohne Nummer steht vorn."""
    def num(r: Row) -> int:
        suffix = r["key"].rsplit("-", 1)[-1]
        return int(suffix) if suffix.isdigit() else 0
    return sorted(rows, key=num)


def parse_results(raw, prompts, parse=parse_line) -> list[Row]:
    return sort_rows([parse(json.loads(line), prompts) for line in raw.decode("utf-8").splitlines() if line.strip()])


def as_dict(obj):
    """SDK-Objekt (pydantic) oder dict als dict. Ein dict ohne leere Felder ist unabhängiger von Klassen und Version."""
    if isinstance(obj, dict):
        return obj
    dump = getattr(obj, "model_dump", None)
    return dump(mode="json", exclude_none=True) if dump else {}


def interaction_text(d):
    """Antworttext einer Interaktion: der Text aller Schritte vom Typ model_output, in ihrer Reihenfolge. Bei Long
    Decode kommt mit jedem Teilschritt (Hop) ein weiterer Schritt dazu, output_text enthielte nur den letzten. Ohne
    Schritte (z. B. ältere SDK-Version) gilt output_text."""
    steps = d.get("steps")
    if not steps:
        return d.get("output_text") or ""
    parts = [
        c.get("text", "")
        for step in steps if step.get("type") == "model_output"
        for c in step.get("content") or () if c.get("type") == "text"
    ]
    return "".join(parts)


def _error_text(err) -> str:
    """Text eines einzelnen Fehlereintrags (dict mit message/code oder beliebiger Wert)."""
    if isinstance(err, dict):
        err = err.get("message") or err.get("code")
    return str(err or "")


def interaction_errors(d):
    """Fehlermeldungen einer Interaktion als ein Text: Fehlerliste der Interaktion und Fehler einzelner Schritte."""
    found = list(d.get("errors") or ())
    found.extend(s["error"] for s in d.get("steps") or () if s.get("error"))
    return "; ".join(dict.fromkeys(filter(None, map(_error_text, found))))


def parse_interaction(o, key, prompts) -> Row:
    """Eine beendete Interaktion (Interactions API, background=true) in eine Tabellenzeile (Row) überführen. Status
    completed gilt als STOP, incomplete (alle max_output_tokens verbraucht) als MAX_TOKENS, jeder andere Status
    erscheint in Großbuchstaben als Abschlussgrund. Die Token stehen in usage (bei Long Decode über alle Teilschritte:
    total_input_tokens zählt die Eingabe jedes Teilschritts erneut mit)."""
    d = as_dict(o)
    status = d.get("status") or "unbekannt"
    usage = d.get("usage") or {}
    text = interaction_text(d)
    finish = {"completed": "STOP", "incomplete": "MAX_TOKENS"}.get(status, status.upper())
    error = interaction_errors(d) or ("Die Interaktion ist fehlgeschlagen." if status == "failed" else "")
    return new_row(
        key=key,
        prompt=prompts.get(key, ""),
        text=text,
        model=d.get("model") or "unbekannt",
        finish=finish,
        usage=usage,
        error=_row_error(error, text, finish),
        in_=pick(usage, "total_input_tokens", "totalInputTokens"),
        cached=pick(usage, "total_cached_tokens", "totalCachedTokens"),
        think=pick(usage, "total_thought_tokens", "totalThoughtTokens"),
        out=pick(usage, "total_output_tokens", "totalOutputTokens"),
    )
