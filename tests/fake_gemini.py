"""Ersatz für die Google-Gemini-Dienste (Files, Batches, Interactions und Namensvergabe). Kein Netzaufruf.

Die Antworten sind echte SDK-Objekte (interactions.Interaction, types.GenerateContentResponse), damit der Code im Test
dieselben Datenformen sieht wie in der Praxis. Aufrufe werden aufgezeichnet, damit Tests prüfen können, was die App
gesendet hat.
"""
import json
from pathlib import Path
from types import SimpleNamespace

from google.genai import interactions, types


class ApiError(Exception):
    """Ähnelt google.genai.errors.APIError: trägt einen HTTP-Code im Attribut code."""

    def __init__(self, code, message="Fehler"):
        super().__init__(f"{code} {message}")
        self.code = code


class ReadTimeout(Exception):
    """Ähnelt httpx.ReadTimeout, das das Gemini-SDK unverändert durchreicht: Der Text sagt nur „timed out“."""

    def __init__(self, message="timed out"):
        super().__init__(message)


class ConnectTimeout(ReadTimeout):
    """Ähnelt httpx.ConnectTimeout: Das Verbinden dauerte zu lange."""


class InteractionsError(Exception):
    """Ähnelt den Fehlern des Interactions-SDK (APIStatusError): trägt den HTTP-Code im Attribut status_code."""

    def __init__(self, status_code, message="Fehler"):
        super().__init__(f"{status_code} {message}")
        self.status_code = status_code


def image_content(mime, data):
    """Ein Bild als Inhalt einer Interaktion: (MIME-Typ, Base64) -> {"type": "image", …}."""
    return {"type": "image", "data": data, "mime_type": mime}


def make_interaction(text="Antwort", *, status="completed", interaction_id="v1_fake000001", model="gemini-4-carbon",
                     input_tokens=100, cached=0, thoughts=10, output=5, hops=1, errors=None, images=None,
                     code_images=None, text_after=None, tool_use=0):
    """Echte SDK-Interaktion (google.genai.interactions.Interaction), wie interactions.get sie liefert. Bei Long Decode
    kommt je Teilschritt (hops) ein model_output-Schritt dazu, der Text wird darauf verteilt. Ohne Text (None oder "")
    gibt es nur Denk-Schritte. Mit code_images (Liste von (MIME-Typ, Base64)) ruft das Modell die Code-Ausführung auf,
    deren Ergebnis die Bilder trägt, mit images (gleiche Form) steht ein weiterer model_output-Schritt mit Bildern
    da, text_after ist der Text danach. tool_use sind die Tool-Use-Token (total_tool_use_tokens, Issue #137): Sie
    stehen nur in den Nutzungsdaten, wenn es welche gibt. Gültig nach dem Schema des SDK, das prüft ein Test."""
    pieces = [text] if hops == 1 else [f"{text} (Teil {n})" for n in range(1, hops + 1)]
    steps = [{"type": "user_input", "content": [{"type": "text", "text": "Frage"}]},
             {"type": "thought", "signature": "sig"}]
    if text:
        steps += [{"type": "model_output", "content": [{"type": "text", "text": piece}]} for piece in pieces]
    if code_images is not None:
        steps += [{"type": "code_execution_call", "id": "call_1", "arguments": {"code": "plt.plot([1, 2])"}},
                  {"type": "code_execution_result", "call_id": "call_1",
                   "result": [image_content(*image) for image in code_images]}]
    if images is not None:
        steps.append({"type": "model_output", "content": [image_content(*image) for image in images]})
    if text_after:
        steps.append({"type": "model_output", "content": [{"type": "text", "text": text_after}]})
    payload = {"id": interaction_id, "status": status, "model": model, "created": "2026-11-12T22:00:00Z",
               "updated": "2026-11-12T22:10:00Z", "steps": steps,
               "usage": {"total_input_tokens": input_tokens, "total_cached_tokens": cached,
                         "total_output_tokens": output, "total_thought_tokens": thoughts,
                         "total_tokens": input_tokens + output + thoughts + tool_use}}
    if tool_use:
        payload["usage"]["total_tool_use_tokens"] = tool_use
    if errors:
        payload["errors"] = errors
    return interactions.Interaction.model_validate(payload)


def make_name_response(text="Name aus dem Prompt", *, thought="Überlegung"):
    """Echte SDK-Antwort (types.GenerateContentResponse) von models.generate_content, wie bei der Namensvergabe: ein
    Denk-Teil (zählt nicht zum Text) und der Text. Ohne Text (None oder "") gibt es nur den Denk-Teil, response.text
    ist dann None."""
    parts = [{"text": thought, "thought": True}] if thought else []
    if text:
        parts.append({"text": text})
    finish = "STOP" if text else "MAX_TOKENS"
    return types.GenerateContentResponse.model_validate({
        "candidates": [{"content": {"role": "model", "parts": parts}, "finish_reason": finish}]})


def _state(name):
    return SimpleNamespace(name=name) if name else None


class _Files:
    def __init__(self, parent):
        self.p = parent

    def upload(self, file, config):
        p = self.p
        if p.upload_error:
            raise p.upload_error
        if hasattr(file, "read"):  # Datei-Bytes (PDF, Bild, Text …)
            p.uploads.append(file.read())
            p.upload_mimes.append(config.mime_type)
            n = len(p.uploads)
            p.file_mimes[f"files/pdf{n}"] = config.mime_type
            return SimpleNamespace(name=f"files/pdf{n}", uri=f"https://example.test/v1beta/files/pdf{n}",
                                   state=_state(p.upload_state), mime_type=config.mime_type)
        path = Path(file)  # JSONL-Datei eines Batches
        p.jsonl_uploads.append(path)
        p.jsonl_configs.append(config)
        p.batch_requests = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
        return SimpleNamespace(name="files/jsonl1", state=None)

    def get(self, name):
        state = self.p.get_states.pop(0) if self.p.get_states else None
        if isinstance(state, Exception):
            raise state
        return SimpleNamespace(name=name, uri=f"https://example.test/v1beta/{name}", state=_state(state),
                               mime_type=self.p.file_mimes.get(name))

    def download(self, file):
        p = self.p
        lines = []
        for req in p.batch_requests:
            key = req["key"]
            parts = p.batch_parts.get(key) or [{"text": p.batch_text or f"Batch-Antwort {key}"}]
            lines.append(json.dumps({"key": key, "response": {
                "candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 100, "cachedContentTokenCount": p.batch_cached,
                                  "thoughtsTokenCount": 10, "candidatesTokenCount": 5},
                "modelVersion": "gemini-4-carbon"}}))
        return ("\n".join(lines) + "\n").encode()


class _Batches:
    def __init__(self, parent):
        self.p = parent

    def create(self, model, src, config):
        if self.p.create_error:
            raise self.p.create_error
        self.p.created_batches.append((model, src, config))
        return SimpleNamespace(name=f"batches/fake{len(self.p.created_batches):06d}")

    def get(self, name):
        self.p.get_calls += 1
        if self.p.get_error:
            raise self.p.get_error
        return SimpleNamespace(state=SimpleNamespace(name=self.p.batch_state), error=None,
                               model="models/gemini-4-carbon", dest=SimpleNamespace(file_name="files/results"))

    def cancel(self, name):
        self.p.cancelled.append(name)


class _Models:
    """models.generate_content (Namensvergabe): zeichnet jeden Aufruf auf und antwortet mit name_text (ein echtes
    SDK-Objekt) oder wirft name_error."""

    def __init__(self, parent):
        self.p = parent

    def generate_content(self, *, model, contents, config=None):
        p = self.p
        p.name_calls.append({"model": model, "contents": contents, "config": config})
        if p.name_error:
            raise p.name_error
        return make_name_response(p.name_text)


class _Interactions:
    """Interactions API (Hintergrund-Modus): create legt eine laufende Interaktion an, get liefert je nach
    interaction_results den Stand (Reihenfolge der Anlage), cancel notiert nur."""

    def __init__(self, parent):
        self.p = parent

    def create(self, **request):
        p = self.p
        n = p.interaction_create_calls
        p.interaction_create_calls += 1
        if n in p.interaction_create_errors:
            raise p.interaction_create_errors[n]
        p.interaction_requests.append(request)
        interaction_id = f"v1_fake{len(p.interaction_requests):06d}"
        p.interaction_ids.append(interaction_id)
        return make_interaction("", status="in_progress", interaction_id=interaction_id)

    def get(self, id, **kwargs):
        p = self.p
        p.interaction_gets.append(id)
        # die Nummer steckt in der ID (auch bei Einträgen, die nur im Verlauf stehen)
        n = int(id.rsplit("fake", 1)[1]) - 1
        item = p.interaction_results[n] if n < len(p.interaction_results) else {}
        if isinstance(item, Exception):
            raise item
        args = {"text": f"Hintergrund-Antwort {n + 1}", **item}
        if args.get("status") in ("in_progress", "queued") and "text" not in item:
            args["text"] = ""
        return make_interaction(interaction_id=id, **args)

    def cancel(self, id, **kwargs):
        p = self.p
        if p.interaction_cancel_error:
            raise p.interaction_cancel_error
        p.cancelled_interactions.append(id)
        return make_interaction("", status="cancelled", interaction_id=id)


class FakeGemini:
    """Ersatz für google.genai.Client.

    batch_state / get_error: Zustand bzw. Fehler von batches.get. create_error: Fehler von batches.create.
    batch_cached: Cache-Token in Batch-Ergebnissen. batch_parts: {Schlüssel: Teile der Antwort} statt des Textteils
            (z. B. mit inlineData für ein Bild der Code-Ausführung).
    upload_state / get_states: Dateizustände der Files API (z. B. "PROCESSING", Exception für „abgelaufen“).
    upload_error: Fehler von files.upload (Dateien und JSONL-Datei), z. B. ReadTimeout.
    uploads / upload_mimes: Inhalt und MIME-Typ jeder hochgeladenen Datei. files.get meldet den MIME-Typ wieder.
    interaction_results: je Interaktion (Reihenfolge der Anlage) die Argumente für make_interaction, mit denen
            interactions.get antwortet (z. B. {"status": "in_progress"}), oder eine Exception. Fehlt ein Eintrag, ist
            die Interaktion fertig. interaction_create_errors: {Nummer des create-Aufrufs ab 0: Exception}.
            interaction_cancel_error: Fehler von interactions.cancel.
    name_text / name_error: Antworttext bzw. Fehler von models.generate_content (Namensvergabe), name_calls zeichnet
            die Aufrufe auf (model, contents, config).
    """

    def __init__(self, *, batch_state="JOB_STATE_SUCCEEDED", get_error=None, batch_cached=0, batch_text=None,
                 upload_state=None, get_states=None, create_error=None, interaction_results=None,
                 interaction_create_errors=None, interaction_cancel_error=None, name_text="Name aus dem Prompt",
                 name_error=None, upload_error=None, batch_parts=None):
        self.batch_state = batch_state
        self.get_error = get_error
        self.batch_cached = batch_cached
        self.batch_text = batch_text
        self.batch_parts = dict(batch_parts or {})
        self.upload_state = upload_state
        self.upload_error = upload_error
        self.get_states = list(get_states or [])
        self.create_error = create_error
        self.client_kwargs = []  # Argumente der Client-Erzeugung (z. B. api_key)
        self.uploads, self.upload_mimes, self.file_mimes = [], [], {}
        self.jsonl_uploads, self.jsonl_configs = [], []
        self.batch_requests, self.created_batches, self.cancelled = [], [], []
        self.get_calls = 0
        self.interaction_results = list(interaction_results or [])
        self.interaction_create_errors = dict(interaction_create_errors or {})
        self.interaction_cancel_error = interaction_cancel_error
        self.interaction_create_calls = 0
        self.interaction_requests, self.interaction_ids = [], []
        self.interaction_gets, self.cancelled_interactions = [], []
        self.name_text, self.name_error, self.name_calls = name_text, name_error, []
        self.files, self.batches = _Files(self), _Batches(self)
        self.interactions, self.models = _Interactions(self), _Models(self)


def install(monkeypatch, fake):
    """Lässt google.genai.Client immer den Fake liefern."""
    import google.genai as genai

    def build_client(*args, **kwargs):
        fake.client_kwargs.append(kwargs)
        return fake

    monkeypatch.setattr(genai, "Client", build_client)
    return fake
