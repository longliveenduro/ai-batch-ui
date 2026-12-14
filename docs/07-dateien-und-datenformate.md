# 7. Lokale Dateien und Datenformate

Teil der Dokumentation von AI Batch UI, Übersicht in der [README](../README.md#inhalt).

Die App legt `conf/` (Konfiguration und Zugangsdaten) und `data/` (erzeugte Daten) im **Projektordner** an, neben `src/` und unabhängig vom Arbeitsordner. Projektordner ist der Ordner über `src/`. Mit der Umgebungsvariable `AI_BATCH_UI_HOME` lässt sich ein anderer Ordner festlegen, unter dem beide liegen.

```text
ai-batch-ui/                        # Projektordner
├── README.md
├── docs/                           # Doku: die Abschnitte 2 und 4 bis 14, eine Datei je Abschnitt
├── requirements.txt
├── requirements-dev.txt            # zusätzlich pytest, pyyaml, radon, pyright und ruff, nur für die Tests
├── pytest.ini                      # pytest-Einstellungen
├── pyproject.toml                  # Einstellungen der Werkzeuge: ruff ([tool.ruff]) und pyright ([tool.pyright])
├── src/
│   ├── ai_batch_ui.py              # Hauptskript: nur die Oberfläche
│   └── aibui/                      # Paket mit der Logik, ein Modul je Thema (Abschnitt 8)
├── tests/                          # automatisierte Tests (Abschnitt 9.3)
├── .github/workflows/tests.yml     # GitHub Actions: führt ruff, pytest, pyright und radon automatisch aus (Abschnitt 9.5)
├── .streamlit/config.toml          # optional, Streamlit-Einstellungen (aus dem Arbeitsordner gelesen)
├── conf/                           # Konfiguration und Zugangsdaten, GEHEIM
│   ├── credentials.json            # optional: Drive-OAuth-Client (von Hand hineinlegen)
│   ├── prices.toml                 # optional: eigene Preise (Abschnitt 6.6)
│   └── token.json                  # automatisch: Drive-Login
└── data/                           # erzeugte Daten
    ├── batch_jobs.json             # Verlauf + Ergebnisse (+ batch_jobs.tmp beim Schreiben)
    ├── batch_jobs.defekt-<ts>.json # Sicherung, falls batch_jobs.json beschädigt war
    ├── pdf_files.json              # Datei-Hash -> Files-API-Name (Gemini)
    ├── openai_files.json           # Datei-Hash -> Datei-ID (OpenAI Files API)
    ├── claude_files.json           # Datei-Hash -> Datei-ID (Files API von Anthropic)
    ├── logs/
    │   └── ai-batch-ui.log         # Protokoll der App (Issue #52), dazu ai-batch-ui.log.1 bis .3
    ├── requests_<unixzeit>.jsonl   # je Gemini-Batch die exakt gesendeten Anfragen
    ├── requests_openai_<unixzeit>.jsonl  # dasselbe für OpenAI-Batches
    └── requests_claude_<unixzeit>.jsonl  # dasselbe für Claude-Batches
```

**Lage von Hauptskript und Paket.** `README.md`, `requirements*.txt` und `pytest.ini` bleiben im Projektordner, weil Werkzeuge sie dort erwarten. Der Ordner `aibui/` muss **neben** `ai_batch_ui.py` liegen: Streamlit nimmt den Ordner des Hauptskripts in den Suchpfad für Importe auf. Liegen beide noch direkt im Projektordner (flaches Layout, älterer Stand), läuft die App ebenfalls: `conf/` und `data/` entstehen dann im Ordner mit dem Paket und damit an derselben Stelle. Für bestehende Installationen genügt es, das Hauptskript **und** den Ordner `aibui/` nach `src/` zu verschieben. `conf/` und `data/` bleiben unverändert, nur der Startbefehl ändert sich zu `streamlit run src/ai_batch_ui.py`.

**Tipp:** `data/batch_jobs.json` vor einem Update der App kopieren, denn Ergebnisse sind nach Ablauf der Aufbewahrung bei Google nicht neu abrufbar.

Empfohlene `.gitignore`:

```text
conf/credentials.json
conf/token.json
data/
.streamlit/secrets.toml
__pycache__/
.pytest_cache/
```

## `data/batch_jobs.json`: Liste von Einträgen, neueste zuerst

Ein Eintrag ist ein JSON-Objekt, eine Zeile seiner Ergebnisse ein weiteres. Beide haben im Code einen Namen: `Entry` und `Row` in `src/aibui/records.py` (Issue #60). Es sind `TypedDict`s, zur Laufzeit also gewöhnliche dicts: Das JSON blieb dabei unverändert, und beim Lesen und Schreiben wird nichts geprüft. Welchen Typ ein Feld hat, steht nur dort. Hier steht, was die Felder bedeuten, jedes einmal (ein Test gleicht die Feldnamen mit den Typen ab). Gebaut werden Einträge und Zeilen nur von `new_entry()` und `new_row()`, nie als Dict-Literal. Einen Eintrag baut beim Start an einer einzigen Stelle `run_start()` (`src/aibui/starts.py`, Issue #61) und speichert ihn vorn im Verlauf, eine Zeile der Zeilenleser des Anbieters (Abschnitt 8).

Ein Batch-Eintrag von Gemini mit Endzustand (die Felder `state`, `rows`, `error` und `api_model` kommen erst, wenn der Batch einen Endzustand hat):

```json
{
  "name": "batches/9bo5q27hzqyh6unvm1z9slccnav15hnkybmy",
  "provider": "Gemini",
  "label": "gemini-20261019-1437",
  "model": "gemini-4-carbon",
  "pdf": "Buch 1.pdf, Buch 2.pdf",
  "pdfs": ["Buch 1.pdf", "Buch 2.pdf"],
  "prompts": {"prompt-1": "…", "prompt-2": "…"},
  "system": "",
  "think": "high",
  "max_out": 32768,
  "created": "2026-10-19T14:38:00",
  "state": "JOB_STATE_SUCCEEDED",
  "rows": [],
  "error": null,
  "api_model": "models/gemini-4-carbon"
}
```

### Felder eines Eintrags

| Feld | Bedeutung |
|---|---|
| `name` | die ID des Laufs. Bei einem Batch die ID beim Anbieter (Gemini `batches/…`, OpenAI `batch_…`, Claude `msgbatch_…`), im Hintergrund-Modus ein lokaler Name `bg-<Datum>-<Uhrzeit>-<Zufall>`. |
| `provider` | **Pflichtfeld** (Issue #8): `Gemini` (`PROVIDER_GEMINI`), `OpenAI` (`PROVIDER_OPENAI`) oder `Claude` (`PROVIDER_CLAUDE`), in Batch-, Hintergrund-, OpenAI- und Claude-Einträgen. Neue Einträge schreiben es immer. Einträge von vor Issue #8 haben das Feld nicht und stammen alle von Gemini (auch die älteren synchronen). Die App ergänzt es nicht nachträglich (seit Issue #34 gibt es keine Migrationen mehr), liest solche Einträge aber als Gemini-Einträge: `entry_provider()` liest das Feld mit `.get()` und nennt Gemini, wenn es fehlt oder der Wert unbekannt ist. |
| `label` | der Name des Eintrags: eingetippt, aus dem Prompt erzeugt oder der Standardname `<Art>-<Datum>-<Uhrzeit>` (Art: `gemini` für einen Gemini-Batch, `background-gemini` im Hintergrund, `openai` oder `claude`; Gemini-Batches von vor Issue #7 heißen `batch-…` und Hintergrund-Einträge von vor Issue #32 `background-…`, beide behalten ihren Namen). Ihn ändert nur der Tab „Jobs und Ergebnisse“, der Anbieter behält den Namen vom Start (Claude bekommt nie einen). |
| `model` | das Modell, das gesendet wurde. |
| `pdf`, `pdfs` | die Dateien des Laufs in der Reihenfolge der Anfrage: `pdfs` als Liste der Namen, `pdf` als ein Text mit den Namen, durch Komma getrennt (`null` ohne Dateien). Die Felder heißen so aus der Zeit, als nur PDFs möglich waren. Seit Issue #16 enthalten sie die Namen **aller** angehängten Dateien (Dokumente, Text, Bilder, Audio, Video). Die Namen blieben, damit ältere Einträge ohne Umstellung lesbar sind. |
| `prompts` | die gesendeten Prompts, je Schlüssel (`prompt-1`, `prompt-2`, …) ein Text. |
| `system` | die Systemanweisung, leer ohne. |
| `think` | die Denktiefe, wie gesendet. |
| `max_out` | die Grenze für die Ausgabe-Token, wie gesendet. |
| `created` | der Zeitpunkt des Starts, auf die Sekunde. Der Preisstand dieses Tages gilt für die geschätzten Kosten. |
| `mode` | `background` im Hintergrund-Modus, `sync` bei älteren synchronen Einträgen. Ein Batch-Eintrag hat das Feld nicht: `entry_mode()` liest ihn dann als `batch`. |
| `interactions` | nur im Hintergrund-Modus: ordnet jedem Prompt-Schlüssel die ID seiner Interaktion bei Google zu. |
| `cache` | nur bei Claude: `true`, wenn die Dateien eine Cache-Marke trugen. Einträge ohne das Feld gelten als „aus“. |
| `description` | eine freie Beschreibung. Sie fehlt, bis im Tab „Jobs und Ergebnisse“ einmal „Speichern“ geklickt wurde (leer ist erlaubt). |
| `state` | der Endzustand des Laufs. Gemini-Batch: der Zustand der Batch API, wie im Beispiel oben. OpenAI: der Status der Batch API in Kleinbuchstaben (`completed`, `failed`, `expired`, `cancelled`). Claude: der `processing_status` der Message Batches API, gesichert wird nur der Endzustand `ended`. Hintergrund: `completed`, `cancelled` oder `failed` (klein geschrieben, wie bei OpenAI). Er steht, wie `rows`, `error` und `api_model`, erst in der Datei, wenn der Lauf einen Endzustand hat, im Hintergrund also, wenn alle Interaktionen beendet sind. Ältere synchrone Einträge: siehe unten. |
| `rows` | die Ergebniszeilen, eine je Prompt (siehe „Felder einer Ergebniszeile“). |
| `error` | der Fehlertext des ganzen Laufs, sonst `null`. Im Hintergrund-Modus von Gemini, wenn alle Läufe fehlschlagen, der Fehler der ersten Zeile, also auch das Fehlerobjekt der API. Bei Claude steht hier immer `null`: Die Message Batches API kennt keinen Fehler für den ganzen Batch, jeder Fehler gehört zu einer Zeile in `rows`. |
| `api_model` | das Modell, das die API gemeldet hat: bei Gemini und OpenAI aus den Batch-Daten (`models/gemini-4-carbon`, `gpt-6-astra-<datum>`), bei Claude aus den Antworten, denn die Batch-Daten selbst nennen keines, im Hintergrund aus den Interaktionen. |
| `group`, `chat` | nur ältere synchrone Einträge: die Zahl der Prompts pro Gespräch (`group`). Die ältesten kennen nur `chat` (alles ein Gespräch). |

### Hintergrund-Einträge

Ein Hintergrund-Eintrag hat zusätzlich `mode` und `interactions`, `state` kommt wie beim Batch erst am Ende:

```json
{
  "name": "bg-20261112-230500-3f9a",
  "provider": "Gemini",
  "mode": "background",
  "label": "background-gemini-20261112-2305",
  "model": "gemini-4-carbon",
  "pdf": "Buch.pdf",
  "pdfs": ["Buch.pdf"],
  "prompts": {"prompt-1": "…", "prompt-2": "…"},
  "system": "",
  "think": "high",
  "max_out": 262144,
  "interactions": {"prompt-1": "v1_…", "prompt-2": "v1_…"},
  "created": "2026-11-12T23:05:00",
  "state": "completed",
  "rows": [],
  "error": null,
  "api_model": "gemini-4-carbon"
}
```

Solange eine Interaktion läuft, steht `state` nicht in der Datei. Google bewahrt die Interaktionen bei kostenpflichtigen Konten bis zu 55 Tage auf (in AI Studio auf 7, 14, 28 oder 55 Tage einstellbar), bei kostenlosen 1 Tag. Danach sind sie dort weg, das lokal gesicherte Endergebnis bleibt.

### Ältere synchrone Einträge

Den Modus gibt es nicht mehr, vorhandene Einträge bleiben les- und löschbar. Ihre Zeilen wuchsen live. `state` schrieb zuletzt der Thread der alten App: `RUNNING`, `DONE`, `FAILED` (mit Feld `error`), `CANCELLED`. `INTERRUPTED` wird **nicht gespeichert**, sondern in `legacy_sync_panel()` abgeleitet: Steht `RUNNING` in der Datei (oder fehlt `state`), wurde der Lauf mit der App beendet, ein Thread lebt nicht mehr. Neue synchrone Einträge entstehen nicht. Der Eintrag wird weder abgefragt noch verändert, nur gelesen, übernommen, fortgesetzt oder gelöscht.

### Felder einer Ergebniszeile

Eine Zeile in `rows` gilt für alle Modi und Anbieter und hat dieselbe Form. Erzeugt wird sie von `parse_line()` (Gemini-Batch), `parse_openai_line()` (OpenAI), `parse_claude_line()` (Claude) und `parse_interaction()` (Hintergrund), und alle vier bauen sie mit `new_row()`: Ein Test prüft, dass jeder genau die Felder von `Row` liefert.

```json
{
  "key": "prompt-1",
  "prompt": "…",
  "text": "Antworttext ohne Denk-Teile",
  "model": "gemini-4-carbon",
  "finish": "STOP",
  "usage": {"promptTokenCount": 80259, "cachedContentTokenCount": 0, "thoughtsTokenCount": 2188, "candidatesTokenCount": 1133},
  "error": null,
  "in": 80259, "cached": 0, "think": 2188, "out": 1133,
  "secs": 42
}
```

| Feld | Bedeutung |
|---|---|
| `key` | der Schlüssel des Prompts im Eintrag (`prompt-1`, …), `?`, wenn die Ergebniszeile des Anbieters keinen nennt. |
| `prompt` | der gesendete Prompt, leer, wenn der Eintrag den Schlüssel nicht kennt. |
| `text` | der Antworttext ohne Denk-Teile. |
| `model` | das Modell laut Antwort, `unbekannt`, wenn sie keines nennt. |
| `finish` | der Abschlussgrund: `STOP`, `MAX_TOKENS` oder sonst der Grund der API (je Anbieter unten). |
| `usage` | die Nutzungsdaten der Antwort, wie die API sie nennt. |
| `error` | ein Text, bei Gemini auch das Fehlerobjekt der API, ohne Fehler `null` (je Anbieter unten). |
| `in`, `cached`, `think`, `out` | die Token: Eingabe (einschließlich der aus dem Cache), davon aus dem Cache, Denken und Ausgabe ohne Denken. |
| `secs` | nur in Zeilen älterer synchroner Einträge: die Dauer in Sekunden. |

Was die vier Leser je Anbieter eintragen:

- **OpenAI** (`parse_openai_line()`): `error` ist immer ein Text `code: Meldung`. `usage` ist das `usage`-Objekt der Antwort, `out` die Ausgabe ohne Denk-Token. `finish` ist `STOP` (Status `completed`), `MAX_TOKENS` (`incomplete` wegen `max_output_tokens`) oder sonst der Grund bzw. Status.
- **Claude** (`parse_claude_line()`): `error` ist ein Text `Art: Meldung (request_id: …)`. `usage` ist das `usage`-Objekt der Antwort, `in` die Summe aus `input_tokens`, `cache_read_input_tokens` und `cache_creation_input_tokens`, `cached` der gelesene Teil, `think` der Wert `output_tokens_details.thinking_tokens` (0, wenn er fehlt) und `out` die Ausgabe ohne Denk-Token. `finish` ist `STOP` (`end_turn`), `MAX_TOKENS` (`max_tokens`) oder sonst der `stop_reason` in Großbuchstaben, bei Anfragen ohne Antwort (Fehler, Abbruch, Ablauf) `unbekannt`. Abgebrochene und abgelaufene Anfragen tragen als `error` „Abgebrochen …“ bzw. „Abgelaufen …“.
- **Hintergrund** (`parse_interaction()`): `usage` ist das `usage`-Objekt der Interaktion (`total_input_tokens` usw., über alle Schritte), der Text die Summe aller Schritte vom Typ `model_output`. `finish` ist `STOP` (Status `completed`), `MAX_TOKENS` (`incomplete`) oder der Status in Großbuchstaben.
- **Ältere synchrone Einträge**: Übersprungene Prompts eines abgebrochenen Gesprächs haben `error` = „Übersprungen: …“.

### Ältere Einträge und Zeilen

Ältere Einträge können Felder nicht haben (`system`, `pdfs`, `think`, `group`, `description`, `state`, `rows` …), ältere Zeilen auch nicht (`model`, `finish`, `usage`). `Entry` und `Row` beschreiben, was die aktuelle Fassung schreibt, gelesen wird deshalb **immer optional** (`.get()`). Wie neue Felder dazukommen, steht in Abschnitt 9.1, Regel 3 und 4.

## `data/pdf_files.json`

```json
{"<sha256 des Dateiinhalts>": "files/<id der Gemini Files API>"}
```

Der Schlüssel ist der SHA-256 des Inhalts, gleich welchen Typs die Datei hat. Der Dateiname stammt aus der Zeit, als nur PDFs hochgeladen wurden. Bei einer wiederverwendeten Datei steht in der Anfrage der MIME-Typ, den die Files API für sie führt.

## `data/openai_files.json`

```json
{"<sha256 des Dateiinhalts>": "file-<id der OpenAI Files API>"}
```

Getrennt von `pdf_files.json`, weil dieselbe Datei bei jedem Anbieter eine andere Kennung hat. Vor jeder Wiederverwendung fragt die App die Datei bei OpenAI ab und lädt neu hoch, wenn sie abgelaufen oder gelöscht ist (hier nach 3 Tagen).

## `data/claude_files.json`

```json
{"<sha256 des Dateiinhalts>": "file_<id der Files API von Anthropic>"}
```

Getrennt von den anderen Merklisten, weil dieselbe Datei bei jedem Anbieter eine andere Kennung hat. Vor jeder Wiederverwendung fragt die App die Metadaten der Datei bei Anthropic ab (`files.retrieve_metadata`) und lädt neu hoch, wenn die Datei fehlt oder nicht mehr mindestens `CLAUDE_FILE_MIN_LEFT` (26 Stunden) lebt. Die Metadaten einer abgelaufenen Datei liefert die API noch eine Weile. Darum zählt die Ablaufzeit (`expires_at`) und nicht, ob die Abfrage gelingt.

## `data/logs/ai-batch-ui.log`

Das Protokoll der App (Issue #52): eine Zeile je Ereignis mit Zeit, Stufe, Logger und Meldung. Dieselben Zeilen erscheinen im Terminal, in dem `streamlit run` läuft. So sieht ein Start mit einer PDF aus:

```text
2026-11-30 10:15:03 INFO    aibui: Protokoll in …/data/logs/ai-batch-ui.log. Python 3.12.3, streamlit 1.67.0, google-genai 3.6.1, openai 3.60.0, anthropic 2.14.0
2026-11-30 10:15:03 INFO    aibui.network: Zu den Servern *.googleapis.com, *.openai.com, *.anthropic.com versucht die App IPv4 vor IPv6 (Liste IPV4_FIRST_HOSTS in config.py).
2026-11-30 10:15:41 INFO    aibui.app: Start: Gemini, Batch, Modell gemini-4-carbon, 1 Prompt(s), 1 Datei(en) und 0 aus Drive, Denktiefe high, max. 32768 Ausgabe-Token
2026-11-30 10:15:41 INFO    aibui.gemini: Gemini: lade „Der Antichrist.pdf“ hoch (application/pdf, 391 KB)
2026-11-30 10:15:44 INFO    aibui.gemini: Gemini: „Der Antichrist.pdf“ ist oben nach 2.9 s (files/abc123, Status PROCESSING)
2026-11-30 10:15:48 INFO    aibui.gemini: Gemini: „Der Antichrist.pdf“ ist fertig (files/abc123, 4.0 s seit dem Hochladen)
2026-11-30 10:15:48 INFO    aibui.gemini: Gemini: lade 1 Anfrage(n) als requests_1796103101.jsonl hoch (315 B)
2026-11-30 10:15:49 INFO    aibui.gemini: Gemini: Batch angelegt: batches/def456 (Modell gemini-4-carbon, Anfragen in files/jsonl1)
2026-11-30 10:15:49 INFO    aibui.app: Gestartet: batches/def456 (Gemini)
```

Wo ein Start hängt, zeigt die **letzte Zeile**: Sie nennt den Schritt, der nicht fertig wurde (hier „lade … hoch“), und danach folgt nichts. Fehler stehen als ERROR oder WARNING mit Traceback darin. Nie im Protokoll stehen der Text eines Prompts, der Inhalt einer Datei und API-Keys: `mask_secrets()` macht Muster von Schlüsseln und Zugriffstoken in jeder Zeile unkenntlich, auch im Traceback. Ab `LOG_MAX_BYTES` beginnt eine neue Datei, es bleiben `LOG_BACKUPS` ältere. Lässt sich die Datei nicht anlegen (Ordner schreibgeschützt), läuft die App weiter, und die Meldungen erscheinen nur im Terminal.

## `data/requests_<unixzeit>.jsonl`

Eine Zeile pro Prompt, genau das, was an die Batch-API ging (Anfrageformat `GenerateContentRequest`, Feldnamen in snake_case):

```json
{"key": "prompt-1", "request": {
  "contents": [{"role": "user", "parts": [
    {"file_data": {"mime_type": "application/pdf", "file_uri": "https://generativelanguage.googleapis.com/v1beta/files/…"}},  // je Datei, mit ihrem MIME-Typ
    {"text": "Prompt-Text"}]}],
  "generation_config": {"max_output_tokens": 32768, "thinking_config": {"thinking_level": "high"}},
  "system_instruction": {"parts": [{"text": "…"}]}}}
```

Nützlich zur Kontrolle: `grep -o '"thinking_level": "[a-z]*"' data/requests_*.jsonl | sort | uniq -c`.

## `data/requests_openai_<unixzeit>.jsonl`

Eine Zeile pro Prompt, im Format der OpenAI Batch API (Responses-Endpunkt):

```json
{"custom_id": "prompt-1", "method": "POST", "url": "/v1/responses", "body": {
  "model": "gpt-6-astra",
  "instructions": "…",
  "input": [{"role": "user", "content": [
    {"type": "input_file", "file_id": "file-…"},
    {"type": "input_text", "text": "Prompt-Text"}]}],
  "max_output_tokens": 32768,
  "reasoning": {"effort": "high"}}}
```

`instructions` (Systemanweisung) und `reasoning` (Denktiefe) fehlen, wenn nichts gesetzt ist („Standard“). Kontrolle: `grep -o '"effort": "[a-z]*"' data/requests_openai_*.jsonl | sort | uniq -c`.

## `data/requests_claude_<unixzeit>.jsonl`

Eine Zeile pro Prompt, genau die Anfrage, die an die Message Batches API ging (das SDK bekommt dieselben Einträge als Liste):

```json
{"custom_id": "prompt-1", "params": {
  "model": "claude-sonnet-5-5",
  "max_tokens": 32768,
  "system": "…",
  "output_config": {"effort": "high"},
  "messages": [{"role": "user", "content": [
    {"type": "document", "source": {"type": "file", "file_id": "file_…"}, "cache_control": {"type": "ephemeral", "ttl": "1h"}},
    {"type": "text", "text": "Prompt-Text"}]}]}}
```

`system` (Systemanweisung) und `output_config` (Denktiefe) fehlen, wenn nichts gesetzt ist („Standard“). Bilder stehen als `image`-Block. `cache_control` trägt nur die letzte Datei, und nur, wenn das Kästchen „Prompt-Cache“ an war. Kontrolle: `grep -o '"effort": "[a-z]*"' data/requests_claude_*.jsonl | sort | uniq -c`.

## Gesprächsverlauf im Prompt (Fortsetzung eines Gesprächs)

„Gespräch fortsetzen“ speichert nichts Neues in `batch_jobs.json`. Der Verlauf ist reiner Text im Prompt des neuen Eintrags und sieht so aus (`conversation_text()`):

```text
Unten steht der bisherige Verlauf unseres Gesprächs: meine früheren Prompts und deine Antworten dazu. …

[Bisheriger Gesprächsverlauf]

[Runde 1: Mein Prompt]
<früherer Prompt>

[Runde 1: Deine Antwort dazu]
<Antwort des Modells>

[Runde 2: Mein Prompt]
…

[Ende des bisherigen Gesprächsverlaufs]

[Mein neuer Prompt]
<der neue Prompt, vom Benutzer geschrieben>
```

- Jede Marke steht allein in ihrer Zeile. `parse_conversation()` liest den Text wieder ein. Ist der Aufbau durcheinander (z. B. von Hand bearbeitet), gilt der Prompt als gewöhnlicher Prompt und wird beim nächsten Fortsetzen nicht abgeflacht. Fehlt nur die Marke `[Mein neuer Prompt]`, zählt der Rest nach dem Ende des Verlaufs als neuer Prompt.
- Frühere Prompts und Antworten gehen durch `talk_safe()`: Eine Zeile nur mit `---` würde im Formular die Prompts trennen und wird zu `***` (in Markdown dieselbe Trennlinie). Zeilen, die wie eine Marke aussehen, bekommen einen Rückstrich. Das ist wiederholbar, ohne dass sich etwas ändert.
- Beim Fortsetzen holt `history_turns()` die Runden aus dem Eintrag. Beginnt der erste Prompt selbst mit einem Verlauf, wird dieser davor eingereiht, statt zu verschachteln.
