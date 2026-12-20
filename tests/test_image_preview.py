"""Tests der Bildvorschau unter der Antwort (Issue #132): Ein erzeugtes Bild (Gemini und Claude) zeigt die Oberfläche
vor seinem Download-Knopf als Vorschau, aber erst, wenn die Zeile aufgeklappt ist. Welche Dateien als Bild gelten, steht
in tests/test_artifacts.py (is_image), das Sichern der Bilder in tests/test_gemini_files.py und
tests/test_claude_files.py. AppTest prüft die Elemente, die Streamlit an den Browser schickt, nicht ihre Darstellung.
"""
import base64
import struct
import zlib

import pytest

from helpers import (
    PROVIDER_GEMINI,
    TAB_JOBS,
    batch_entry,
    captions,
    claude_entry,
    click,
    finished_batch,
    new_app,
    new_claude_app,
    row,
    write_history,
)

pytestmark = pytest.mark.ui


def png(red, green, blue):
    """Ein gültiges PNG aus einer Farbe, 2 × 2 Pixel, nur mit der Standardbibliothek gebaut. Pillow, das Streamlit zum
    Prüfen nimmt, lehnt die Pseudo-PNGs anderer Tests (b"\\x89PNG-diagramm-1") ab."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    pixels = b"\x00" + bytes([red, green, blue]) * 2  # Filter 0, zwei Pixel je Zeile
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels * 2)) + chunk(b"IEND", b""))


RED, BLUE = png(255, 0, 0), png(0, 0, 255)
RED_PART = {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(RED).decode()}}  # so liefert Gemini es
SHEET = b"PK" * 1024  # eine Tabelle: 2 KB, keine Vorschau
LOG = ("data", "logs", "ai-batch-ui.log")


def previews(at):
    """Die Bildvorschauen der Seite: die Namen der Dateien, so wie die App sie st.image() als alt mitgibt."""
    return [img.alt for element in at.get("image") for img in element.proto.imgs]


def file_buttons(at):
    """Die Knöpfe zum Herunterladen erzeugter Dateien (nicht „Ergebnisse als Markdown“)."""
    return [b.proto.label for b in at.get("download_button") if "herunterladen" in b.proto.label]


def box(entry, n):
    """Der Schlüssel des Aufklappfelds der n-ten Zeile im Session State (keys.box_key)."""
    return f"box:{entry['name']}:prompt-{n}"


def image_entry(app, home, *rows):
    """Ein fertiger Gemini-Batch im Verlauf, ein Parameter je Zeile: die Liste ihrer Dateien als (Name, Inhalt). Die
    Dateien sichert der Aufruf wie die App unter data/artifacts/. Eine Zeile ohne Dateien hat kein Feld files."""
    entry = finished_batch(provider=PROVIDER_GEMINI, code=True)
    entry["prompts"], entry["rows"] = {}, []
    for n, files in enumerate(rows, 1):
        key = f"prompt-{n}"
        saved = [app.save_artifact(entry["name"], key, f"id{n}{k}", name, data) for k, (name, data) in enumerate(files)]
        entry["prompts"][key] = f"Frage {n}"
        extra = {"files": saved} if saved else {}
        entry["rows"].append(row(key=key, prompt=f"Frage {n}", text=f"Antwort {n}", **extra))
    write_history(home, [entry])
    return entry


def jobs_tab(use_gemini):
    """Die Oberfläche im Tab „Jobs und Ergebnisse“, nach dem ersten Lauf."""
    use_gemini()
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    return at


# ---------- Gemini und Claude: Bild als Vorschau, der Download-Knopf bleibt ----------
def test_a_gemini_image_is_shown_under_the_answer_and_keeps_its_download_button(use_gemini, home):
    write_history(home, [batch_entry(provider=PROVIDER_GEMINI, code=True)])
    fake = use_gemini(batch_parts={"prompt-1": [{"text": "Hier ist das Diagramm."}, RED_PART]})
    fake.batch_requests = [{"key": "prompt-1"}]
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.warning
    assert previews(at) == ["bild-1.png"]
    assert file_buttons(at) == [f"bild-1.png herunterladen ({len(RED)} B)"]


def test_a_claude_image_is_shown_under_the_answer_and_a_table_is_not(use_claude, home):
    entry = claude_entry(code=True, prompts={"prompt-1": "Zeichne und rechne"})
    write_history(home, [entry])
    fake = use_claude(answers={"prompt-1": {"text": "Fertig.", "files": ["file_img", "file_xlsx"]}},
                      generated={"file_img": ("Diagramm.png", RED), "file_xlsx": ("Umsatz.xlsx", SHEET)})
    fake.batch_requests = [{"custom_id": "prompt-1", "params": {}}]
    at = new_claude_app(TAB_JOBS)
    at.run()
    at.run()  # die erste Ausführung holt das Ergebnis und die Dateien, die zweite zeigt sie
    assert not at.exception and not at.warning
    assert previews(at) == ["Diagramm.png"]
    assert file_buttons(at) == [f"Diagramm.png herunterladen ({len(RED)} B)", "Umsatz.xlsx herunterladen (2 KB)"]


def test_every_image_of_a_row_stands_right_before_its_own_download_button(app, use_gemini, home):
    image_entry(app, home, [("bild-1.png", RED), ("Umsatz.xlsx", SHEET), ("bild-2.png", BLUE)])
    at = jobs_tab(use_gemini)
    assert previews(at) == ["bild-1.png", "bild-2.png"]
    [expander] = [e for e in at.expander if e.label.startswith("prompt-1")]
    assert [e.type for e in expander.children.values() if e.type in ("image", "download_button")] == [
        "image", "download_button", "download_button", "image", "download_button"]
    assert file_buttons(at) == [f"bild-1.png herunterladen ({len(RED)} B)", "Umsatz.xlsx herunterladen (2 KB)",
                                f"bild-2.png herunterladen ({len(BLUE)} B)"]


# ---------- Die Datei wird erst gelesen, wenn die Zeile offen ist ----------
def test_a_row_that_is_open_from_the_start_shows_its_image_and_remembers_the_state(app, use_gemini, home):
    entry = image_entry(app, home, [("bild-1.png", RED)], [], [("bild-2.png", BLUE)])  # bis zu 3 Zeilen sind offen
    at = jobs_tab(use_gemini)
    assert previews(at) == ["bild-1.png", "bild-2.png"]
    assert at.session_state[box(entry, 1)] is True and at.session_state[box(entry, 3)] is True


def test_a_collapsed_row_shows_no_image_until_it_is_opened(app, use_gemini, home):
    entry = image_entry(app, home, [("bild-1.png", RED)], [], [], [("bild-4.png", BLUE)])  # ab 4 Zeilen sind alle zu
    at = jobs_tab(use_gemini)
    assert at.session_state[box(entry, 1)] is False and previews(at) == []
    assert file_buttons(at) == [f"bild-1.png herunterladen ({len(RED)} B)", f"bild-4.png herunterladen ({len(BLUE)} B)"]
    at.session_state[box(entry, 4)] = True  # wie ein Klick auf die Überschrift der vierten Zeile
    at.run()
    assert not at.exception and previews(at) == ["bild-4.png"]
    at.session_state[box(entry, 1)] = True
    at.run()
    assert previews(at) == ["bild-1.png", "bild-4.png"]


def test_the_image_goes_away_when_the_row_is_closed_and_the_download_stays(app, use_gemini, home):
    entry = image_entry(app, home, [("bild-1.png", RED)])
    at = jobs_tab(use_gemini)
    assert previews(at) == ["bild-1.png"]
    at.session_state[box(entry, 1)] = False
    at.run()
    assert not at.exception and previews(at) == []
    assert file_buttons(at) == [f"bild-1.png herunterladen ({len(RED)} B)"]


def test_an_open_row_keeps_its_image_when_another_widget_of_the_row_reruns_the_fragment(app, use_gemini, home):
    entry = image_entry(app, home, [("bild-1.png", RED)], [], [], [])
    at = jobs_tab(use_gemini)
    at.session_state[box(entry, 1)] = True
    at.run()
    at.toggle(key=f"prompt:{entry['name']}:prompt-1").set_value(True)  # „Prompt im Wortlaut“
    at.run()
    assert not at.exception and previews(at) == ["bild-1.png"]


def test_only_rows_with_an_image_report_their_state_all_others_stay_plain_expanders(app, use_gemini, home):
    entry = image_entry(app, home, [("bild-1.png", RED)], [("Umsatz.xlsx", SHEET)], [])
    at = jobs_tab(use_gemini)
    assert box(entry, 1) in at.session_state  # Zeile mit Bild: Aufklappen läuft über den Server
    assert box(entry, 2) not in at.session_state  # nur eine Tabelle: das Aufklappen bleibt im Browser
    assert box(entry, 3) not in at.session_state  # ganz ohne Dateien auch
    assert previews(at) == ["bild-1.png"] and len(file_buttons(at)) == 2


# ---------- Fehlende, beschädigte und keine Bilder ----------
def test_a_missing_image_file_keeps_the_warning_and_shows_no_preview(app, use_gemini, home):
    entry = image_entry(app, home, [("bild-1.png", RED), ("bild-2.png", BLUE)])
    (home / "data" / entry["rows"][0]["files"][0]["path"]).unlink()
    at = jobs_tab(use_gemini)
    [warning] = [w.value for w in at.warning]
    assert "bild-1.png" in warning and "nicht verfügbar" in warning and "fehlt in data/artifacts/" in warning
    assert previews(at) == ["bild-2.png"] and file_buttons(at) == [f"bild-2.png herunterladen ({len(BLUE)} B)"]


def test_a_broken_image_gives_a_hint_and_the_log_the_reason_and_the_download_stays(app, use_gemini, home):
    broken = b"\x89PNG-kein-gueltiges-bild"  # sieht nach PNG aus, Pillow erkennt es nicht
    image_entry(app, home, [("bild-1.png", broken), ("bild-2.png", BLUE)])
    at = jobs_tab(use_gemini)
    assert previews(at) == ["bild-2.png"]  # das andere Bild der Zeile zeigt die Seite trotzdem
    [hint] = [c for c in captions(at) if c.startswith("Keine Vorschau")]
    assert "bild-1.png" in hint and "herunterladen geht trotzdem" in hint and "Protokoll" in hint
    assert file_buttons(at) == [f"bild-1.png herunterladen ({len(broken)} B)",
                                f"bild-2.png herunterladen ({len(BLUE)} B)"]
    log = home.joinpath(*LOG).read_text("utf-8")
    assert "Vorschau von bild-1.png nicht möglich" in log and "Vorschau von bild-2.png" not in log
    assert "kein-gueltiges-bild" not in log  # Dateiinhalte stehen nie im Protokoll


@pytest.mark.parametrize("files", [[], [("Umsatz.xlsx", SHEET)], [("Bericht.pdf", b"%PDF-1.7")]])
def test_rows_without_an_image_get_no_preview_and_no_hint(app, use_gemini, home, files):
    image_entry(app, home, files)
    at = jobs_tab(use_gemini)
    assert previews(at) == [] and not [c for c in captions(at) if c.startswith("Keine Vorschau")]
    assert len(file_buttons(at)) == len(files)


def test_a_file_that_could_not_be_saved_shows_its_reason_and_no_preview(app, use_gemini, home):
    entry = image_entry(app, home, [])
    entry["rows"][0]["files"] = [{"id": "x", "error": "Platte voll"}]  # so steht ein Bild, das sich nicht sichern ließ
    write_history(home, [entry])
    at = jobs_tab(use_gemini)
    [warning] = [w.value for w in at.warning]
    assert "nicht verfügbar" in warning and "Platte voll" in warning
    assert previews(at) == [] and box(entry, 1) not in at.session_state


def test_loading_the_results_again_keeps_the_preview(use_gemini, home):
    write_history(home, [batch_entry(provider=PROVIDER_GEMINI, code=True)])
    fake = use_gemini(batch_parts={"prompt-1": [RED_PART]})
    fake.batch_requests = [{"key": "prompt-1"}]
    at = new_app(TAB_JOBS)
    at.run()
    click(at, "Status prüfen / Ergebnisse laden")  # holt die Zeilen beim Anbieter neu, das gesicherte Bild bleibt
    assert not at.exception and previews(at) == ["bild-1.png"]
    assert file_buttons(at) == [f"bild-1.png herunterladen ({len(RED)} B)"]
