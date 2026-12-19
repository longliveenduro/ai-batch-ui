"""Ergebniszeilen: die Parser für Gemini (parse_line für den Batch, parse_interaction für den Hintergrund-Modus) und
die Sortierung. Die gemeinsame Zeilenform aller Modi und Anbieter ist Row in records.py: Auch die Parser für OpenAI
(parse_openai_line) und Claude (parse_claude_line) bauen ihre Zeile mit new_row()."""
import json
from collections.abc import Iterable, Iterator
from typing import Any

from .gemini_images import batch_images, interaction_images, save_images
from .records import Row, new_row


def pick(d: Any, *names: str, default: Any = 0) -> Any:
    for n in names:
        if d.get(n) is not None:
            return d[n]
    return default


def _row_error(error, text, finish, files=None):
    """Fehler der Zeile, oder Hinweis auf die fehlende Antwort, wenn weder Text noch erzeugte Datei vorliegt. Ein Bild
    ohne Begleittext ist eine Antwort (Issue #138); ein Fehler der API bleibt auch mit Datei bestehen."""
    if error:
        return error
    return None if text or files else f"Keine Antwort (finishReason: {finish})"


def join_texts(pieces: Iterable[str | None]) -> str:
    """Die Texte einer Antwort zu einem Text. None steht für einen Teil ohne Text (Code, Ergebnis des Codes, Bild, Issue
    #124): Zwischen zwei Texten trennt er sie mit einer Leerzeile, sonst klebte „Ich erstelle das Diagramm.“ an
    „Fertig.“. Ohne ihn folgt ein Text dem anderen unmittelbar (die Schritte von Long Decode setzen einen Satz fort)."""
    texts, gap = [], ""
    for piece in pieces:
        if piece is None:
            gap = "\n\n"
        else:
            texts.append(gap + piece if texts else piece)
            gap = ""
    return "".join(texts)


def parse_line(o, prompts, entry_name: str | None = None) -> Row:
    """Eine Ergebniszeile des Batches (JSONL) in eine Tabellenzeile überführen. Mit entry_name (dem Namen des
    Eintrags) sichert sie die Bilder der Code-Ausführung (Issue #124) und nennt sie in files, ohne entry_name bleiben
    sie unbeachtet. toolUsePromptTokenCount (die Ergebnisse der Code-Ausführung als Eingabe) steht nicht in
    promptTokenCount und kommt in tool (Issue #137)."""
    resp = o.get("response") or {}
    usage = pick(resp, "usageMetadata", "usage_metadata", default={})
    cand = (resp.get("candidates") or [{}])[0]
    parts = (cand.get("content") or {}).get("parts") or []
    text = join_texts(p.get("text") for p in parts if not p.get("thought"))
    reason = pick(cand, "finishReason", "finish_reason", default="unbekannt")
    key = o.get("key", "?")
    files = save_images(entry_name, key, batch_images(parts)) if entry_name else None
    return new_row(
        key=key,
        prompt=prompts.get(o.get("key"), ""),
        text=text,
        model=pick(resp, "modelVersion", "model_version", default="unbekannt"),
        finish=reason,
        usage=usage,
        error=_row_error(o.get("error"), text, reason, files),
        in_=pick(usage, "promptTokenCount", "prompt_token_count"),
        cached=pick(usage, "cachedContentTokenCount", "cached_content_token_count",
                    "totalCachedTokens", "total_cached_tokens"),
        think=pick(usage, "thoughtsTokenCount", "thoughts_token_count"),
        out=pick(usage, "candidatesTokenCount", "candidates_token_count"),
        tool=pick(usage, "toolUsePromptTokenCount", "tool_use_prompt_token_count"),
        files=files,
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


def _interaction_pieces(steps) -> Iterator[str | None]:
    """Die Texte einer Interaktion für join_texts(): je Text eines Schritts model_output der Text, je Inhalt ohne Text
    (z. B. ein Bild) und je Aufruf der Code-Ausführung und ihr Ergebnis (Issue #124) ein None."""
    for step in steps:
        kind = step.get("type") or ""
        if kind == "model_output":
            yield from (c.get("text", "") if c.get("type") == "text" else None for c in step.get("content") or ())
        elif "code_execution" in kind:
            yield None


def interaction_text(d):
    """Antworttext einer Interaktion: der Text aller Schritte vom Typ model_output, in ihrer Reihenfolge. Bei Long
    Decode kommt mit jedem Teilschritt (Hop) ein weiterer Schritt dazu, output_text enthielte nur den letzten. Ohne
    Schritte (z. B. ältere SDK-Version) gilt output_text. Steht zwischen zwei Texten Code oder ein Bild, trennt sie
    eine Leerzeile (join_texts)."""
    steps = d.get("steps")
    return join_texts(_interaction_pieces(steps)) if steps else d.get("output_text") or ""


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


def parse_interaction(o, key, prompts, entry_name: str | None = None) -> Row:
    """Eine beendete Interaktion (Interactions API, background=true) in eine Tabellenzeile (Row) überführen. Status
    completed gilt als STOP, incomplete (alle max_output_tokens verbraucht) als MAX_TOKENS, jeder andere Status
    erscheint in Großbuchstaben als Abschlussgrund. Die Token stehen in usage (bei Long Decode über alle Teilschritte:
    total_input_tokens zählt die Eingabe jedes Teilschritts erneut mit), total_tool_use_tokens steht nicht in
    total_input_tokens und kommt in tool (Issue #137). Mit entry_name sichert sie die Bilder der Code-Ausführung
    (Issue #124) und nennt sie in files, ohne entry_name bleiben sie unbeachtet."""
    d = as_dict(o)
    status = d.get("status") or "unbekannt"
    usage = d.get("usage") or {}
    text = interaction_text(d)
    finish = {"completed": "STOP", "incomplete": "MAX_TOKENS"}.get(status, status.upper())
    error = interaction_errors(d) or ("Die Interaktion ist fehlgeschlagen." if status == "failed" else "")
    files = save_images(entry_name, key, interaction_images(d.get("steps") or ())) if entry_name else None
    return new_row(
        key=key,
        prompt=prompts.get(key, ""),
        text=text,
        model=d.get("model") or "unbekannt",
        finish=finish,
        usage=usage,
        error=_row_error(error, text, finish, files),
        in_=pick(usage, "total_input_tokens", "totalInputTokens"),
        cached=pick(usage, "total_cached_tokens", "totalCachedTokens"),
        think=pick(usage, "total_thought_tokens", "totalThoughtTokens"),
        out=pick(usage, "total_output_tokens", "totalOutputTokens"),
        tool=pick(usage, "total_tool_use_tokens", "totalToolUseTokens"),
        files=files,
    )
