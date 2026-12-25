"""OpenAI (nur Batch, Endpunkt /v1/responses): Dateien hochladen, Batch starten, Ergebnisse lesen."""
import io
import json
import logging
import time

from .config import DATA_DIR, OPENAI_ENDPOINT, OPENAI_FILE_TTL, OPENAI_FILES_DB
from .filemap import FileMap, content_key
from .files import file_info
from .logs import error_text, size_text
from .records import Entry, Row, RowFile, keyed_prompts, new_row
from .rows import parse_results, pick

log = logging.getLogger(__name__)

# Endzustände eines Batches (Status der Batch API, klein geschrieben): Ab ihnen holt fetch_openai_batch() die
# Ergebnisse, und die App fragt den Eintrag nicht mehr ab (Feld done von OpenAI in providers.PROVIDERS, Issue #86).
OPENAI_DONE = frozenset({"completed", "failed", "cancelled", "expired"})
# Welche Datei der Files API zu welchem Inhalt gehört (data/openai_files.json, Issue #58)
OPENAI_FILE_MAP = FileMap(OPENAI_FILES_DB, "OpenAI")


def openai_client(api_key):
    """OpenAI-Client. Das Paket wird erst hier geladen: Wer nur Gemini nutzt, braucht es nicht."""
    try:
        from openai import OpenAI
    except ImportError as e:
        raise RuntimeError("Das Paket openai fehlt. Installieren: pip install -r requirements.txt") from e
    return OpenAI(api_key=api_key)


def upload_file_openai(client, name, data):
    """Datei in die OpenAI Files API laden. Der Zweck folgt der Doku: Bilder mit vision (als input_image), alles andere
    mit user_data (als input_file). ValueError bei unbekanntem Typ, siehe file_info(). Gleicher Inhalt: gleiche Datei,
    solange OpenAI sie hält."""
    kind, mime = file_info(name)
    key = content_key(data)
    remembered = OPENAI_FILE_MAP.get(key)
    if remembered:
        try:
            f = client.files.retrieve(remembered)
            if getattr(f, "status", None) != "error":
                log.info("OpenAI: „%s“ liegt schon bei OpenAI (%s), wird wiederverwendet", name, remembered)
                return f
        except Exception as e:  # abgelaufen, gelöscht oder aus einem anderen Projekt: neu hochladen
            log.info("OpenAI: Die gemerkte Datei %s zu „%s“ ist nicht abrufbar (%s), sie wird neu hochgeladen",
                     remembered, name, error_text(e))
    log.info("OpenAI: lade „%s“ hoch (%s, %s)", name, mime, size_text(len(data)))
    f = client.files.create(
        file=(name, io.BytesIO(data), mime),
        purpose="vision" if kind == "image" else "user_data",
        expires_after={"anchor": "created_at", "seconds": OPENAI_FILE_TTL},
    )
    log.info("OpenAI: „%s“ ist oben (%s)", name, f.id)
    OPENAI_FILE_MAP.put(key, f.id)
    return f


def openai_file_part(f):
    """Teil einer Responses-Anfrage für eine hochgeladene Datei: Bilder (Zweck vision) als input_image, alles andere als
    input_file. Die Datei steht als file_id darin."""
    return {"type": "input_image" if f.purpose == "vision" else "input_file", "file_id": f.id}


def openai_request(model, files, prompt, system, effort, max_out):
    """Rumpf einer Responses-Anfrage für einen Prompt. Die Dateien stehen ganz vorn, immer in derselben Reihenfolge:
    identischer Prefix fürs automatische Caching."""
    parts = [openai_file_part(f) for f in files] + [{"type": "input_text", "text": prompt}]
    body = {"model": model, "input": [{"role": "user", "content": parts}], "max_output_tokens": int(max_out)}
    if system:
        body["instructions"] = system
    if effort != "Standard":
        body["reasoning"] = {"effort": effort}
    return body


def start_openai_batch(client, model, files, prompts, system, effort, max_out, label):
    """JSONL bauen (je Prompt eine Zeile), hochladen, Batch anlegen. Gibt (Batch-ID, Prompts je Schlüssel) zurück."""
    lines, keyed = [], keyed_prompts(prompts)
    for key, p in keyed.items():
        body = openai_request(model, files, p, system, effort, max_out)
        lines.append(json.dumps({"custom_id": key, "method": "POST", "url": OPENAI_ENDPOINT, "body": body},
                                ensure_ascii=False))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / f"requests_openai_{int(time.time())}.jsonl"
    path.write_text("\n".join(lines), "utf-8")
    log.info("OpenAI: lade %d Anfrage(n) als %s hoch (%s)", len(lines), path.name, size_text(path.stat().st_size))
    with path.open("rb") as f:
        jf = client.files.create(file=f, purpose="batch")
    batch = client.batches.create(input_file_id=jf.id, endpoint=OPENAI_ENDPOINT, completion_window="24h",
                                  metadata={"description": label[:512]})
    log.info("OpenAI: Batch angelegt: %s (Modell %s, Anfragen in %s)", batch.id, model, jf.id)
    return batch.id, keyed


def openai_error_text(err):
    """Fehlerobjekt der API ({"code": …, "message": …}) als Text."""
    if isinstance(err, dict):
        return ": ".join(str(err[k]) for k in ("code", "message") if err.get(k)) or json.dumps(err, ensure_ascii=False)
    return str(err)


def _message_parts(body):
    """Die Inhaltsteile aller message-Einträge in output, in der Reihenfolge der Antwort."""
    for item in body.get("output") or ():
        if item.get("type") == "message":
            yield from item.get("content") or ()


def openai_citations(body) -> dict[str, tuple[str, str]]:
    """Die Dateien des Code Interpreters, die eine Antwort nennt (Annotationen container_file_citation am Ausgabetext,
    Issue #127): je Datei-ID (Container-ID, Dateiname), in der Reihenfolge der Antwort und ohne doppelte."""
    cited: dict[str, tuple[str, str]] = {}
    for part in _message_parts(body):
        for note in part.get("annotations") or ():
            if note.get("type") == "container_file_citation":
                cited.setdefault(note["file_id"], (note["container_id"], note.get("filename") or note["file_id"]))
    return cited


def openai_containers(body) -> list[str]:
    """Die Container der Code-Ausführung einer Antwort (container_id der code_interpreter_call-Einträge, Issue #162),
    in der Reihenfolge der Antwort und jeder einmal."""
    calls = (item for item in body.get("output") or () if item.get("type") == "code_interpreter_call")
    return list(dict.fromkeys(call["container_id"] for call in calls if call.get("container_id")))


def _openai_output(body):
    """Antworttext und Ablehnung aus den message-Einträgen in output als (Text, Ablehnung)."""
    texts, refusals = [], []
    for part in _message_parts(body):
        if part.get("type") == "output_text":
            texts.append(part.get("text", ""))
        elif part.get("type") == "refusal":
            refusals.append(part.get("refusal", ""))
    return "".join(texts), " ".join(refusals).strip()


def _openai_finish(body):
    """Abschlussgrund aus status und incomplete_details: STOP und MAX_TOKENS wie bei Gemini (für show_rows())."""
    status = body.get("status")
    if not status:  # Fehlerzeile oder Fehlerrumpf statt einer Antwort
        return "unbekannt"
    if status == "incomplete":
        why = (body.get("incomplete_details") or {}).get("reason")
        return "MAX_TOKENS" if why == "max_output_tokens" else why or status
    return "STOP" if status == "completed" else status


def no_answer_text(finish):
    """Fehlertext einer Antwort ohne Text und ohne Datei."""
    return f"Keine Antwort (Abschlussgrund: {finish})"


def _openai_error(o, resp, body, text, refusal, finish, files):
    """Fehlertext einer Ergebniszeile, None bei einer Antwort mit Text oder mit erzeugter Datei (Issue #138)."""
    err = o.get("error") or body.get("error")
    if err:
        return openai_error_text(err)
    if resp.get("status_code") not in (None, 200):
        return f"HTTP {resp['status_code']}"
    if refusal and not text:
        return f"Das Modell hat abgelehnt: {refusal}"
    if not text and not files:
        return no_answer_text(finish)
    return None


def parse_openai_line(o, prompts) -> Row:
    """Eine Ergebniszeile des OpenAI-Batches (Ausgabe- oder Fehlerdatei) in eine Tabellenzeile (Row) überführen. OpenAI
    rechnet Denk-Token in output_tokens ein, die Zeile trennt sie: „Ausgabe“ ohne Denken."""
    key = o.get("custom_id", "?")
    resp = o.get("response") or {}
    body = resp.get("body") or {}
    text, refusal = _openai_output(body)
    finish = _openai_finish(body)
    usage = body.get("usage") or {}
    think = pick(usage.get("output_tokens_details") or {}, "reasoning_tokens")
    files: list[RowFile] = [{"id": file_id} for file_id in openai_citations(body)]
    return new_row(
        key=key,
        prompt=prompts.get(key, ""),
        text=text,
        model=body.get("model") or "unbekannt",
        finish=finish,
        usage=usage,
        error=_openai_error(o, resp, body, text, refusal, finish, files),
        in_=pick(usage, "input_tokens"),
        cached=pick(usage.get("input_tokens_details") or {}, "cached_tokens"),
        think=think,
        out=max(pick(usage, "output_tokens") - think, 0),
        files=files,
    )


def _batch_rows(client, b, prompts) -> list[Row] | None:
    """Die Zeilen aus Ausgabe- und Fehlerdatei eines beendeten Batches, None ohne Inhalt. Bei Ablauf oder Abbruch
    enthalten sie die bis dahin fertigen Antworten und die Fehler."""
    raw = b"\n".join(client.files.content(fid).read() for fid in (b.output_file_id, b.error_file_id) if fid)
    return parse_results(raw, prompts, parse_openai_line) if raw.strip() else None


def _batch_errors(b) -> str | None:
    """Die Fehler des ganzen Batches als Text, z. B. ein überschrittenes Token-Limit der Warteschlange, sonst None."""
    errors = []
    for e in (b.errors.data if b.errors and b.errors.data else []):
        where = f" (Zeile {e.line})" if e.line else ""
        errors.append(openai_error_text({"code": e.code, "message": e.message}) + where)
    return "; ".join(errors) or None


def fetch_openai_batch(client, j: Entry):
    """Stand eines OpenAI-Batches als (Status, Zeilen, Fehlertext, Modell). Zeilen gibt es erst in einem Endzustand."""
    b = client.batches.retrieve(j["name"])
    rows = _batch_rows(client, b, j["prompts"]) if b.status in OPENAI_DONE else None
    return b.status, rows, _batch_errors(b), b.model


def cancel_openai_batch(client, j: Entry):
    """Einen OpenAI-Batch abbrechen (Status cancelling, danach cancelled)."""
    client.batches.cancel(j["name"])
