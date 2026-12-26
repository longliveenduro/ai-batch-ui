"""Ersatz für OpenAI (Files API, Batch API und Responses API im Hintergrund-Modus). Nichts hier ruft das Netzwerk auf.

Die Antworten sind echte SDK-Objekte (openai.types.Batch, openai.types.FileObject, openai.types.responses.Response),
damit der Code im Test dieselben Datenformen sieht wie in der Praxis. Aufrufe werden aufgezeichnet, damit Tests prüfen
können, was die App gesendet hat.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import openai
from openai.types import Batch, FileObject
from openai.types.containers import FileListResponse
from openai.types.responses import Response

REAL_OPENAI = openai.OpenAI  # der echte Client, auch wenn install_openai() später openai.OpenAI ersetzt


class OpenAIError(Exception):
    """Ähnelt openai.APIStatusError: trägt den HTTP-Code im Attribut status_code (code ist dort ein Text oder leer)."""

    def __init__(self, status_code, message="Fehler"):
        super().__init__(f"{status_code} {message}")
        self.status_code = status_code
        self.code = None


def citation(file_id, filename, container_id="cntr_fake1"):
    """Annotation, mit der eine Antwort eine Datei des Code Interpreters nennt (Issue #127)."""
    return {"type": "container_file_citation", "file_id": file_id, "container_id": container_id, "filename": filename,
            "start_index": 0, "end_index": 0}


def code_call(container_id, n=1):
    """code_interpreter_call-Eintrag in output: Er nennt den Container der Code-Ausführung."""
    return {"type": "code_interpreter_call", "id": f"ci_fake{n}", "status": "completed", "container_id": container_id,
            "code": "print()", "outputs": None}


def make_openai_body(text="Antwort", *, status="completed", incomplete=None, input_tokens=100, cached=0, reasoning=10,
                     output=25, model="gpt-6-astra-2026-09-01", refusal=None, error=None, annotations=None,
                     containers=()):
    """Antwortrumpf einer Responses-Anfrage, wie ihn die Ausgabedatei der Batch API enthält. output zählt wie bei OpenAI
    die Denk-Token mit. annotations stehen am Ausgabetext (siehe citation()), containers sind die Container je Aufruf
    der Code-Ausführung (code_call()). Gültig nach dem Schema des SDK (openai.types.responses.Response), das prüft ein
    Test."""
    if refusal:
        content = [{"type": "refusal", "refusal": refusal}]
    else:
        content = ([{"type": "output_text", "text": text, "annotations": annotations or []}]
                   if text or annotations else [])
    return {
        "id": "resp_fake", "object": "response", "created_at": 1790000000, "status": status, "model": model,
        "output": [{"id": "rs_fake", "type": "reasoning", "summary": []},
                   *(code_call(container_id, n) for n, container_id in enumerate(containers, 1)),
                   {"id": "msg_fake", "type": "message", "role": "assistant", "status": "completed",
                    "content": content}],
        "usage": {"input_tokens": input_tokens,
                  "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": 0},
                  "output_tokens": output, "output_tokens_details": {"reasoning_tokens": reasoning},
                  "total_tokens": input_tokens + output},
        "error": error, "incomplete_details": {"reason": incomplete} if incomplete else None, "instructions": None,
        "metadata": {}, "parallel_tool_calls": True, "temperature": None, "tool_choice": "auto", "tools": [],
        "top_p": None,
    }


def make_response(text="Antwort", *, status="completed", response_id="resp_fake000001", **args):
    """Echte SDK-Antwort (openai.types.responses.Response), wie responses.retrieve sie liefert. Eine Antwort, die noch
    läuft (queued, in_progress) oder abgebrochen wurde, hat weder Ausgabe noch Token. failed trägt ein Fehlerobjekt
    (error: {code, message}). Die übrigen Argumente gehen an make_openai_body()."""
    if status in ("queued", "in_progress", "cancelled", "failed"):
        error = args.pop("error", None) or ({"code": "server_error", "message": "Interner Fehler"}
                                            if status == "failed" else None)
        body = make_openai_body(text, status=status, error=error, **args)
        body.update(output=[], usage=None)
    else:
        body = make_openai_body(text, status=status, **args)
    body.update(id=response_id, background=True, store=True)
    return Response.model_validate(body)


class _OpenAIFiles:
    def __init__(self, parent):
        self.p = parent

    def create(self, *, file, purpose, expires_after=None):
        p = self.p
        if p.upload_error:
            raise p.upload_error
        p.file_calls.append({"purpose": purpose, "expires_after": expires_after})
        if purpose == "batch":  # JSONL-Datei eines Batches (geöffnete Datei)
            p.jsonl_uploads.append(Path(file.name))
            p.batch_requests = [json.loads(line) for line in file.read().decode("utf-8").splitlines() if line.strip()]
            return FileObject(id="file-jsonl1", bytes=1, created_at=1790000000, filename=Path(file.name).name,
                              object="file", purpose="batch", status="processed")
        filename, stream, mime = file  # Datei: (Name, Bytes-Strom, MIME-Typ)
        p.uploads.append(stream.read())
        p.upload_names.append(filename)
        p.upload_mimes.append(mime)
        obj = FileObject(id=f"file-pdf{len(p.uploads)}", bytes=len(p.uploads[-1]), created_at=1790000000,
                         filename=filename, object="file", purpose=purpose, status="processed")
        p.pdf_files[obj.id] = obj
        return obj

    def retrieve(self, file_id):
        p = self.p
        if file_id in p.gone or file_id not in p.pdf_files:
            raise OpenAIError(404, "No such file")
        return p.pdf_files[file_id].model_copy(update={"status": p.file_status.get(file_id, "processed")})

    def content(self, file_id):
        p = self.p
        p.content_calls.append(file_id)
        data = p.output_bytes() if file_id == "file-out1" else p.error_bytes()
        return SimpleNamespace(read=lambda: data)


class _OpenAIBatches:
    def __init__(self, parent):
        self.p = parent

    def create(self, *, input_file_id, endpoint, completion_window, metadata=None):
        p = self.p
        if p.create_error:
            raise p.create_error
        p.created_batches.append({"input_file_id": input_file_id, "endpoint": endpoint,
                                  "completion_window": completion_window, "metadata": metadata})
        return self.batch(f"batch_fake{len(p.created_batches):06d}", "validating")

    def retrieve(self, batch_id):
        self.p.get_calls += 1
        if self.p.get_error:
            raise self.p.get_error
        return self.batch(batch_id, self.p.batch_status)

    def cancel(self, batch_id):
        self.p.cancelled.append(batch_id)
        return self.batch(batch_id, "cancelling")

    def batch(self, batch_id, status):
        p = self.p
        ended = status in ("completed", "expired", "cancelled")
        keys = [r["custom_id"] for r in p.batch_requests]
        ok = [k for k in keys if k not in p.failing]
        return Batch.model_validate({
            "id": batch_id, "object": "batch", "endpoint": "/v1/responses", "completion_window": "24h",
            "created_at": 1790000000, "input_file_id": "file-jsonl1", "status": status,
            "output_file_id": "file-out1" if ended and ok else None,
            "error_file_id": "file-err1" if ended and p.failing else None,
            "errors": {"object": "list", "data": p.batch_errors} if p.batch_errors else None,
            "model": "gpt-6-astra-2026-09-01",
            "request_counts": {"total": len(keys), "completed": len(ok), "failed": len(keys) - len(ok)},
        })


class _OpenAIResponses:
    """Responses API (Hintergrund-Modus): create legt eine wartende Antwort an (queued), retrieve liefert je nach
    response_results den Stand (Reihenfolge der Anlage), cancel notiert nur."""

    def __init__(self, parent):
        self.p = parent

    def create(self, **request):
        p = self.p
        n = p.response_create_calls
        p.response_create_calls += 1
        if n in p.response_create_errors:
            raise p.response_create_errors[n]
        p.response_requests.append(request)
        response_id = f"resp_fake{len(p.response_requests):06d}"
        p.response_ids.append(response_id)
        return make_response("", status="queued", response_id=response_id)

    def retrieve(self, response_id, **kwargs):
        p = self.p
        p.response_gets.append(response_id)
        # die Nummer steckt in der ID (auch bei Einträgen, die nur im Verlauf stehen)
        n = int(response_id.rsplit("fake", 1)[1]) - 1
        item = p.response_results[n] if n < len(p.response_results) else {}
        if isinstance(item, Exception):
            raise item
        return make_response(**{"text": f"OpenAI-Hintergrund-Antwort {n + 1}", **item}, response_id=response_id)

    def cancel(self, response_id, **kwargs):
        p = self.p
        if p.response_cancel_error:
            raise p.response_cancel_error
        p.cancelled_responses.append(response_id)
        return make_response("", status="cancelled", response_id=response_id)


class _OpenAIContainerContent:
    """containers.files.content: der Inhalt einer Datei aus dem Container des Code Interpreters (Issue #127)."""

    def __init__(self, parent):
        self.p = parent

    def retrieve(self, file_id, *, container_id):
        p = self.p
        p.container_calls.append((container_id, file_id))
        item = p.container_files.get(file_id, OpenAIError(404, "Container is expired."))
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(read=lambda: item)


class _OpenAIContainerFiles:
    """containers.files: die Dateiliste eines Containers (Issue #162) und unter content der Inhalt einer Datei."""

    def __init__(self, parent):
        self.p = parent
        self.content = _OpenAIContainerContent(parent)

    def list(self, container_id, **kwargs):
        p = self.p
        p.list_calls.append(container_id)
        item = p.container_lists.get(container_id, OpenAIError(404, "Container is expired."))
        if isinstance(item, Exception):
            raise item
        # wie in der Praxis ohne Größe: bytes war im Prüflauf zu #159 null
        return [FileListResponse.model_construct(id=file_id, bytes=None, container_id=container_id, created_at=1,
                                                 object="container.file", path=path, source=source)
                for file_id, path, source in item]


class FakeOpenAI:
    """Ersatz für openai.OpenAI (Files API, Batch API und Responses API im Hintergrund-Modus).

    batch_status: Status, den batches.retrieve meldet (validating, in_progress, completed, expired, cancelled, failed).
    get_error, create_error, upload_error: Fehler von batches.retrieve, batches.create bzw. files.create.
    batch_text, batch_cached: Antworttext und Cache-Token in der Ausgabedatei.
    failing: {Schlüssel: Fehlerobjekt} der Anfragen, die statt in der Ausgabedatei in der Fehlerdatei stehen.
    bodies: {Schlüssel: Argumente für make_openai_body} für einzelne Antworten (z. B. unvollständige).
    batch_errors: Fehler des ganzen Batches (Liste von {code, message, line}), z. B. bei Status failed.
    gone, file_status: IDs hochgeladener Dateien, die bei OpenAI fehlen (404), und abweichende Dateistatus.
    uploads, upload_names, upload_mimes: Inhalt, Name und MIME-Typ jeder hochgeladenen Datei (der Zweck steht in
            file_calls und im FileObject).
    response_results: je Antwort (Reihenfolge der Anlage) die Argumente für make_response, mit denen responses.retrieve
            antwortet (z. B. {"status": "in_progress"}), oder eine Exception. Fehlt ein Eintrag, ist die Antwort
            fertig. response_create_errors: {Nummer des create-Aufrufs ab 0: Exception}.
            response_cancel_error: Fehler von responses.cancel.
    container_files: {Datei-ID: Bytes oder Exception} der Dateien im Container. Eine Datei, die fehlt, meldet 404 wie
            ein verfallener Container. container_calls: (Container-ID, Datei-ID) je Abruf.
    container_lists: {Container-ID: [(Datei-ID, Pfad, Herkunft), …] oder Exception} der Dateilisten. Ein Container, der
            fehlt, meldet 404. list_calls: Container-ID je Abruf der Liste.
    """

    def __init__(self, *, batch_status="completed", get_error=None, create_error=None, upload_error=None,
                 batch_text=None, batch_cached=0, failing=None, bodies=None, batch_errors=None,
                 response_results=None, response_create_errors=None, response_cancel_error=None,
                 container_files=None, container_lists=None):
        self.batch_status = batch_status
        self.get_error, self.create_error, self.upload_error = get_error, create_error, upload_error
        self.batch_text, self.batch_cached = batch_text, batch_cached
        self.failing, self.bodies, self.batch_errors = dict(failing or {}), dict(bodies or {}), list(batch_errors or [])
        self.client_kwargs = []  # Argumente der Client-Erzeugung (z. B. api_key)
        self.uploads, self.upload_names, self.upload_mimes, self.pdf_files = [], [], [], {}
        self.jsonl_uploads, self.batch_requests, self.file_calls = [], [], []
        self.created_batches, self.cancelled, self.content_calls = [], [], []
        self.gone, self.file_status = set(), {}
        self.get_calls = 0
        self.response_results = list(response_results or [])
        self.response_create_errors = dict(response_create_errors or {})
        self.response_cancel_error = response_cancel_error
        self.response_create_calls = 0
        self.response_requests, self.response_ids = [], []
        self.response_gets, self.cancelled_responses = [], []
        self.container_files, self.container_calls = dict(container_files or {}), []
        self.container_lists, self.list_calls = dict(container_lists or {}), []
        self.files, self.batches, self.responses = _OpenAIFiles(self), _OpenAIBatches(self), _OpenAIResponses(self)
        self.containers = SimpleNamespace(files=_OpenAIContainerFiles(self))

    def output_bytes(self):
        lines = []
        for req in self.batch_requests:
            key = req["custom_id"]
            if key in self.failing:
                continue
            args = {"text": self.batch_text or f"OpenAI-Antwort {key}", "cached": self.batch_cached,
                    **self.bodies.get(key, {})}
            lines.append(json.dumps({"id": f"batch_req_{key}", "custom_id": key, "error": None, "response": {
                "status_code": 200, "request_id": f"req_{key}", "body": make_openai_body(**args)}}))
        return ("\n".join(lines) + "\n").encode()

    def error_bytes(self):
        lines = [json.dumps({"id": f"batch_req_{key}", "custom_id": key, "response": None, "error": error})
                 for key, error in self.failing.items()]
        return ("\n".join(lines) + "\n").encode()


def _http():
    """Die HTTP-Bibliothek des SDK: ab der Hauptversion 3 httpx2, ältere Fassungen nutzen httpx."""
    try:
        import httpx2 as httpx
    except ImportError:
        import httpx
    return httpx


def real_openai_client(handler):
    """Echter openai-Client (also der echte SDK-Code), dessen HTTP-Anfragen an handler(request) gehen statt ins Netz.
    handler liefert die Antwort, zum Beispiel mit openai_json_response()."""
    httpx = _http()
    return REAL_OPENAI(api_key="test-openai-key", http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def openai_json_response(data, status=200):
    """Eine HTTP-Antwort mit JSON-Rumpf für den Handler von real_openai_client()."""
    return _http().Response(status, json=data)


def install_openai(monkeypatch, fake):
    """Lässt openai.OpenAI immer den Fake liefern."""
    import openai

    def build_client(*args, **kwargs):
        fake.client_kwargs.append(kwargs)
        return fake

    monkeypatch.setattr(openai, "OpenAI", build_client)
    return fake
