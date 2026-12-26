


"""Anzeige der Einträge und Ergebnisse. job_panel() läuft als Fragment (siehe Tab „Jobs und Ergebnisse“).
model_field() zeichnet das Feld „Modell“ der Seitenleiste, show_costs() darunter die Infobox mit den Kosten des
gewählten Modells, effort_field() das Feld „Denktiefe“ des Formulars, check_field() seine Kästchen, lock_tabs() sperrt
die Tabs, solange ein Start läuft. Das Symbol, das eine Antwort kopiert, steht in
copy_button.py, die Entscheidung nach einem Abruf in polling.py, der Markdown-Export in export.py."""
import logging
from datetime import datetime
from pathlib import Path

import streamlit as st

from . import keys
from .artifacts import artifact_file, is_image
from .config import MAX_POLL_ERRORS, POLL_SECONDS, TALK_NEW
from .copy_button import copy_button
from .costs import costs_note, no_price_text, row_cost_text, run_cost_text, run_costs
from .efforts import STANDARD, effort_choices, effort_note
from .export import results_markdown
from .forms import continue_conversation
from .logs import error_text, log_hint, size_text
from .models import EFFORTS_AS_OF
from .naming import file_stem
from .polling import is_fatal, poll_outcome
from .pricing import (
    costs_caption,
    costs_help,
    costs_markdown,
    current_prices,
    default_model,
    model_choices,
    model_costs,
)
from .providers import CheckField, batch_info, cancel_batch, entry_mode, entry_provider, entry_spec, is_done, refresh
from .records import Entry, Row, RowFile, token_count
from .talk import conversation_text, entry_group, history_turns, parse_conversation, short_prompt

log = logging.getLogger(__name__)

MODEL_HELP = ("Die Liste nennt die aktuellen Modelle, das teuerste zuerst. Vorausgewählt ist das beste Modell des "
              "Anbieters (nicht unbedingt das teuerste). Ein anderer Name lässt sich eintippen. ")


def lock_tabs(slot):
    """Graut die Tab-Leiste aus und sperrt sie für die Maus (Issue #76). slot ist ein st.empty(), slot.empty() hebt die
    Sperre auf. Ein Wechsel mitten im Start unterbräche das Hauptskript und ließe die Anfrage halb angelegt zurück.
    st.tabs kennt kein disabled, darum wirkt das CSS über die Klasse, die der Schlüssel des Tabs erzeugt."""
    slot.html(f"<style>.st-key-{keys.VIEW} button[role='tab'] "
              "{ pointer-events: none; opacity: 0.4; cursor: not-allowed; }</style>")


def model_field(provider, key, tooltip):
    """Feld „Modell“ der Seitenleiste (Issue #11): eine Combobox mit den aktuellen Modellen des Anbieters, das teuerste
    zuerst (pricing.model_choices). Zu Beginn ist das beste Modell des Anbieters vorausgewählt (pricing.default_model,
    Issue #45), es steht nicht unbedingt vorn. Ein anderer Name lässt sich eintippen, damit die Liste nützlich bleibt,
    wenn ein Modell erscheint, das die Tabelle noch nicht kennt. Der Wert im Feld gehört immer zu den Optionen, auch ein
    eigener (etwa aus einem Eintrag im Verlauf): So bleibt er sichtbar und wählbar. Das Feld lässt sich nicht leeren
    (required), ein leeres Modell wäre nur ein Fehler beim Start. Gibt den Namen des gewählten Modells zurück. key ist
    der Schlüssel des Felds (er steht in FORM_KEYS), tooltip der Text des Anbieters für das Fragezeichen am Feld, ihm
    geht MODEL_HELP voraus."""
    choices = model_choices(provider)
    st.session_state.setdefault(key, default_model(provider))
    current = st.session_state[key]
    options = choices + ([current] if current and current not in choices else [])
    return st.selectbox("Modell", options, key=key, accept_new_options=True, required=True,
                        help=MODEL_HELP + tooltip) or ""


def show_costs(provider, model):
    """Infobox mit den Kosten des gewählten Modells (Seitenleiste, unter dem Feld „Modell“), darunter der Stand der
    Preise. Ohne Modellnamen bleibt sie weg, bei einem Modell ohne Preis zeigt sie nur den Hinweis. Fehler in der
    Preisdatei conf/prices.toml (Issue #39) stehen darunter in einer Warnung, auch ohne Infobox."""
    text = costs_markdown(provider, model)
    if text:
        st.info(text)
        costs = model_costs(provider, model)
        if costs:
            st.caption(costs_caption(costs["custom"]), help=costs_help(provider))
    problems = current_prices().problems
    if problems:
        st.warning("\n".join(f"- {problem}" for problem in problems))


EFFORT_HELP = ("Die Liste nennt die Stufen, die das gewählte Modell laut Anbieter kennt (Stand "
               f"{EFFORTS_AS_OF:%d.%m.%Y}). Ein anderer Name lässt sich eintippen, falls sich die Stufen "
               "geändert haben. ")


def effort_field(container, provider, model, key, default, tooltip):
    """Feld „Denktiefe“ des Formulars (Issue #10): eine Combobox mit „Standard“ und den Stufen, die das gewählte Modell
    laut Anbieter kennt (efforts.effort_choices). Ein anderer Name lässt sich eintippen, damit die App benutzbar
    bleibt, wenn ein Modell andere Stufen oder neue Namen hat, als die Tabelle weiß. Der Wert im Feld gehört immer zu
    den Optionen, auch ein eigener (etwa aus einem Eintrag im Verlauf oder die Stufe eines vorigen Modells): So bleibt
    er sichtbar. Kennt das Modell die Stufe laut Tabelle nicht, steht darunter ein Hinweis (efforts.effort_note), der
    Start bleibt möglich. Das Feld lässt sich nicht leeren (required). container ist die Spalte, in die das Feld kommt,
    key sein Schlüssel (er steht in FORM_KEYS), default der Wert beim ersten Lauf, tooltip der Text des Anbieters für
    das Fragezeichen am Feld, ihm geht EFFORT_HELP voraus. Gibt die Stufe zurück, ohne Leerzeichen am Rand, bei einem
    leeren Wert „Standard“."""
    st.session_state.setdefault(key, default)
    current = st.session_state[key]
    value = container.selectbox("Denktiefe", effort_choices(provider, model, current), key=key,
                                accept_new_options=True, required=True, help=EFFORT_HELP + tooltip)
    value = (value or "").strip() or STANDARD
    note = effort_note(provider, model, value)
    if note:
        container.warning(note)
    return value


def check_field(field: CheckField, background: bool) -> bool:
    """Ein Kästchen des Formulars (Prompt-Cache, Code-Ausführung), zu Beginn aus. Gibt es das Kästchen nur im Modus
    „Hintergrund“ (CheckField.batch_reason, Issue #127), steht im Batch ein gesperrtes, leeres mit dem Grund darunter.
    Die Wahl im Hintergrund bleibt dabei erhalten (FORM_KEYS). Gibt zurück, ob es angehakt ist."""
    if not field.offered(background):
        st.checkbox(field.label, disabled=True, help=field.help)
        st.caption(field.batch_reason)
        return False
    st.session_state.setdefault(field.key, False)
    return st.checkbox(field.label, key=field.key, help=field.help)


def show_text(text):
    """Text im Wortlaut zeigen (festbreit, mit Kopierknopf). Lange Texte scrollen in einem eigenen Rahmen."""
    box = st.container(height=400) if len(text) > 3000 else st.container()
    box.code(text, language=None, wrap_lines=True)


def show_prompt(prompt):
    """Einen gesendeten Prompt im Wortlaut zeigen, mit Hinweis, wenn er ein früheres Gespräch fortsetzt."""
    turns, _ = parse_conversation(prompt)
    if turns:
        st.caption(f"Setzt ein früheres Gespräch fort: Der Prompt enthält den Verlauf von {len(turns)} Runde(n) "
                   "vor dem neuen Prompt.")
    show_text(prompt)


def request_details(j: Entry):
    """Die gesendete Anfrage eines Eintrags im Wortlaut: Dateien, Systemanweisung und jeder Prompt. Funktioniert auch,
    solange noch keine Ergebnisse da sind."""
    pdfs = j.get("pdfs") or ([j["pdf"]] if j.get("pdf") else [])
    st.markdown("**Dateien** (Reihenfolge in jeder Anfrage): "
                + (", ".join(f"{k}. {n}" for k, n in enumerate(pdfs, 1)) if pdfs else "keine"))
    st.markdown("**Systemanweisung**")
    if j.get("system"):
        show_text(j["system"])
    else:
        st.caption("Keine Systemanweisung.")
    group = entry_group(j)
    for n, (key, prompt) in enumerate(j["prompts"].items()):
        where = f" (Gespräch {n // group + 1}, Runde {n % group + 1})" if group > 1 else ""
        st.markdown(f"**{key}**{where}")
        show_prompt(prompt)


def talk_tools(j: Entry, rows: list[Row], r: Row):
    """Unter einer Antwort: „Gespräch fortsetzen“ übernimmt den Verlauf als Text ins Formular, „Verlaufstext zeigen“
    zeigt ihn zum Kopieren. Ohne Antwort (Fehler) gibt es nichts fortzusetzen."""
    turns = history_turns(j, rows, r["key"])
    if not turns:
        return
    c1, c2, _ = st.columns([1, 1, 2])
    if c1.button("Gespräch fortsetzen", key=keys.talk_key(j["name"], r["key"]), on_click=continue_conversation,
                 args=(j, turns),
                 help="Übernimmt den bisherigen Verlauf (früherer Prompt und deine Antwort dazu) als Text ins "
                      f"Formular „Neue Anfrage“. Dort schreibst du unter „{TALK_NEW}“ den nächsten Prompt."):
        st.rerun()  # Fragmentläufe ändern nur das Fragment: ein voller Rerun zeigt das gefüllte Formular
    show = c2.toggle("Verlaufstext zeigen", key=keys.history_key(j["name"], r["key"]),
                     help="Der Verlauf als Text, wie er im Formular landet.")
    if show:
        text = conversation_text(turns)
        st.caption(f"Verlauf aus {len(turns)} Runde(n), {len(text):,} Zeichen. Der Text lässt sich mit dem Symbol "
                   "rechts oben in der Textbox kopieren.")
        show_text(text)


def _show_totals(j: Entry, rows: list[Row], spec, mode):
    """Über den Zeilen: Eingabe-Token gesamt und die geschätzten Kosten des Laufs (Issue #39). Gibt die Kosten zurück,
    None bei einem Modell ohne Preis."""
    tin, tc = sum(r["in"] for r in rows), sum(r["cached"] for r in rows)
    tool = sum(token_count(r, "tool") for r in rows)  # Tool-Use-Token stehen nicht in „Eingabe“ (Issue #137)
    st.caption(f"Eingabe-Token gesamt: {tin:,}, davon aus dem Cache: {tc:,}" + (f" ({tc / tin:.0%})" if tin else "")
               + (f", dazu Werkzeug-Eingabe: {tool:,}" if tool else ""))
    costs = run_costs(spec.name, mode, j.get("model"), j.get("created"), rows, j.get("api_model"))
    if costs:
        st.caption(run_cost_text(costs, len(rows), len(j["prompts"])),
                   help=costs_note(spec.name, mode, costs["custom"]))
    else:
        st.caption(no_price_text(j.get("model")))
    return costs


def _finish_notes(fin, spec, mode):
    """Hinweis unter einer Antwort, die nicht regulär endete: abgeschnitten (MAX_TOKENS, mit dem Ausweg
    Hintergrund-Modus, wo er mehr Ausgabe-Token erlaubt: bei Gemini) oder ein anderer Grund als STOP."""
    if fin == "MAX_TOKENS":
        st.warning("Abgeschnitten: Denk- und Ausgabe-Token haben das Limit erreicht.")
        if mode == "batch" and spec.max_out(True).cap > spec.max_batch.cap:  # nur wo der Hintergrund mehr erlaubt
            st.caption(f"Ein {spec.name}-Batch ist auf {spec.max_batch.cap:,} Ausgabe-Token begrenzt. Mehr geht "
                       "im Modus „Hintergrund“ (Long Decode). „Eingaben übernehmen“ holt Prompts und "
                       "Einstellungen ins Formular.")
    elif fin not in (None, "STOP", "unbekannt"):
        st.warning(f"Die Antwort endete mit dem Grund „{fin}“ und ist möglicherweise unvollständig.")


def _row_caption(r: Row, fin, costs):
    """Zeile unter einer Antwort: Modell, Ende, Token, Kosten und Dauer."""
    cost = row_cost_text(costs, r["key"])
    secs = r.get("secs")  # nur in Zeilen älterer synchroner Einträge
    tool = token_count(r, "tool")  # nur bei Gemini mit Code-Ausführung (Issue #137)
    return (f"Modell {r.get('model', '?')}, Ende: {fin or '?'}, "
            f"Eingabe {r['in']:,} (Cache {r['cached']:,}), "
            + (f"Werkzeug-Eingabe {tool:,}, " if tool else "")
            + f"Denken {r['think']:,}, Ausgabe {r['out']:,} Token"
            + (f", {cost}" if cost else "")
            + (f", Dauer {secs} s" if secs is not None else ""))


def _missing_file_text(f: RowFile) -> str:
    """Die Warnung für eine erzeugte Datei, die sich nicht sichern ließ oder nicht mehr da ist, oder für eine
    gescheiterte Dateiliste (Issue #162): mit dem Grund, wenn das Holen scheiterte."""
    reason = f.get("error") or "Sie fehlt in data/artifacts/."
    what = ("Ungenannte Dateien fehlen vielleicht, die Dateiliste ist nicht verfügbar" if f.get("listing")
            else f"Die erzeugte Datei „{f.get('name') or f['id']}“ ist nicht verfügbar")
    return f"{what}: {reason} „Status prüfen / Ergebnisse laden“ versucht es erneut."


def _show_preview(path: Path):
    """Ein erzeugtes Bild als Vorschau (Issue #132). st.image() liest die Datei selbst und prüft sie mit Pillow: Ist sie
    kein gültiges Bild, wirft es einen Fehler. Der soll nicht die ganze Zeile mitreißen: Das Protokoll nennt den Grund,
    unter der Antwort steht ein Hinweis, und der Download-Knopf bleibt."""
    try:
        st.image(path, alt=path.name)
    except Exception as e:
        log.warning("Vorschau von %s nicht möglich: %s", path.name, error_text(e))
        st.caption(f"Keine Vorschau von „{path.name}“ möglich, herunterladen geht trotzdem. {log_hint()}")


def _show_files(j: Entry, r: Row, opened: bool):
    """Unter der Antwort: die Dateien, die das Modell erzeugt hat (Issue #43), je Datei ein Knopf zum Herunterladen. Ein
    Bild steht als Vorschau davor (Issue #132), aber nur bei einer aufgeklappten Zeile (opened): Erst dann wird es
    gelesen. Zum Herunterladen wird die Datei erst beim Klick gelesen, sonst läge sie bei jedem Lauf im Speicher."""
    for n, f in enumerate(r.get("files") or []):
        path = artifact_file(f)
        if path:
            if opened and is_image(f):
                _show_preview(path)
            st.download_button(f"{path.name} herunterladen ({size_text(path.stat().st_size).replace('.', ',')})",
                               path.read_bytes, file_name=path.name, on_click="ignore",
                               key=keys.file_key(j["name"], r["key"], n))
        else:
            st.warning(_missing_file_text(f))


def _show_row(j: Entry, rows: list[Row], r: Row, costs, spec, mode, opened: bool):
    """Der Inhalt einer Zeile im Aufklappfeld: Prompt auf Wunsch, Kopierknopf, Antwort oder Fehler, erzeugte Dateien
    (mit Vorschau der Bilder, solange das Feld offen ist), Hinweis zum Ende, Token und Kosten, Rohdaten der Nutzung,
    Werkzeuge zum Gespräch."""
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        show_full = st.toggle("Prompt im Wortlaut", key=keys.prompt_key(j["name"], r["key"]),
                              help="Zeigt den vollständigen Prompt, so wie er gesendet wurde.")
        if r["text"]:
            copy_button(r["text"], key=keys.copy_key(j["name"], r["key"]))  # Symbol rechts oben (Issue #35)
    if show_full:
        show_prompt(r["prompt"])
    if r["text"]:
        st.markdown(r["text"])
    elif r["error"]:  # ohne Text und ohne Fehler (nur Dateien, Issue #138) bleibt der Platz leer
        st.error(str(r["error"]))
    _show_files(j, r, opened)
    fin = r.get("finish")
    _finish_notes(fin, spec, mode)
    st.caption(_row_caption(r, fin, costs))
    if r.get("usage"):
        st.json(r["usage"], expanded=False)
    talk_tools(j, rows, r)


def _row_box(j: Entry, r: Row, expanded: bool):
    """Das Aufklappfeld einer Zeile. Hat sie ein Bild (Issue #132), meldet das Feld sein Auf- und Zuklappen
    (on_change="rerun", das Fragment läuft neu), und .open sagt, ob die Zeile offen ist: Erst dann wird das Bild
    gelesen. Jede andere Zeile bleibt, wie sie war: Aufklappen geschieht im Browser, ohne Lauf auf dem Server."""
    tracked = any(is_image(f) for f in r.get("files") or [])
    return st.expander(f"{r['key']}: {short_prompt(r['prompt'])}", expanded=expanded,
                       key=keys.box_key(j["name"], r["key"]), on_change="rerun" if tracked else "ignore")


def show_rows(j: Entry, rows: list[Row] | None):
    """Die Ergebnisse eines Eintrags: Summen, Markdown-Export (export.results_markdown) und je Zeile ein
    Aufklappfeld (_row_box)."""
    if not rows:
        return
    spec, mode = entry_spec(j), entry_mode(j)
    costs = _show_totals(j, rows, spec, mode)
    st.download_button("Ergebnisse als Markdown", results_markdown(rows), file_name=f"{file_stem(j['label'])}.md",
                       key=keys.download_key(j["name"]))
    for r in rows:
        box = _row_box(j, r, expanded=len(rows) <= 3)
        opened = box.open is not False  # None heißt: das Feld verfolgt seinen Zustand nicht, es gilt als offen
        with box:
            _show_row(j, rows, r, costs, spec, mode, opened)


def legacy_sync_panel(j: Entry):
    """Älterer synchroner Eintrag: Den Modus gibt es nicht mehr, die gesicherten Zeilen bleiben lesbar. Ein Lauf, der in
    der Datei noch auf RUNNING steht, wurde mit der App beendet (kein Thread lebt mehr): Er gilt als unterbrochen."""
    state = j.get("state", "RUNNING")
    if state == "RUNNING":
        state = "INTERRUPTED"
    rows, total = j.get("rows", []), len(j["prompts"])
    texts = {
        "DONE": "fertig",
        "CANCELLED": "abgebrochen",
        "FAILED": "fehlgeschlagen",
        "INTERRUPTED": "unterbrochen (die App wurde beendet oder neu gestartet)",
    }
    st.write(f"Status: **{texts.get(state, state)}**, {len(rows)} von {total} Prompts fertig")
    if error := j.get("error"):
        st.error(error)
    show_rows(j, rows)


def _cancel_button(column, client, j: Entry, label):
    """Knopf „Batch abbrechen“ bzw. „Läufe abbrechen“: fordert den Abbruch beim Anbieter an und zeigt das Ergebnis."""
    if not column.button(label, key=keys.cancel_key(j["name"]), disabled=client is None):
        return
    try:
        cancel_batch(client, j)
        st.warning("Abbruch angefordert. Der Status wird gleich aktualisiert.")
    except Exception as e:
        log.exception("Abbruch von %s fehlgeschlagen", j["name"])
        st.error(f"Abbruch fehlgeschlagen: {error_text(e)}")


def _poll_entry(client, j: Entry, active):
    """Status und Ergebnisse beim Anbieter abrufen (refresh). Was auf den Abruf folgt, entscheidet poll_outcome()
    (polling.py), hier stehen der Zähler im Session State (errn:<name>), der Fehlertext (err:<name>) und das
    Protokoll."""
    if not active or client is None:
        return
    name = j["name"]
    errn_key = keys.error_count_key(name)
    try:
        refresh(client, j)
        error = None
    except Exception as e:
        error = e
    outcome = poll_outcome(st.session_state.get(errn_key, 0), error)
    st.session_state[errn_key] = outcome.errors
    if error is not None:
        log.warning("Abruf von %s fehlgeschlagen (%d. Fehler in Folge%s): %s", name, outcome.errors,
                    ", nicht behebbar, die automatische Prüfung stoppt" if is_fatal(error) else "", error_text(error),
                    exc_info=error)
        st.session_state[keys.error_key(name)] = error_text(error)


def _show_fetch_error(name, stopped):
    """Die Meldung zum Abruffehler, solange der Fehlerzähler des Eintrags (_poll_entry) über 0 steht. Mit stopped sagt
    sie, dass die automatische Prüfung aufgegeben hat."""
    if st.session_state.get(keys.error_count_key(name), 0) > 0:
        hint = " Die automatische Prüfung ist gestoppt, „Status prüfen“ versucht es erneut." if stopped else ""
        st.error(f"Abruf fehlgeschlagen: {st.session_state.get(keys.error_key(name))}{hint}")


def _show_job_status(j: Entry, info, polling, stopped):
    """Statuszeilen vor den Ergebnissen: Prüfintervall, letzter Abruffehler und Stand des Eintrags."""
    name = j["name"]
    if polling:
        st.caption(f"Automatische Prüfung alle {POLL_SECONDS} Sekunden, zuletzt um {datetime.now():%H:%M:%S}.")
    _show_fetch_error(name, stopped)
    if not info:
        return
    if keys.result_key(name) not in st.session_state:
        st.caption("Gesichertes Endergebnis aus data/batch_jobs.json, kein Abruf beim Anbieter nötig.")
    progress = (f", {len(info['rows'] or [])} von {len(j['prompts'])} Prompts fertig"
                if entry_mode(j) == "background" else "")
    st.write(f"Status: **{info['state']}**{progress}, Modell laut API: **{info.get('model') or 'unbekannt'}**")
    if info["error"]:
        st.error(info["error"])


def _job_actions(client, j: Entry) -> bool:
    """Knöpfe „Status prüfen“ und „Batch/Läufe abbrechen“ samt Hinweis bei fehlendem API-Key. Gibt zurück, ob manuell
    geprüft werden soll."""
    name = j["name"]
    cancel_label = "Läufe abbrechen" if entry_mode(j) == "background" else "Batch abbrechen"
    if client is None:  # der API-Key des Anbieters dieses Eintrags fehlt
        st.warning(f"Der {entry_provider(j)} API-Key fehlt (Seitenleiste): Die Knöpfe „Status prüfen“ und "
                   f"„{cancel_label}“ sind gesperrt. Gesicherte Ergebnisse bleiben sichtbar.")
    b1, b2, _ = st.columns([1, 1, 3])
    manual = b1.button("Status prüfen / Ergebnisse laden", key=keys.check_key(name), disabled=client is None)
    _cancel_button(b2, client, j, cancel_label)
    return manual


def _should_stop_polling(j: Entry, info, polling, stopped) -> bool:
    """Ob die automatische Prüfung jetzt endet (fertig beim Anbieter oder nach zu vielen Fehlern aufgegeben)."""
    if not polling:
        return False
    return bool(info and is_done(j, info["state"])) or stopped


def job_panel(client, j: Entry, polling):
    """Status und Ergebnisse. Mit polling=True prüft das Fragment alle POLL_SECONDS Sekunden neu."""
    if st.toggle("Gesendete Anfrage im Detail", key=keys.detail_key(j["name"]),
                 help=("Dateien, Systemanweisung und jeden Prompt im Wortlaut, "
                       "auch solange noch keine Ergebnisse da sind.")):
        request_details(j)
    if entry_mode(j) == "sync":
        return legacy_sync_panel(j)
    manual = _job_actions(client, j)
    _poll_entry(client, j, manual or polling)
    info = batch_info(j)
    stopped = st.session_state.get(keys.error_count_key(j["name"]), 0) >= MAX_POLL_ERRORS
    if _should_stop_polling(j, info, polling, stopped):
        st.rerun()  # fertig oder aufgegeben: ein kompletter Rerun beendet die automatische Prüfung
    _show_job_status(j, info, polling, stopped)
    if info:
        show_rows(j, info["rows"])
