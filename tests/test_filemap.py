"""Tests der Zuordnung hochgeladener Dateien (Issue #58): FileMap und ihre Nutzung durch die drei Anbieter.

Was alle Anbieter gemeinsam tun, steht hier einmal und läuft über den Anbieter: gleicher Inhalt gibt einen Upload, eine
beschädigte Zuordnungsdatei hindert keinen Start, ein gescheitertes Schreiben lässt die alte Datei in Ruhe. Was nur ein
Anbieter tut (wie er prüft, ob eine gemerkte Datei noch lebt), steht in test_logic.py, test_openai.py, test_claude.py.
"""
import ast
import hashlib
import json
import logging
import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import helpers
from fakes import FakeClaude, FakeGemini, FakeOpenAI

KEY_A, KEY_B = "a" * 64, "b" * 64

# Je Anbieter: Name im Protokoll, Zuordnungsdatei, Upload-Funktion, Fake-Client und die ID einer hochgeladenen Datei
# (Gemini nennt sie name, die anderen id). Die Namen der Dateien bleiben, wie sie waren: Es gibt keine Migration.
BY_PROVIDER = pytest.mark.parametrize("label, db_name, upload, fake_class, file_id", [
    pytest.param("Gemini", "pdf_files.json", "upload_file", FakeGemini, lambda f: f.name, id="gemini"),
    pytest.param("OpenAI", "openai_files.json", "upload_file_openai", FakeOpenAI, lambda f: f.id, id="openai"),
    pytest.param("Claude", "claude_files.json", "upload_file_claude", FakeClaude, lambda f: f.id, id="claude"),
])


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_map(home, name, content: bytes):
    """Legt eine Zuordnungsdatei mit genau diesem Inhalt an (auch mit einem kaputten) und liefert ihren Pfad."""
    path = home / "data" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def break_the_write(monkeypatch, app, how):
    """Lässt das Schreiben einer JSON-Datei scheitern. „halb“: Die temporäre Datei wird halb geschrieben, dann ist die
    Platte voll. „ersetzen“: Die temporäre Datei ist fertig, aber os.replace() scheitert."""
    if how == "halb":
        real_write_text = Path.write_text

        def half(self, text, *args, **kwargs):
            real_write_text(self, text[: len(text) // 2], *args, **kwargs)
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(Path, "write_text", half)
    else:
        def refuse(source, target):
            raise OSError(13, "Permission denied")

        monkeypatch.setattr(app.modules["history"], "os", SimpleNamespace(replace=refuse))


# ---------- Alle Anbieter: ein Upload je Inhalt ----------
@BY_PROVIDER
def test_upload_uploads_once_and_remembers_the_file_by_content(app, home, label, db_name, upload, fake_class, file_id):
    fake, upload = fake_class(), getattr(app, upload)
    first = upload(fake, "buch.pdf", b"PDF-A")
    second = upload(fake, "andere-bezeichnung.pdf", b"PDF-A")  # gleicher Inhalt, anderer Name
    assert fake.uploads == [b"PDF-A"] and file_id(second) == file_id(first)
    assert json.loads((home / "data" / db_name).read_text("utf-8")) == {sha(b"PDF-A"): file_id(first)}
    # Die Zuordnungen der anderen Anbieter bleiben unberührt: Es entsteht nur die Datei dieses Anbieters.
    assert sorted(p.name for p in (home / "data").glob("*_files.json")) == [db_name]


# ---------- Alle Anbieter: eine beschädigte Zuordnung blockiert keinen Start ----------
CORRUPT = [
    pytest.param(b'{"abc": "file-1", ', id="abgeschnitten"),  # die Probe aus Issue #58
    pytest.param(b'{"abc": "\xff\xfe"}', id="kein-UTF-8"),
    pytest.param(b'["kein", "Objekt"]', id="kein-Objekt"),
]


@pytest.mark.parametrize("corrupt", CORRUPT)
@BY_PROVIDER
def test_a_corrupt_map_does_not_block_the_upload_and_is_set_aside(
        app, home, caplog, label, db_name, upload, fake_class, file_id, corrupt):
    path = write_map(home, db_name, corrupt)
    fake, upload = fake_class(), getattr(app, upload)
    with caplog.at_level(logging.WARNING, logger="aibui"):
        f = upload(fake, "buch.pdf", b"PDF-A")
    assert fake.uploads == [b"PDF-A"]  # der Upload lief trotzdem
    backups = list(path.parent.glob(f"{path.stem}.defekt-*.json"))
    assert [b.read_bytes() for b in backups] == [corrupt]  # die beschädigte Datei liegt unverändert daneben
    assert json.loads(path.read_text("utf-8")) == {sha(b"PDF-A"): file_id(f)}  # und die Zuordnung ist wieder gültig
    upload(fake, "kopie.pdf", b"PDF-A")
    assert fake.uploads == [b"PDF-A"]  # die neue Zuordnung gilt: kein zweiter Upload
    warnings = [r for r in caplog.records if r.name == "aibui.filemap"]
    assert len(warnings) == 1 and warnings[0].levelno == logging.WARNING
    assert all(text in warnings[0].getMessage() for text in (label, db_name, backups[0].name))


@BY_PROVIDER
def test_with_a_corrupt_map_a_failing_upload_fails_with_the_error_of_the_provider(
        app, home, label, db_name, upload, fake_class, file_id):
    """Die Probe aus Issue #58: Der Aufruf scheiterte vorher schon am JSON der Zuordnung, bevor er den Client fragte."""
    write_map(home, db_name, b'{"abc": "file-1", ')
    fake = fake_class(upload_error=RuntimeError("Anbieter nicht erreichbar"))
    with pytest.raises(RuntimeError, match="Anbieter nicht erreichbar"):
        getattr(app, upload)(fake, "a.pdf", b"X")


# ---------- FileMap ----------
def test_a_map_without_a_file_is_empty_and_reading_creates_nothing(app, home):
    files = app.FileMap(home / "data" / "pdf_files.json", "Test")
    assert files.get(KEY_A) is None
    assert not (home / "data").exists()


def test_put_creates_the_folder_keeps_the_other_entries_and_writes_the_format_of_the_earlier_files(app, home):
    files = app.FileMap(home / "data" / "pdf_files.json", "Test")  # der Ordner data/ fehlt noch
    files.put(KEY_A, "file-1")
    files.put(KEY_B, "file-2")
    files.put(KEY_A, "file-3")  # überschreibt nur den eigenen Eintrag
    assert json.loads(files.path.read_text("utf-8")) == {KEY_A: "file-3", KEY_B: "file-2"}
    assert files.get(KEY_A) == "file-3" and files.get(KEY_B) == "file-2"


@pytest.mark.parametrize("value", [None, 5, ["file-1"], ""])
def test_an_entry_that_is_no_file_id_counts_as_not_remembered_and_is_overwritten(app, home, value):
    path = write_map(home, "pdf_files.json", json.dumps({KEY_A: value, KEY_B: "file-2"}).encode())
    files = app.FileMap(path, "Test")
    assert files.get(KEY_A) is None and files.get(KEY_B) == "file-2"
    assert not list(path.parent.glob("*.defekt-*"))  # die Datei selbst ist in Ordnung
    files.put(KEY_A, "file-3")
    assert json.loads(path.read_text("utf-8")) == {KEY_A: "file-3", KEY_B: "file-2"}


def test_a_corrupt_file_is_set_aside_once_and_named_like_the_history(app, home):
    path = write_map(home, "pdf_files.json", b"{kaputt")
    files = app.FileMap(path, "Test")
    assert files.get(KEY_A) is None
    assert files.get(KEY_A) is None  # die zweite Frage findet keine Datei mehr und sichert nichts
    names = [p.name for p in path.parent.iterdir()]
    assert len(names) == 1 and re.fullmatch(r"pdf_files\.defekt-\d+\.json", names[0]), names


def test_put_on_a_corrupt_file_sets_it_aside_and_starts_a_new_map(app, home):
    path = write_map(home, "pdf_files.json", b"{kaputt")
    app.FileMap(path, "Test").put(KEY_A, "file-1")
    assert json.loads(path.read_text("utf-8")) == {KEY_A: "file-1"}
    assert len(list(path.parent.glob("pdf_files.defekt-*.json"))) == 1


# ---------- Schreiben: atomar (der geteilte Baustein write_json) ----------
@pytest.mark.parametrize("how", ["halb", "ersetzen"])
def test_a_failing_write_of_a_map_leaves_the_old_file_unchanged(app, home, monkeypatch, how):
    files = app.FileMap(home / "data" / "pdf_files.json", "Test")
    files.put(KEY_A, "file-1")
    before = files.path.read_bytes()
    break_the_write(monkeypatch, app, how)
    with pytest.raises(OSError):
        files.put(KEY_B, "file-2")
    assert files.path.read_bytes() == before  # die alte Datei ist, wie sie war
    assert files.get(KEY_A) == "file-1" and files.get(KEY_B) is None
    assert not list(files.path.parent.glob("*.tmp"))  # und es bleibt keine halbe Datei liegen


@pytest.mark.parametrize("how", ["halb", "ersetzen"])
def test_a_failing_write_of_the_history_leaves_the_old_file_unchanged(app, home, rt, monkeypatch, how):
    app.mutate_jobs(rt.lock, lambda jobs: jobs.append({"name": "alt"}))
    before = helpers.history_path(home).read_bytes()
    break_the_write(monkeypatch, app, how)
    with pytest.raises(OSError):
        app.mutate_jobs(rt.lock, lambda jobs: jobs.append({"name": "neu"}))
    assert helpers.history_path(home).read_bytes() == before
    assert not list(helpers.history_path(home).parent.glob("*.tmp"))


def test_put_from_many_threads_loses_no_entry_and_leaves_no_temp_file(app, home):
    files = app.FileMap(home / "data" / "openai_files.json", "Test")
    keys = [f"{i:064x}" for i in range(40)]
    errors = []

    def put(i):
        try:
            files.put(keys[i], f"file-{i}")
        except Exception as e:  # ein Fehler im Thread soll den Test scheitern lassen, nicht nur eine Warnung auslösen
            errors.append(e)

    threads = [threading.Thread(target=put, args=(i,)) for i in range(len(keys))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert errors == []
    assert {key: files.get(key) for key in keys} == {key: f"file-{i}" for i, key in enumerate(keys)}
    assert not list(files.path.parent.glob("*.tmp"))


# ---------- Aufbau: JSON und Schlüssel nur in filemap.py ----------
MAP_PATHS = {"FILES_DB", "OPENAI_FILES_DB", "CLAUDE_FILES_DB"}  # die Pfade aus config.py


def touches_a_map_path(source):
    """Die Zugriffe auf einen der Pfade der Zuordnungsdateien (Name.attr), etwa FILES_DB.read_text(…)."""
    return [node.attr for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in MAP_PATHS]


def imports_hashlib(source):
    return any(isinstance(node, ast.Import) and "hashlib" in {alias.name for alias in node.names}
               for node in ast.walk(ast.parse(source)))


@pytest.mark.parametrize("module", ["gemini", "openai_batch", "claude_batch"])
def test_the_provider_modules_leave_reading_writing_and_the_key_of_the_map_to_filemap(module):
    """Issue #58: Die Anbieter-Module reichen den Pfad nur an FileMap weiter und fragen mit get() und put()."""
    source = (helpers.PACKAGE_DIR / f"{module}.py").read_text("utf-8")
    assert touches_a_map_path(source) == []
    assert not imports_hashlib(source)


def test_the_detector_of_that_test_finds_what_it_is_meant_to_find():
    assert touches_a_map_path("FILES_DB.read_text('utf-8')\nOPENAI_FILES_DB.exists()") == ["read_text", "exists"]
    assert touches_a_map_path("CLAUDE_FILES_DB.write_text(json.dumps(db))") == ["write_text"]
    assert touches_a_map_path("MAP = FileMap(FILES_DB, 'Gemini')") == []
    assert imports_hashlib("import io\nimport hashlib\n") and not imports_hashlib("from .filemap import content_key\n")
