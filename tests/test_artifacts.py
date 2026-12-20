"""Tests von artifacts.py (Issue #43): Was ein Modell als Datei erzeugt, wird lokal in data/artifacts/ gesichert,
wiedergefunden und mit dem Eintrag gelöscht. Nichts davon braucht einen Anbieter oder ein Netz. Dazu is_image() (Issue
#132): Welche Dateien die Oberfläche als Vorschau zeigt.

Der Pfad einer Datei steht im Verlauf (data/batch_jobs.json), den jemand von Hand ändern kann, und der Name der Datei
kommt vom Modell. Darum prüfen die Tests vor allem, dass nichts aus data/artifacts/ herausführt.
"""
import logging

import pytest


def folder_of(home):
    return home / "data" / "artifacts"


# ---------- Namen ----------
@pytest.mark.parametrize("name, expected", [
    ("Bericht.xlsx", "Bericht.xlsx"),
    ("Übersicht für Q3.pdf", "Übersicht für Q3.pdf"),  # Umlaute und Leerzeichen bleiben
    ("a/b\\c", "a-b-c"),
    ("../../etc/passwd", "..-..-etc-passwd"),  # ein einziger Name, kein Weg aus dem Ordner
    ('x<>:"|?*y', "x-y"),
    ("tab\tname", "tab-name"),
    ("batches/abc123", "batches-abc123"),  # so heißen Einträge von Gemini
    ("/", "-"),
    ("<>", "-"),
])
def test_safe_part_replaces_what_a_file_system_refuses_and_every_path_separator(app, name, expected):
    assert app.safe_part(name, "fallback") == expected


@pytest.mark.parametrize("name", ["", " ", "   ", ".", "..", "..."])
def test_safe_part_never_returns_an_empty_name_or_one_made_of_dots(app, name):
    assert app.safe_part(name, "fallback") == "fallback"


def test_safe_part_cuts_a_long_name_before_the_extension_and_keeps_the_extension(app):
    cut = app.safe_part("a" * 300 + ".xlsx", "x")
    assert len(cut) == app.MAX_PART and cut.endswith("a.xlsx")
    odd = app.safe_part("b" * 200 + "." + "e" * 50, "x")  # eine übergroße Endung wird auch gekürzt
    assert len(odd) == app.MAX_PART and odd.startswith("b")


def test_the_folder_of_a_file_lies_under_data_artifacts_for_any_name(app, home):
    root = folder_of(home)
    assert app.ARTIFACTS_DIR == root
    assert app.artifact_folder("msgbatch_1", "prompt-2", "file_a") == root / "msgbatch_1" / "prompt-2" / "file_a"
    for hostile in ("..", "../..", "/etc", "a/../..", ""):
        folder = app.artifact_folder(hostile, hostile, hostile)
        assert folder.resolve().is_relative_to(root.resolve()) and folder != root, hostile


# ---------- Sichern ----------
def test_save_artifact_writes_the_file_and_returns_its_record(app, home):
    saved = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"DATEN")
    assert saved == {"id": "file_a", "name": "Bericht.xlsx", "size": 5,
                     "path": "artifacts/msgbatch_1/prompt-1/file_a/Bericht.xlsx"}
    assert (home / "data" / saved["path"]).read_bytes() == b"DATEN"
    assert not list(folder_of(home).rglob("*.tmp"))  # keine temporäre Datei bleibt liegen


def test_save_artifact_keeps_two_files_of_the_same_name_apart_by_their_ids(app, home):
    first = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "bericht.pdf", b"ERSTE")
    second = app.save_artifact("msgbatch_1", "prompt-1", "file_b", "bericht.pdf", b"ZWEITE")
    assert first["path"] != second["path"]
    assert (home / "data" / first["path"]).read_bytes() == b"ERSTE"
    assert (home / "data" / second["path"]).read_bytes() == b"ZWEITE"


def test_save_artifact_cleans_a_name_that_would_leave_the_folder(app, home):
    saved = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "../../../boese.txt", b"X")
    assert saved["name"] == "..-..-..-boese.txt"
    assert (home / "data" / saved["path"]).read_bytes() == b"X"
    assert not (home / "boese.txt").exists() and not (home / "data" / "boese.txt").exists()


def test_a_failing_write_leaves_neither_a_half_file_nor_a_temporary_one(app, home, monkeypatch):
    def boom(src, dst):
        raise OSError("Platte voll")

    monkeypatch.setattr(app.modules["artifacts"].os, "replace", boom)
    with pytest.raises(OSError, match="Platte voll"):
        app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"DATEN")
    monkeypatch.undo()
    assert not [p for p in folder_of(home).rglob("*") if p.is_file()]
    assert app.saved_artifact("msgbatch_1", "prompt-1", "file_a") is None  # und es gilt nicht als gesichert


def test_two_saves_of_the_same_file_never_share_a_temporary_file(app, home, monkeypatch):
    """Zwei Tabs rufen zugleich ab: Beide schreiben dieselbe Datei. Hätten sie eine gemeinsame temporäre Datei, fände
    der zweite os.replace() sie nicht mehr, und der Abruf meldete einen Fehler für eine Datei, die längst da ist."""
    real, sources = app.modules["artifacts"].os.replace, []

    def spy(src, dst):
        sources.append(src.name)
        return real(src, dst)

    monkeypatch.setattr(app.modules["artifacts"].os, "replace", spy)
    first = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"DATEN")
    second = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"DATEN")
    assert first == second and len(set(sources)) == 2 and all(name.endswith(".tmp") for name in sources)
    assert not list(folder_of(home).rglob("*.tmp"))


def test_saving_is_logged_with_name_size_and_id_but_without_the_content(app, caplog):
    with caplog.at_level(logging.INFO, logger="aibui"):
        app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"GEHEIMER INHALT")
    lines = [r.getMessage() for r in caplog.records if r.name == "aibui.artifacts"]
    assert lines == ["Erzeugte Datei Bericht.xlsx gesichert (15 B, ID file_a)."]


# ---------- Wiederfinden ----------
def test_saved_artifact_finds_a_file_that_is_already_there_and_nothing_else(app):
    assert app.saved_artifact("msgbatch_1", "prompt-1", "file_a") is None
    saved = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"DATEN")
    assert app.saved_artifact("msgbatch_1", "prompt-1", "file_a") == saved
    assert app.saved_artifact("msgbatch_1", "prompt-1", "file_b") is None  # andere ID
    assert app.saved_artifact("msgbatch_1", "prompt-2", "file_a") is None  # andere Zeile
    assert app.saved_artifact("msgbatch_2", "prompt-1", "file_a") is None  # anderer Eintrag


def test_artifact_file_returns_the_path_of_a_saved_file(app, home):
    saved = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"DATEN")
    path = app.artifact_file(saved)
    assert path == (home / "data" / saved["path"]).resolve() and path.read_bytes() == b"DATEN"


def test_artifact_file_is_none_for_a_failed_download_and_for_a_file_that_was_deleted(app, home):
    assert app.artifact_file({"id": "file_a", "error": "404 File not found"}) is None
    saved = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"DATEN")
    (home / "data" / saved["path"]).unlink()
    assert app.artifact_file(saved) is None


def test_artifact_file_reads_nothing_outside_data_artifacts(app, home):
    """Der Pfad steht im Verlauf, und den kann jemand ändern: Auch eine Datei, die es gibt, zählt nur unter
    data/artifacts/. Das gilt für Pfade mit „..“, für absolute und für Dateien neben dem Ordner."""
    (home / "data").mkdir(exist_ok=True)
    (home / "data" / "batch_jobs.json").write_text("[]", "utf-8")
    (home / "conf").mkdir()
    secret = home / "conf" / "geheim.txt"
    secret.write_text("Schlüssel", "utf-8")
    saved = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"DATEN")
    for path in ("batch_jobs.json", "artifacts/../batch_jobs.json", "../conf/geheim.txt", str(secret),
                 "artifacts/../../conf/geheim.txt", "artifacts"):
        assert app.artifact_file({"id": "x", "path": path}) is None, path
    assert app.artifact_file(saved) is not None  # der Test beißt: Der echte Pfad geht


def test_artifact_file_does_not_follow_a_link_out_of_the_folder(app, home):
    outside = home / "draussen.txt"
    outside.write_text("außerhalb", "utf-8")
    saved = app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Bericht.xlsx", b"DATEN")
    target = home / "data" / saved["path"]
    target.unlink()
    try:
        target.symlink_to(outside)
    except OSError:  # Windows ohne Recht für Verknüpfungen
        pytest.skip("Verknüpfungen nicht möglich")
    assert app.artifact_file(saved) is None


# ---------- Löschen ----------
def test_remove_artifacts_deletes_the_files_of_one_entry_and_leaves_the_others(app, home):
    app.save_artifact("msgbatch_1", "prompt-1", "file_a", "a.pdf", b"A")
    app.save_artifact("msgbatch_1", "prompt-2", "file_b", "b.pdf", b"B")
    kept = app.save_artifact("msgbatch_2", "prompt-1", "file_c", "c.pdf", b"C")
    app.remove_artifacts("msgbatch_1")
    assert not (folder_of(home) / "msgbatch_1").exists()
    assert (home / "data" / kept["path"]).read_bytes() == b"C"


def test_remove_artifacts_without_files_does_nothing_and_creates_nothing(app, home):
    app.remove_artifacts("msgbatch_ohne_dateien")
    assert not folder_of(home).exists()


def test_remove_artifacts_for_a_name_with_a_slash_finds_the_folder_saving_made(app, home):
    app.save_artifact("batches/abc123", "prompt-1", "file_a", "a.pdf", b"A")
    assert (folder_of(home) / "batches-abc123").is_dir()
    app.remove_artifacts("batches/abc123")
    assert not (folder_of(home) / "batches-abc123").exists()


def test_a_failing_removal_is_logged_and_does_not_stop_the_caller(app, home, monkeypatch, caplog):
    app.save_artifact("msgbatch_1", "prompt-1", "file_a", "a.pdf", b"A")

    def locked(path):
        raise PermissionError("gesperrt")

    monkeypatch.setattr(app.modules["artifacts"].shutil, "rmtree", locked)
    with caplog.at_level(logging.WARNING, logger="aibui"):
        app.remove_artifacts("msgbatch_1")  # wirft nichts
    [line] = [r.getMessage() for r in caplog.records if r.name == "aibui.artifacts"]
    assert line == "Die erzeugten Dateien von msgbatch_1 ließen sich nicht löschen: gesperrt"


# ---------- Bilder (Issue #132) ----------
@pytest.mark.parametrize("name", ["bild-1.png", "Foto.JPG", "foto.jpeg", "Grafik.WebP", "bewegt.gif", "a.b.c.png"])
def test_is_image_goes_by_the_extension_of_the_name_in_any_case(app, name):
    assert app.is_image({"id": "x", "name": name}) is True


@pytest.mark.parametrize("name", ["Bericht.pdf", "Umsatz.xlsx", "daten.csv", "png", "bild.png.txt", "bild.svg", ""])
def test_is_image_is_false_for_every_other_name(app, name):
    assert app.is_image({"id": "x", "name": name}) is False


def test_is_image_is_false_without_a_name_and_does_not_touch_the_file(app, home):
    assert app.is_image({"id": "x", "error": "Platte voll"}) is False  # sich nicht sichern ließ: kein Name
    assert app.is_image({"id": "x"}) is False
    gone = {"id": "x", "name": "bild-1.png", "path": "artifacts/weg/bild-1.png"}  # die Datei gibt es nicht
    assert app.is_image(gone) is True and not folder_of(home).exists()


def test_a_saved_image_is_an_image_by_its_record(app):
    assert app.is_image(app.save_artifact("msgbatch_1", "prompt-1", "file_a", "Diagramm.png", b"x")) is True
    assert app.is_image(app.save_artifact("msgbatch_1", "prompt-1", "file_b", "Bericht.pdf", b"x")) is False
