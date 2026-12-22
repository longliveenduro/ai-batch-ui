"""AI Batch UI: lokale Oberfläche für Batch-Läufe mit Gemini 4 Carbon, OpenAI und Claude (Streamlit).

Start:    pip install -r requirements.txt && streamlit run src/ai_batch_ui.py   (im Projektordner)
API-Key:  Umgebungsvariablen GEMINI_API_KEY, OPENAI_API_KEY und ANTHROPIC_API_KEY oder Seitenleiste.
Anbieter: Gemini und OpenAI (Batch und Hintergrund) oder Claude (nur Batch, Message Batches API), gewählt in der
          Seitenleiste.
Modi:     Batch (asynchron, 50 % Rabatt) oder Hintergrund (Gemini: Interactions API mit background=true, Long Decode
          bis 1.048.576 Ausgabe-Token. OpenAI: Responses API mit background=true. Läuft beim Anbieter und braucht die
          App nicht, Standardpreis).
Modell:   Das Feld „Modell“ ist eine Combobox mit den aktuellen Modellen des Anbieters, das teuerste zuerst. Das
          beste Modell des Anbieters ist vorausgewählt (Kennzeichen best in aibui/models.py). Ein anderer Name
          lässt sich eintippen.
Kosten:   Unter dem Feld „Modell“ nennt eine Infobox die Preise des gewählten Modells je 1 Mio. Token (Batch und, bei
          Gemini und OpenAI, Hintergrund). Die Modelltabelle mit den Preisen, aus der auch die Liste der Modelle kommt,
          steht in aibui/models.py.
Ordner:   conf/ (Zugangsdaten, geheim: credentials.json, token.json) und data/ (batch_jobs.json = Verlauf und
          Ergebnisse, pdf_files.json, openai_files.json und claude_files.json = hochgeladene Dateien,
          requests_*.jsonl = gesendete Batch-Anfragen, logs/ai-batch-ui.log = Protokoll der App).
          Beide liegen im Projektordner neben src/ (dem Ordner dieser Datei), oder unter dem Ordner aus der
          Umgebungsvariable AI_BATCH_UI_HOME.
Drive:    (optional) In der Google Cloud Console die Drive API aktivieren, eine OAuth-Client-ID
          vom Typ „Desktop-App“ erstellen und als conf/credentials.json ablegen.
          Beim ersten Zugriff öffnet sich der Browser zur Freigabe (nur Lesezugriff).
Namen:    Ist das Feld „Name“ leer, erzeugt ein kleines Gemini-Modell (Voreinstellung gemini-3.5-flash-lite) den
          Namen aus dem Prompt (Seitenleiste „Namen der Einträge“). Im Tab „Jobs und Ergebnisse“ lassen sich Name
          und Beschreibung ändern, und die Suche findet Einträge wieder.
Aufbau:   Diese Datei enthält nur die Oberfläche (Seitenleiste, Tabs, Formular, Start-Handler). Die Logik steht
          im Paket aibui/ neben dieser Datei (Übersicht in docs/entwickeln.md).
"""
import logging
import os
from typing import Any

import streamlit as st

from aibui import keys
from aibui.config import (
    DEFAULT_NAME_MODEL,
    DEFAULT_NAME_THINK,
    HINT,
    MAX_POLL_ERRORS,
    MIN_OUT,
    MODE_BATCH,
    MODE_BG,
    NAME_SOURCE_CHARS,
    NAME_THINK_LEVELS,
    POLL_SECONDS,
    SEPARATOR,
    TABS,
    TALK_NEW,
    prepare_folders,
)
from aibui.drive import drive_id, recent_pdfs
from aibui.forms import FORM_KEYS, delete_entry, entry_label, generate_title, reuse_inputs, save_details
from aibui.history import load_jobs, runtime
from aibui.logs import error_text, log_hint, setup_logging
from aibui.naming import default_label, label_kind, search_jobs
from aibui.network import prefer_ipv4
from aibui.providers import (
    PROVIDERS,
    background_providers,
    batch_info,
    check_files,
    entry_mode,
    entry_spec,
    is_done,
    make_client,
    naming_provider,
    types_overview,
)
from aibui.starts import NamingSettings, StartRequest, run_start
from aibui.talk import entry_group, parse_conversation
from aibui.views import effort_field, job_panel, lock_tabs, model_field, show_costs

st.set_page_config(page_title="AI Batch UI", layout="wide")

prepare_folders()
setup_logging()  # Protokoll in data/logs/ai-batch-ui.log und im Terminal (Issue #52), bei jedem Rerun billig
prefer_ipv4()  # zu den Servern der Anbieter IPv4 vor IPv6 (Issue #52): defektes IPv6 ließ den Start sonst hängen
log = logging.getLogger("aibui.app")
for key in FORM_KEYS:  # hält die Werte am Leben und schickt sie beim erneuten Zeichnen an den Browser
    if key in st.session_state:
        st.session_state[key] = st.session_state[key]
with st.sidebar:
    provider = st.radio("Anbieter für neue Anfragen", list(PROVIDERS), key=keys.PROVIDER, horizontal=True,
                        help="Jeder Eintrag im Tab „Jobs und Ergebnisse“ gehört zu seinem Anbieter und wird mit "
                             "dessen API-Key abgefragt. Alle Keys dürfen deshalb eingetragen bleiben.")
    api_keys = {name: st.text_input(f"{name} API-Key", os.getenv(spec.key_env, ""), type="password")
                for name, spec in PROVIDERS.items()}
    spec = PROVIDERS[provider]  # alles Anbieterspezifische des Formulars steht in dieser Beschreibung (Issue #62)
    namer = naming_provider()  # der Anbieter, der die Namen erzeugt, auch bei einem Lauf mit einem anderen (Issue #86)
    model = model_field(provider, key=spec.model_key, tooltip=spec.model_tooltip)
    show_costs(provider, model)
    with st.expander("Namen der Einträge"):
        st.session_state.setdefault(keys.AUTO_NAME, True)
        st.session_state.setdefault(keys.NAME_MODEL, DEFAULT_NAME_MODEL)
        st.session_state.setdefault(keys.NAME_THINK, DEFAULT_NAME_THINK)
        auto_name = st.checkbox(
            "Name aus dem Prompt erzeugen", key=keys.AUTO_NAME,
            help="Ist das Feld „Name“ in „Neue Anfrage“ leer, erzeugt ein kleines Gemini-Modell den Namen aus dem "
                 "Anfang der Prompts, ähnlich den Titeln im Verlauf eines Chatbots. Dafür geht ein Auszug der Prompts "
                 f"(höchstens {NAME_SOURCE_CHARS} Zeichen, nie die PDFs) an Google, auch wenn der Lauf selbst bei "
                 "OpenAI oder Claude läuft. Ohne Gemini API-Key oder bei einem Fehler gilt der Standardname.")
        name_model = st.text_input(
            "Modell für die Namen", key=keys.NAME_MODEL,
            help="Gemini-Modell für die Namen, mit dem Gemini API-Key von oben. Voreinstellung ist "
                 "gemini-3.5-flash-lite, das schnellste und günstigste Modell der Gemini-3.5-Familie.")
        name_think = st.selectbox(
            "Denktiefe für die Namen", NAME_THINK_LEVELS, key=keys.NAME_THINK,
            help="Für einen kurzen Namen genügt minimal oder low. gemini-3.5-flash-lite denkt ohne Angabe auf "
                 "minimal, die App sendet die Stufe immer. Welche Stufen ein anderes Modell kennt, steht in dessen "
                 "Doku. Bei einem Fehler gilt der Standardname.")
        if not api_keys[namer.name]:
            st.caption(f"Ohne {namer.name} API-Key bekommt jeder neue Eintrag den Standardnamen.")
if not api_keys[provider]:
    st.info(f"Trage links deinen {provider} API-Key ein oder setze die Umgebungsvariable {spec.key_env}.")
    st.stop()


def client_for(p):
    """Client des Anbieters p, oder None, wenn dessen API-Key fehlt."""
    return make_client(p, api_keys[p]) if api_keys[p] else None


try:
    client = client_for(provider)
except RuntimeError as e:  # z. B. das Paket openai oder anthropic fehlt
    st.error(f"Der {provider}-Client lässt sich nicht erstellen: {e}")
    st.stop()


def naming_client():
    """Client des Anbieters, der die Namen erzeugt: der Client des Laufs, wenn der Lauf bei ihm liegt, sonst ein eigener
    (None ohne dessen API-Key)."""
    return client if spec is namer else client_for(namer.name)


rt = runtime()

tab_new, tab_jobs = st.tabs(TABS, key=keys.VIEW, on_change="rerun")  # .open sagt, welcher Tab offen ist
on_jobs_tab = tab_jobs.open
# Der Klick auf „starten“ setzt STARTING und lädt neu (Issue #76). Erst dieser Lauf zeichnet die Tabs ausgegraut und
# führt den Start aus. Die Marke wird sofort gelöscht: Bricht ein Rerun diesen Lauf ab, startet nichts ein zweites Mal.
starting = st.session_state.pop(keys.STARTING, False)
tab_lock = st.empty()
if starting:
    lock_tabs(tab_lock)

with tab_new:
    note = st.session_state.pop(keys.REUSED_NOTE, None)
    if note:
        st.info(note)
    if spec.has_background:
        mode = st.radio("Modus", [MODE_BATCH, MODE_BG], horizontal=True, key=keys.MODE)
    else:
        mode = MODE_BATCH
        st.caption(f"Mit {provider} läuft nur der Batch-Modus (50 % Rabatt, {spec.batch_window}). "
                   f"Der Modus „Hintergrund“ ist {background_providers()} vorbehalten.")
    bg = mode == MODE_BG
    # Kein type=: Welche Typen gehen, hängt vom Anbieter ab (check_files). Die Hilfe bleibt gleich, denn ein anderer
    # Text würde das Widget beim Anbieterwechsel neu aufbauen und seine Dateien verlieren.
    uploads = st.file_uploader("Dateien (mehrere möglich)", accept_multiple_files=True, help=types_overview())
    with st.container(border=True):
        st.markdown("**PDFs aus Google Drive hinzufügen** (optional)")
        if st.button("Meine PDFs aus Drive laden"):
            try:
                st.session_state[keys.DRIVE_PDFS] = recent_pdfs()
            except Exception as e:
                log.exception("Drive-Zugriff fehlgeschlagen")
                st.error(f"Drive-Zugriff fehlgeschlagen: {error_text(e)}. Falls der Login hängt, "
                         "conf/token.json löschen.")
        drive_list = st.session_state.get(keys.DRIVE_PDFS, {})
        chosen = (st.multiselect("Zuletzt geänderte PDFs", list(drive_list), placeholder="PDFs auswählen")
                  if drive_list else [])
        links = st.text_area("Oder Drive-Links / Datei-IDs einfügen (eine pro Zeile)", height=80)
    pasted = [drive_id(x) for x in links.splitlines() if x.strip()]
    drive_refs = [drive_list[c] for c in chosen] + pasted
    file_order = [f.name for f in uploads] + chosen + [f"Drive-Datei {ref[:6]}" for ref in pasted]
    if file_order:
        st.caption("Reihenfolge der Dateien in jeder Anfrage: "
                   + ", ".join(f"{k}. {n}" for k, n in enumerate(file_order, 1))
                   + " (hochgeladene Dateien zuerst, dann Drive). Gleiche Dateien werden nur einmal gesendet.")
    else:
        st.caption("Keine Datei angehängt: Die Prompts werden ohne Datei gesendet. Möglich sind "
                   + spec.files_hint)
    problems = check_files(provider, [f.name for f in uploads])  # Typen, die der gewählte Anbieter nicht annimmt
    if problems:
        st.error("\n".join(f"- {p}" for p in problems)
                 + "\n\nDer Start ist gesperrt, bis diese Dateien entfernt sind. Die erlaubten Typen stehen in der "
                   "Hilfe (?) am Feld „Dateien“.")

    system = st.text_area("Systemanweisung (optional)", height=80, key=keys.SYSTEM)
    raw = st.text_area("Prompts (mehrere mit einer Zeile --- trennen)", height=260, key=keys.RAW)
    prompts = [p.strip() for p in SEPARATOR.split(raw) if p.strip()]
    talks = [parse_conversation(p) for p in prompts]  # Prompts, die ein früheres Gespräch fortsetzen
    unfinished = [k for k, (turns, own) in enumerate(talks, 1) if turns and not own]
    if any(turns for turns, _ in talks):
        st.caption(f"{sum(1 for turns, _ in talks if turns)} von {len(prompts)} Prompt(s) setzen ein früheres Gespräch "
                   "fort. Der Verlauf steht im Prompt und zählt bei jeder Anfrage als Eingabe.")
    if unfinished:
        st.warning(f"Unter „{TALK_NEW}“ fehlt noch dein neuer Prompt (Prompt {', '.join(map(str, unfinished))}). "
                   "Der Start klappt erst, wenn dort Text steht.")
    c1, c2, c3 = st.columns(3)
    think = effort_field(c1, provider, model, key=spec.effort_key, default=spec.effort_default,
                         tooltip=spec.effort_tooltip)
    field = spec.max_out(bg)
    st.session_state.setdefault(field.key, field.default)
    max_out = c2.number_input("Max. Ausgabe-Token", min_value=MIN_OUT, max_value=field.cap, step=1024, key=field.key,
                              help=field.help)
    kind = label_kind(provider, bg)  # gibt den Standardnamen und den Schlüssel des Namensfelds vor
    naming_on = auto_name and bool(api_keys[namer.name])  # sonst gilt der Standardname
    label = c3.text_input("Name", key=keys.label_key(kind),
                          placeholder="automatisch aus dem Prompt" if naming_on else default_label(kind),
                          help="Leer lassen: Der Name wird aus dem Prompt erzeugt (Seitenleiste „Namen der Einträge“), "
                               "sonst gilt der Standardname. Im Tab „Jobs und Ergebnisse“ lassen sich Name und "
                               "Beschreibung später ändern.")
    if naming_on and spec is not namer and not label.strip():
        st.caption(f"Der Name wird mit {namer.name} erzeugt: Ein Auszug der Prompts (höchstens {NAME_SOURCE_CHARS} "
                   f"Zeichen, ohne Dateien) geht dafür an Google, auch bei einem {provider}-Lauf. Abschalten: "
                   "Seitenleiste, „Namen der Einträge“.")
    cache = False
    if spec.cache:
        st.session_state.setdefault(spec.cache.key, False)
        cache = st.checkbox(spec.cache.label, key=spec.cache.key, help=spec.cache.help)
    code = False
    if spec.code:
        st.session_state.setdefault(spec.code.key, False)
        code = st.checkbox(spec.code.label, key=spec.code.key, help=spec.code.help)
    caption = (spec.background_caption if bg else None) or spec.batch_caption
    st.caption(caption.format(n=len(prompts)))

    # Gesperrt wird nur, was sofort feststeht: die Dateien. Der Text im Feld „Prompts“ kommt erst beim Verlassen des
    # Felds oder mit Strg+Enter beim Server an. Ein Zustand, der daran hängt, liefe dem Tippen hinterher: Der Button
    # wäre grau, obwohl ein Aufruf möglich ist, und ein Klick darauf ginge je nach Timing durch oder verloren (Issue
    # #36). Der Klick übernimmt den Text zuerst und prüft ihn dann hier.
    start = st.button("Im Hintergrund starten" if bg else "Batch starten", type="primary", disabled=bool(problems))
    if (start or starting) and not prompts:
        st.error("Nicht gestartet: Es fehlt noch ein Prompt. Trage ihn im Feld „Prompts“ ein.")
    elif (start or starting) and unfinished:
        st.error(f"Nicht gestartet: Unter „{TALK_NEW}“ fehlt noch dein neuer Prompt "
                 f"(Prompt {', '.join(map(str, unfinished))}).")
    elif start:
        st.session_state[keys.STARTING] = True
        st.rerun()  # der nächste Lauf sperrt die Tabs, bevor er etwas hochlädt
    elif starting:
        log.info("Start: %s, %s, Modell %s, %d Prompt(s), %d Datei(en) und %d aus Drive, Denktiefe %s, max. %d "
                 "Ausgabe-Token", provider, "Hintergrund" if bg else "Batch", model, len(prompts), len(uploads),
                 len(drive_refs), think, int(max_out))
        step = {"text": "Bereite Anfragen vor …"}  # der Schritt, an dem ein Fehler auftritt (Issue #52)
        status: Any = None  # der Statusbereich, gesetzt im with-Block unten

        def progress(text):
            """Zeigt den Schritt im Statusfeld und merkt ihn für die Fehlermeldung."""
            step["text"] = text
            status.update(label=text + HINT)

        try:
            with st.status("Bereite Anfragen vor …" + HINT) as status:
                request = StartRequest(
                    provider=provider, background=bg, model=model, uploads=[(f.name, f.getvalue()) for f in uploads],
                    drive_refs=drive_refs, prompts=prompts, system=system.strip(), think=think, max_out=max_out,
                    cache=cache, code=code, label=label,
                    naming=NamingSettings(auto=naming_on, get_client=naming_client, model=name_model, think=name_think))
                entry, generated, name_error = run_start(client, rt, request, progress)
                status.update(label="Gestartet", state="complete")
            title = entry["label"]
            log.info("Gestartet: %s (%s)", entry["name"], provider)
            st.session_state[keys.SEL] = entry_label(entry)  # der neue Eintrag ist im Jobs-Tab vorausgewählt
            st.session_state[keys.JOBS_SEARCH] = ""  # und eine Suche dort würde ihn vielleicht verstecken
            if bg:
                st.success(f"{entry['name']} läuft bei {spec.background_host}. Im Tab „Jobs und Ergebnisse“ wird der "
                           f"Stand alle {POLL_SECONDS} Sekunden geprüft, die App muss dafür nicht durchgehend laufen.")
            else:
                st.success(f"{entry['name']} läuft. Im Tab „Jobs und Ergebnisse“ wird der Status alle "
                           f"{POLL_SECONDS} Sekunden geprüft.")
            if name_error:
                st.warning(f"{name_error} Der Eintrag heißt „{title}“. Im Tab „Jobs und Ergebnisse“ lässt sich der "
                           "Name ändern.")
            elif generated:
                st.caption(f"Name aus dem Prompt erzeugt: „{title}“. Im Tab „Jobs und Ergebnisse“ lässt er sich "
                           "ändern.")
        except Exception as e:
            shown = step["text"].rstrip(" …")
            log.exception("Start fehlgeschlagen bei „%s“", shown)
            if status is not None:  # sonst bliebe „bitte den Tab nicht wechseln“ stehen, obwohl nichts mehr läuft
                status.update(label=f"Fehlgeschlagen: {shown}", state="error")
            st.error(f"Start fehlgeschlagen bei „{shown}“: {error_text(e)} {log_hint()}")
    tab_lock.empty()  # nach dem Start, auch nach einem Fehler: Die Tabs sind wieder frei, die Meldungen bleiben stehen

with tab_jobs:
    all_jobs = load_jobs()
    name_note = st.session_state.pop(keys.NAME_NOTE, None)  # einmaliger Hinweis (Name erzeugen gescheitert)
    if name_note:
        st.warning(name_note)
    query = st.text_input("Suche", key=keys.JOBS_SEARCH, placeholder="Name, Beschreibung, Prompt, Datei oder ID",
                          help="Zeigt nur Einträge, in denen alle Suchwörter vorkommen (Groß- und Kleinschreibung "
                               "egal). Durchsucht werden Name, Beschreibung, ID, Dateinamen und Prompts."
                          ) if all_jobs else ""
    jobs = search_jobs(all_jobs, query)
    if query.strip():
        st.caption(f"Treffer: {len(jobs)} von {len(all_jobs)} Einträgen.")
    if not all_jobs:
        st.info("Noch nichts gestartet.")
    elif not jobs:
        st.info(f"Kein Eintrag passt zu „{query.strip()}“.")
    else:
        opts = {entry_label(x): x for x in jobs}
        if st.session_state.get(keys.SEL) not in opts:
            st.session_state.pop(keys.SEL, None)
        j = opts[st.selectbox("Eintrag", list(opts), key=keys.SEL)]
        if description := j.get("description"):
            st.caption(description)
        mode_j, grp, job_spec = entry_mode(j), entry_group(j), entry_spec(j)
        kind_txt = ((f"synchron, {grp} Prompts pro Gespräch" if grp > 1 else "synchron") if mode_j == "sync"
                    else (job_spec.background_label or "Hintergrund") if mode_j == "background"
                    else job_spec.batch_label)
        st.caption(f"{j['name']}, {kind_txt}, gesendet: Modell {j['model']}, "
                   f"Denktiefe {j.get('think', 'unbekannt')}, max. {j.get('max_out', '?')} Ausgabe-Token, "
                   f"Dateien: {j['pdf'] or 'keine'}, {len(j['prompts'])} Prompt(s)"
                   + (", Prompt-Cache (1 Stunde)" if j.get("cache") else "")
                   + (", Code-Ausführung" if j.get("code") else ""))
        if mode_j == "sync":
            running = False  # ältere synchrone Einträge: nichts läuft mehr, nichts ist abzufragen
        else:
            info = batch_info(j)
            failed = st.session_state.get(keys.error_count_key(j["name"]), 0) >= MAX_POLL_ERRORS
            running = not ((info and is_done(j, info["state"])) or failed)
        a1, a2, a3, _ = st.columns([1, 1, 1, 2])
        a1.button("Eingaben übernehmen", on_click=reuse_inputs, args=(j,), key=keys.reuse_key(j["name"]),
                  help="Übernimmt Prompts und Einstellungen ins Formular „Neue Anfrage“.")
        with a2.popover("Eintrag löschen", disabled=running):
            st.write("Entfernt den Eintrag samt lokal gesicherter Ergebnisse und erzeugter Dateien aus dem Verlauf. "
                     "Beim Anbieter bleibt alles unverändert.")
            st.button("Ja, endgültig löschen", on_click=delete_entry, args=(j["name"],), key=keys.delete_key(j["name"]))
        with a3.popover("Name und Beschreibung"):
            st.session_state.setdefault(keys.title_key(j["name"]), j["label"])
            st.session_state.setdefault(keys.description_key(j["name"]), j.get("description", ""))
            st.text_input("Name", key=keys.title_key(j["name"]))
            st.text_area("Beschreibung (optional)", key=keys.description_key(j["name"]), height=100,
                         help="Freier Text, den die Suche mit durchsucht, z. B. wofür der Lauf war.")
            st.button("Speichern", on_click=save_details, args=(j,), key=keys.save_key(j["name"]))
            st.button("Name aus dem Prompt erzeugen", on_click=generate_title,
                      args=(j, naming_client, name_model, name_think), key=keys.generate_key(j["name"]),
                      disabled=not api_keys[namer.name],
                      help="Erzeugt den Namen neu, mit den Einstellungen unter „Namen der Einträge“ (Seitenleiste)."
                           if api_keys[namer.name] else f"Dafür fehlt der {namer.name} API-Key (Seitenleiste).")
        job_client = client if job_spec is spec else client_for(job_spec.name)  # jeder Eintrag mit seinem Anbieter
        polling = on_jobs_tab and running and job_client is not None
        st.fragment(run_every=POLL_SECONDS if polling else None)(job_panel)(job_client, j, polling)
