"""Claude (nur Batch, Message Batches API): Dateien hochladen, Batch starten, Ergebnisse lesen und die Dateien
sichern, die Claude mit der Code-Ausführung erzeugt hat (Issue #43)."""
import json
import logging
import re
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import PurePath

from .artifacts import save_artifact, saved_artifact
from .config import (
    CLAUDE_CACHE_TTL,
    CLAUDE_CODE_TOOL,
    CLAUDE_FILE_MIN_LEFT,
    CLAUDE_FILE_TTL,
    CLAUDE_FILES_DB,
    DATA_DIR,
)
from .filemap import FileMap, content_key
from .files import PDF_MIME, file_info
from .logs import error_text, size_text
from .records import Entry, Row, RowFile, keyed_prompts, new_row, token_count
from .rows import as_dict, pick, sort_rows

log = logging.getLogger(__name__)

# Zeichen, die die Files API in Dateinamen ablehnt (Windows-typische Zeichen und Steuerzeichen)
FORBIDDEN_NAME_CHARS = re.compile(r'[<>:"|?*\\/\x00-\x1f]+')
# Endzustand eines Batches (processing_status der Message Batches API): Die Ergebnisse stehen erst, wenn er endet. Er
# steht im Feld done von Claude in providers.PROVIDERS (Issue #86). canceling ist keiner: danach kommt ended.
CLAUDE_DONE = frozenset({"ended"})
# Welche Datei der Files API zu welchem Inhalt gehört (data/claude_files.json, Issue #58)
CLAUDE_FILE_MAP = FileMap(CLAUDE_FILES_DB, "Claude")
# Das Schreiben in den Cache kostet bei Claude ein Vielfaches des Eingabepreises, je nach Lebensdauer der Cache-Marke
# (die App nutzt CLAUDE_CACHE_TTL, ein Test prüft, dass sie hier steht). Der Batch-Rabatt gilt zusätzlich (Issue #39).
CLAUDE_CACHE_WRITE = {"5m": D("1.25"), "1h": D("2")}
# wie bei Gemini, damit die Warnung in show_rows() greift
FINISH_REASONS = {"end_turn": "STOP", "max_tokens": "MAX_TOKENS"}
NOT_PROCESSED = {  # Ergebnisarten ohne Antwort und ohne Kosten
    "canceled": "Abgebrochen, bevor die Anfrage bearbeitet wurde (wird nicht berechnet).",
    "expired": "Abgelaufen: Der Batch erreichte das 24-Stunden-Limit, bevor die Anfrage bearbeitet wurde "
               "(wird nicht berechnet).",
}


def claude_client(api_key):
    """Claude-Client (Paket anthropic). Das Paket wird erst hier geladen: Wer nur Gemini nutzt, braucht es nicht."""
    try:
        from anthropic import Anthropic
    except ImportError as e:
        raise RuntimeError("Das Paket anthropic fehlt. Installieren: pip install -r requirements.txt") from e
    return Anthropic(api_key=api_key)


def claude_filename(name):
    """Dateiname für die Files API: Sie erlaubt 1 bis 255 Zeichen und lehnt Zeichen wie < > : " | ? * \\ / und
    Steuerzeichen ab. Verbotene Zeichen werden zu Bindestrichen, ein zu langer Name wird vor der Endung gekürzt."""
    clean = FORBIDDEN_NAME_CHARS.sub("-", name).strip() or "datei"
    if len(clean) > 255:
        ext = PurePath(clean).suffix[:20]
        clean = clean[:255 - len(ext)] + ext
    return clean


def claude_mime(name):
    """MIME-Typ, mit dem die Datei zur Files API geht: PDF und Bilder wie in file_info(), alle Textformate (auch CSV)
    als text/plain, denn nur PDF und text/plain liest Claude als Dokument. Die Funktion bildet nur ab: Ob Claude die
    Datei annimmt (Audio, Video, Word, PowerPoint und Excel nicht), prüft check_files() vor dem Hochladen
    (providers.upload_to_provider(), Issue #86). ValueError nur bei einem Typ, den die App gar nicht kennt."""
    _, mime = file_info(name)
    return mime if mime == PDF_MIME or mime.startswith("image/") else "text/plain"


def file_alive(f, now=None):
    """Lebt die Datei bei Anthropic noch mindestens CLAUDE_FILE_MIN_LEFT Sekunden? Ohne Ablaufzeit gilt sie als
    lebendig. Die Metadaten einer abgelaufenen Datei liefert die API noch eine Weile, darum genügt es nicht, dass die
    Abfrage gelingt."""
    expires = getattr(f, "expires_at", None)
    if expires is None:
        return True
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return expires - (now or datetime.now(UTC)) >= timedelta(seconds=CLAUDE_FILE_MIN_LEFT)


def upload_file_claude(client, name, data):
    """Datei in die Files API von Anthropic laden (PDF, Text und Bilder: Was Claude nicht annimmt, hat check_files()
    schon vor dem Aufruf abgelehnt, siehe claude_mime()). Gleicher Inhalt: gleiche Datei, solange sie noch lange genug
    lebt (file_alive)."""
    mime = claude_mime(name)
    key = content_key(data)
    remembered = CLAUDE_FILE_MAP.get(key)
    if remembered:
        try:
            f = client.files.retrieve_metadata(remembered)
            if file_alive(f):
                log.info("Claude: „%s“ liegt schon bei Anthropic (%s), wird wiederverwendet", name, remembered)
                return f
            log.info("Claude: Die gemerkte Datei %s zu „%s“ läuft bald ab, sie wird neu hochgeladen", remembered, name)
        except Exception as e:  # gelöscht oder aus einem anderen Workspace: neu hochladen
            log.info("Claude: Die gemerkte Datei %s zu „%s“ ist nicht abrufbar (%s), sie wird neu hochgeladen",
                     remembered, name, error_text(e))
    log.info("Claude: lade „%s“ hoch (%s, %s)", name, mime, size_text(len(data)))
    f = client.files.upload(file=(claude_filename(name), data, mime), expires_in_seconds=CLAUDE_FILE_TTL)
    log.info("Claude: „%s“ ist oben (%s)", name, f.id)
    CLAUDE_FILE_MAP.put(key, f.id)
    return f


def claude_file_part(f):
    """Block einer Messages-Anfrage für eine hochgeladene Datei: Bilder als image-Block, alles andere als
    document-Block. Die Datei steht als file_id darin."""
    kind = "image" if (getattr(f, "mime_type", None) or "").startswith("image/") else "document"
    return {"type": kind, "source": {"type": "file", "file_id": f.id}}


def claude_request(model, files, prompt, system, effort, max_out, cache=False, code=False):
    """Rumpf (params) einer Messages-Anfrage für einen Prompt. Die Dateien stehen ganz vorn, immer in derselben
    Reihenfolge: Sie bilden mit der Systemanweisung den Prefix, den alle Prompts teilen. Mit cache trägt die letzte
    Datei die Marke für den Prompt-Cache (ohne Dateien gibt es nichts zu cachen). Mit code bekommt Claude das Werkzeug
    Code-Ausführung (Issue #43) und kann Dateien erzeugen. Ohne Denktiefe („Standard“) entscheidet das Modell."""
    parts = [claude_file_part(f) for f in files]
    if cache and parts:
        parts[-1]["cache_control"] = {"type": "ephemeral", "ttl": CLAUDE_CACHE_TTL}
    parts.append({"type": "text", "text": prompt})
    params = {"model": model, "max_tokens": int(max_out), "messages": [{"role": "user", "content": parts}]}
    if system:
        params["system"] = system
    if effort != "Standard":
        params["output_config"] = {"effort": effort}
    if code:
        params["tools"] = [dict(CLAUDE_CODE_TOOL)]
    return params


def start_claude_batch(client, model, files, prompts, system, effort, max_out, cache=False, code=False):
    """Anfragen bauen (je Prompt eine), zur Kontrolle als JSONL ablegen und den Batch anlegen. Gibt (Batch-ID, Prompts
    je Schlüssel) zurück. Die Message Batches API kennt keinen Namen für den Batch, der Name bleibt lokal."""
    requests, keyed = [], keyed_prompts(prompts)
    for key, p in keyed.items():
        params = claude_request(model, files, p, system, effort, max_out, cache, code)
        requests.append({"custom_id": key, "params": params})
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / f"requests_claude_{int(time.time())}.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in requests), "utf-8")
    log.info("Claude: lege einen Batch mit %d Anfrage(n) an (Modell %s, %s)", len(requests), model,
             size_text(path.stat().st_size))
    batch = client.messages.batches.create(requests=requests)
    log.info("Claude: Batch angelegt: %s", batch.id)
    return batch.id, keyed


def claude_error_text(err):
    """Fehlerobjekt der API ({"type": "error", "error": {"type": …, "message": …}, "request_id": …}) als Text."""
    if not isinstance(err, dict):
        return str(err)
    nested = err.get("error")
    inner = nested if isinstance(nested, dict) else err
    text = ": ".join(str(inner[k]) for k in ("type", "message") if inner.get(k))
    if not text:
        return json.dumps(err, ensure_ascii=False)
    return f"{text} (request_id: {err['request_id']})" if err.get("request_id") else text


def claude_refusal_text(message):
    """Text zu einer Antwort, die das Modell abgelehnt hat (stop_reason refusal): Kategorie und Erklärung, soweit da."""
    details = message.get("stop_details") or {}
    category = f" (Kategorie: {details['category']})" if details.get("category") else ""
    return (f"Das Modell hat abgelehnt{category}"
            + (f": {details['explanation']}" if details.get("explanation") else "."))


def claude_finish(kind: str | None, stop: str | None) -> str:
    """Abschlussgrund einer Zeile, in den Wörtern von Gemini (FINISH_REASONS): nur ein erfolgreiches Ergebnis hat einen,
    sonst „unbekannt“."""
    return FINISH_REASONS.get(stop, stop.upper()) if kind == "succeeded" and stop else "unbekannt"


def claude_text(message) -> str:
    """Der Text einer Claude-Antwort: alle Textblöcke in der Reihenfolge der Antwort, ohne Denkblöcke. Steht zwischen
    zwei Textblöcken ein Werkzeugaufruf oder sein Ergebnis (server_tool_use, bash_code_execution_tool_result …, Issue
    #43), trennt sie eine Leerzeile, sonst klebte „Ich erstelle die Datei.“ an „Fertig.“. Denkblöcke trennen nicht."""
    texts, gap = [], ""
    for b in message.get("content") or []:
        kind = b.get("type") or ""
        if kind == "text":
            texts.append(gap + b.get("text", ""))
            gap = ""
        elif "tool" in kind and texts:
            gap = "\n\n"
    return "".join(texts)


def claude_file_ids(message) -> list[str]:
    """Die IDs der Dateien, die Claude mit der Code-Ausführung erzeugt hat (Issue #43), in der Reihenfolge der Antwort
    und ohne doppelte. Jeder Aufruf der Sandbox meldet in seinem Ergebnis (bash_code_execution_tool_result, darin
    bash_code_execution_result) einen Eintrag je Datei, die er in $OUTPUT_DIR ließ. Statt eines Ergebnisses kann ein
    Fehler dastehen: Er hat keine Dateien, und seinen Text nennt die Antwort selbst."""
    ids = []
    for block in message.get("content") or []:
        if block.get("type") == "bash_code_execution_tool_result":
            outputs = (block.get("content") or {}).get("content") or []
            ids += [out.get("file_id") for out in outputs]
    return list(dict.fromkeys(filter(None, ids)))


def claude_row_error(result, message, text: str, finish: str, files=None) -> str | None:
    """Fehlertext einer Ergebniszeile, None bei einer Antwort mit Text oder mit erzeugter Datei (Issue #138). Die
    Prüfungen laufen in dieser Reihenfolge: Fehler der API, Abbruch oder Ablauf (ohne Kosten), unbekannte Art des
    Ergebnisses, dann bei fehlendem Text die Ablehnung des Modells, sonst bei fehlender Datei „Keine Antwort“ mit dem
    Abschlussgrund (finish aus claude_finish())."""
    kind = result.get("type")
    if kind == "errored":
        return claude_error_text(result.get("error"))
    if kind in NOT_PROCESSED:
        return NOT_PROCESSED[kind]
    if kind != "succeeded":
        return f"Unbekanntes Ergebnis ({kind or 'ohne Art'})"
    if text:
        return None
    if message.get("stop_reason") == "refusal":
        return claude_refusal_text(message)
    return None if files else f"Keine Antwort (Abschlussgrund: {finish})"


def claude_token_counts(usage) -> tuple[int, int, int, int]:
    """Die Token einer Claude-Antwort als (Eingabe, aus dem Cache, Denken, Ausgabe). Eingabe zählt alle Eingabe-Token
    (auch die aus dem Cache gelesenen und die für den Cache geschriebenen), „aus dem Cache“ nur die gelesenen. Claude
    rechnet Denk-Token in output_tokens ein, die Ausgabe ist ohne Denken, wenn die API sie ausweist, und nie unter 0."""
    cached = pick(usage, "cache_read_input_tokens")
    think = pick(usage.get("output_tokens_details") or {}, "thinking_tokens")
    in_ = pick(usage, "input_tokens") + cached + pick(usage, "cache_creation_input_tokens")
    return in_, cached, think, max(pick(usage, "output_tokens") - think, 0)


def parse_claude_line(o, prompts) -> Row:
    """Ein Ergebnis des Claude-Batches ({"custom_id": …, "result": {"type": …}}) in eine Tabellenzeile (Row)
    überführen. Die Bausteine: claude_text() (Text), claude_finish() (Abschlussgrund), claude_row_error() (Fehlertext)
    und claude_token_counts() (Token)."""
    key = o.get("custom_id", "?")
    result = o.get("result") or {}
    message = result.get("message") or {}
    text = claude_text(message)
    finish = claude_finish(result.get("type"), message.get("stop_reason"))
    usage = message.get("usage") or {}
    in_, cached, think, out = claude_token_counts(usage)
    files: list[RowFile] = [{"id": file_id} for file_id in claude_file_ids(message)]
    return new_row(
        key=key,
        prompt=prompts.get(key, ""),
        text=text,
        model=message.get("model") or "unbekannt",
        finish=finish,
        usage=usage,
        error=claude_row_error(result, message, text, finish, files),
        in_=in_,
        cached=cached,
        think=think,
        out=out,
        files=files,
    )


def download_claude_file(client, entry_name: str, row_key: str, file_id: str) -> RowFile:
    """Eine erzeugte Datei aus der Files API holen und lokal sichern (artifacts.py). Was schon gesichert ist, fasst der
    Aufruf nicht an: Anthropic muss es nicht noch einmal liefern. Scheitert das Holen (Datei bei Anthropic gelöscht,
    Netz, Platte), kommt statt der Datei ein Eintrag mit dem Grund zurück und der Fehler ins Protokoll: Die Antwort ist
    mehr wert als ein Abbruch des ganzen Abrufs, und der nächste Abruf versucht es wieder."""
    saved = saved_artifact(entry_name, row_key, file_id)
    if saved:
        return saved
    try:
        name = client.files.retrieve_metadata(file_id).filename
        return save_artifact(entry_name, row_key, file_id, name, client.files.download(file_id).read())
    except Exception as e:
        log.warning("Claude: Die erzeugte Datei %s (%s) ließ sich nicht holen: %s", file_id, row_key, error_text(e))
        return {"id": file_id, "error": error_text(e)}


def save_claude_files(client, name: str, rows: list[Row]) -> None:
    """Die erzeugten Dateien aller Zeilen sichern: Aus dem {"id": …} des Zeilenlesers wird je Datei das RowFile mit
    Name, Pfad und Größe, oder mit dem Grund, warum es fehlt. name ist der Name des Eintrags (die Batch-ID)."""
    for r in rows:
        if "files" in r:
            r["files"] = [download_claude_file(client, name, r["key"], f["id"]) for f in r["files"]]


def fetch_claude_batch(client, j: Entry):
    """Stand eines Claude-Batches als (Status, Zeilen, Fehlertext, Modell). Erst wenn er endet (processing_status
    ended), werden die Ergebnisse geladen: Sie enthalten je Anfrage die Antwort, den Fehler oder den Hinweis auf Abbruch
    oder Ablauf. Die Message Batches API kennt keinen Fehler für den ganzen Batch, darum bleibt der Fehlertext leer. Das
    Modell steht erst in den Antworten. Mit den Ergebnissen werden die erzeugten Dateien (Issue #43) in data/artifacts/
    gesichert."""
    b = client.messages.batches.retrieve(j["name"])
    rows = None
    if b.processing_status == "ended":
        rows = sort_rows([parse_claude_line(as_dict(x), j["prompts"])
                          for x in client.messages.batches.results(j["name"])]) or None
        save_claude_files(client, j["name"], rows or [])
    model = next((r["model"] for r in rows or [] if r["model"] != "unbekannt"), None)
    return b.processing_status, rows, None, model


def cancel_claude_batch(client, j: Entry):
    """Einen Claude-Batch abbrechen (Status canceling, danach ended)."""
    client.messages.batches.cancel(j["name"])


def claude_cache_writes(usage):
    """Das Schreiben in den Cache aus den Nutzungsdaten einer Claude-Antwort als (Token, Token mal Preisfaktor).
    cache_creation trennt die Lebensdauer (fünf Minuten, eine Stunde), was darin nicht steht, zählt mit der Lebensdauer
    CLAUDE_CACHE_TTL (Issue #39 und #87)."""
    if not isinstance(usage, dict):
        return 0, D(0)
    detail = usage.get("cache_creation")
    five = token_count(detail, "ephemeral_5m_input_tokens")
    hour = token_count(detail, "ephemeral_1h_input_tokens")
    rest = max(token_count(usage, "cache_creation_input_tokens") - five - hour, 0)
    weight = (five * CLAUDE_CACHE_WRITE["5m"] + hour * CLAUDE_CACHE_WRITE["1h"]
              + rest * CLAUDE_CACHE_WRITE[CLAUDE_CACHE_TTL])
    return five + hour + rest, weight
