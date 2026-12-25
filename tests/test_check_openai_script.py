"""Tests des Prüfskripts für die Code-Ausführung von OpenAI (scripts/check_openai_code_interpreter.py, Issue #159).
Das Skript läuft ganz, mit dem echten openai-Client gegen eine nachgebaute API (real_openai_client) und mit einer Uhr,
die nur durch sleep() weiterläuft. Ob sich die echte API so verhält, zeigt erst ein Lauf des Skripts mit einem Key.
"""
import importlib.util
import io
import json

import pytest
from PIL import Image

from fakes import bytes_response, citation, make_openai_body, openai_json_response, real_openai_client
from helpers import ROOT

SCRIPT = ROOT / "scripts" / "check_openai_code_interpreter.py"
SECRET = "sk-proj-abcdefghijklmnopqrstuvwxyz"  # erfunden, darf in keinem Bericht stehen
EXPIRES_AFTER = 20 * 60


def png():
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def script(app, fake_time, monkeypatch):
    """Das Skript als Modul, mit der Uhr der Tests."""
    spec = importlib.util.spec_from_file_location("check_openai_code_interpreter", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "time", fake_time)
    return module


def answer(text, *cited, **files):
    """Eine Antwort der nachgebauten API: Text, genannte Datei-IDs und die Dateien im Container als
    ID=(Name, Herkunft, Inhalt)."""
    return {"text": text, "cited": cited, "files": files}


def good_world():
    """Alles so, wie es die Doku beschreibt: Jede erzeugte Datei ist genannt, keine sandbox:-Links."""
    pdf, sheet = ("obst.pdf", "assistant", b"%PDF-1.7"), ("obst.xlsx", "assistant", b"PK\x03\x04")
    return {
        "dateien": answer("Hier sind beide Dateien.", "f1", "f2", f1=pdf, f2=sheet),
        "diagramm": answer("Das Diagramm.", "f3", f3=("chart.png", "assistant", png())),
        "still": answer("Fertig", "f4", f4=("zahlen.csv", "assistant", b"1")),
        "upload": answer(f"/mnt/data/werte.csv, Summe 7.323. {SECRET}", u1=("werte.csv", "user", b"x")),
        "spaet": answer("Hier ist notiz.txt.", "f5", f5=("notiz.txt", "assistant", b"Hallo")),
    }


class FakeApi:
    """Die Endpunkte, die das Skript anspricht. Der Container „spaet“ verfällt 20 Minuten nach dem Start der Uhr."""

    def __init__(self, script, clock, world):
        self.clock, self.world, self.late_calls = clock, world, []
        prompts = script.PROMPTS | {"upload": script.UPLOAD_PROMPT, "spaet": script.EXPIRY_PROMPT}
        self.names = {prompt: name for name, prompt in prompts.items()}

    def response(self, name, status="completed"):
        world, container = self.world[name], f"cntr_{name}"
        notes = [citation(file_id, world["files"][file_id][0], container) for file_id in world["cited"]]
        body = make_openai_body(world["text"], status=status, annotations=notes)
        call = {"type": "code_interpreter_call", "id": "ci_1", "status": "completed", "container_id": container,
                "code": "open('/mnt/data/werte.csv')", "outputs": [{"type": "logs", "logs": "ok"}]}
        body["output"] = [] if status == "queued" else [call, *body["output"]]
        return openai_json_response(body | {"id": f"resp_{name}", "background": True, "store": True})

    def container(self, name, path):
        files = self.world[name]["files"]
        if name == "spaet":
            self.late_calls.append(self.clock.monotonic())
            if self.clock.monotonic() >= EXPIRES_AFTER:
                return openai_json_response({"error": {"message": "Container is expired."}}, 404)
        if path[-1] == "content":
            content = files[path[-2]][2]
            if content is None:  # steht in der Liste, lässt sich aber nicht holen
                return openai_json_response({"error": {"message": "No such file"}}, 404)
            return bytes_response(content)
        if path[-1] == "files":
            data = [{"id": file_id, "object": "container.file", "container_id": f"cntr_{name}", "created_at": 1,
                     "bytes": None if content is None else len(content), "path": f"/mnt/data/{filename}",
                     "source": source}
                    for file_id, (filename, source, content) in files.items()]
            return openai_json_response({"object": "list", "data": data, "has_more": False})
        return openai_json_response({"id": f"cntr_{name}", "object": "container", "name": "auto", "created_at": 1,
                                     "status": "running", "memory_limit": "1g"})

    def __call__(self, request):
        path = request.url.path.strip("/").split("/")[1:]  # ohne „v1“
        if path == ["files"]:
            return openai_json_response({"id": "file-1", "object": "file", "bytes": 1, "created_at": 1,
                                         "filename": "werte.csv", "purpose": "user_data", "status": "processed"})
        if path == ["responses"]:
            prompt = json.loads(request.content)["input"][0]["content"][-1]["text"]
            return self.response(self.names[prompt], "queued")
        if path[0] == "responses":
            return self.response(path[1].removeprefix("resp_"))
        return self.container(path[1].removeprefix("cntr_"), path)


def check(script, fake_time, home, world, wait=True):
    api = FakeApi(script, fake_time, world)
    results, findings = script.run_checks(real_openai_client(api), home, wait=wait)
    report = (home / "bericht.md").read_text("utf-8")
    return api, [status for _, status, _ in results], findings, report


def test_a_world_as_documented_passes_every_check(script, fake_time, home):
    api, statuses, findings, report = check(script, fake_time, home, good_world())
    assert statuses == [script.OK] * 4 + [script.MANUAL, script.OK, script.MANUAL] and findings == []
    assert api.late_calls and min(api.late_calls) >= EXPIRES_AFTER  # vorher rührt das Skript den Container nicht an
    assert "API beim Abruf: NotFoundError (HTTP 404)" in report and "Anzeige in der App: " in report
    assert SECRET not in report and SECRET not in (home / "roh.json").read_text("utf-8")


def test_deviations_are_found_and_named_for_the_tickets(script, fake_time, home):
    world = good_world()
    pdf, sheet = world["dateien"]["files"]["f1"], ("obst.xlsx", "assistant", None)
    world["dateien"] = answer("[PDF](sandbox:/mnt/data/obst.pdf)", "f1", f1=pdf, f2=sheet)  # Excel nicht zu holen
    world["upload"] = answer("Summe 7323", "u1", u1=("werte.csv", "user", b"x"))  # als erzeugt genannt
    api, statuses, findings, report = check(script, fake_time, home, world, wait=False)
    assert statuses == [script.DEVIATION, script.OK, script.DEVIATION, script.DEVIATION, script.OPEN,
                        script.DEVIATION, script.MANUAL]
    assert findings == ["ohne_annotation", "sandbox_links"] and api.late_calls == []
    assert "/mnt/data/obst.xlsx" in report and "sandbox:/mnt/data/obst.pdf" in report


def test_an_unnamed_file_that_the_app_saves_is_no_deviation(script, fake_time, home):
    world = good_world()
    world["still"] = answer("Fertig", f4=("zahlen.csv", "assistant", b"1"))  # ungenannt, wie im Prüflauf zu #159
    _, statuses, findings, report = check(script, fake_time, home, world, wait=False)
    assert statuses[2] == script.OK and findings == []
    assert "still: ohne Annotation, gesichert: /mnt/data/zahlen.csv" in report
