# Weiterentwickeln

Für alle, die den Code ändern. Bedienung und Konfiguration stehen in der [README](../README.md).

## Aufbau

Bewusst ohne Klassen und ohne Datenbank: Die Logik steht als Funktionen im Paket `aibui`, die Oberfläche im Hauptskript `src/ai_batch_ui.py`, das Streamlit bei **jeder** Interaktion neu ausführt. Die Module und ihre Reihenfolge stehen im Docstring von `src/aibui/__init__.py`: Ein Modul importiert nur Module, die dort über ihm stehen. Gezeichnet wird nur in `views.py` und `copy_button.py`.

**Ablauf:** `run_start()` (`starts.py`) lädt die Dateien hoch, legt beim Anbieter den Batch oder die Interaktionen an und speichert einen Eintrag. Das Polling-Fragment (`job_panel()` in `views.py`) fragt den Stand ab, sichert fertige Ergebnisse im Eintrag und zeigt sie mit `show_rows()`.

## Spielregeln

1. **Erst README und diese Datei lesen**, dann Hauptskript und passendes Modul. Kleine, gezielte Änderungen. Logik gehört in ein Modul von `aibui`, ein neues Thema in ein neues Modul (eintragen in `__init__.py`). Eine Datei über 1.000 Zeilen wird nach Thema geteilt. `PROVIDERS` steht als letzte Anweisung in `providers.py` (ein Test prüft es).
2. **Prefix stabil halten** (README, „Kosten sparen“): Alles vor oder zwischen den Dateien beeinflusst die Cache-Trefferquote.
3. **Verlauf nur über `mutate_jobs()`** schreiben, über `load_jobs()` lesen. Einen Eintrag baut nur `new_entry()`, aufgerufen allein in `run_start()`. Ein neues Feld kommt als `NotRequired` in `Entry` und `new_entry()` (`records.py`) und wird mit `.get()` gelesen, weil alte Einträge es nicht haben. Jeder gelesene Schlüssel muss ein Feld von `Entry` sein (Test), Funktionen dazu tragen die Annotation `Entry`.
4. **Zeilenform nur in `Row` und `new_row()`** ändern, neue Felder mit Standardwert. Die Zeilenleser (`parse_line()`, `parse_openai_line()`, `parse_openai_response()`, `parse_claude_line()`, `parse_interaction()`) bauen Zeilen nur über `new_row()`, angezeigt wird in `show_rows()`. Sonst gilt Regel 3 (`.get()`, Annotation `Row`).
5. **Lange Arbeit nicht im Hauptskript abwarten:** Jeder Tab-Wechsel unterbricht es. `run_start()` legt nur an, das Polling-Fragment fragt ab. Der Start läuft in einem eigenen Lauf, in dem `lock_tabs()` die Tabs ausgraut (Issue #76).
6. **Widgets mit Code-Zugriff brauchen einen `key`** aus `keys.py`, nie als Text im Code (Test). Voreinstellung mit `setdefault()` ohne `value=`, Zustand nur vor dem Erzeugen des Widgets ändern. Ein neues Formularfeld gehört in `FORM_KEYS`, sonst vergisst Streamlit seinen Wert.
7. **Keine verschachtelten Expander.** In Fragmenten sind Argumente in Timer-Läufen veraltet: Timer mit `st.rerun()` beenden, Bedingungen aus Datei oder Session lesen.
8. **Fehler verständlich melden** (deutsch, mit Hinweis). Geheimnisse, Prompts und Dateiinhalte nie loggen. Ein verschluckter Fehler gehört ins Protokoll (`log.exception()` oder `log.warning()` mit `error_text()`).
9. **Modellverhalten nicht raten:** Doku des Anbieters und rohe `usage`-Daten prüfen.
10. **Kein Aufruf ohne Zeitlimit, keine Warteschleife ohne Frist**, sonst friert die Sitzung ein.
11. **Stil:** deutsche Texte und Kommentare, 4 Leerzeichen, Zeilen bis 120 Zeichen, flache Funktionen, kurze Docstrings. `python -m ruff check` muss grün sein (`--fix` behebt, was automatisch geht, Einstellungen in `pyproject.toml`). Ausnahmen nur als `# noqa: regel` mit Begründung. Einen Formatierer gibt es bewusst nicht.
12. **Eine Aussage steht an einer Stelle.** Was der Code selbst sagt (Modulliste, Felder, Schlüssel, Konstanten), steht nicht in der Doku. README und diese Datei bleiben zusammen bei höchstens fünf DIN-A4-Seiten (rund 2.000 Wörter, Issue #101). `tests/test_docs.py` begrenzt die Wörter (`MAX_DOC_WORDS`), die Grenze wird nur gesenkt, nie angehoben: Neues ersetzt Altes oder kommt in den Code.
13. **Flach bleiben:** `tests/test_complexity.py` begrenzt Komplexität und Wartbarkeit (radon). Die Grenzen werden nur gesenkt, nie angehoben, `python scripts/complexity_report.py` zeigt die Luft bis zu ihnen.
14. **Typen prüfen:** `python -m pyright` muss grün sein (Einstellungen in `pyproject.toml`). Ausnahmen nur als `# pyright: ignore[regel]` mit Begründung, ganze Dateien nur über `ignore` in `pyproject.toml`.

## Rezepte

- **Modell, Preis oder Denktiefen ändern:** `Model(...)` in `MODELS` (`models.py`) anpassen (`prices`, `efforts`, `best=True` bei genau einem Modell je Anbieter, abgelöste Modelle mit `retired=True` für historische Kosten behalten). Dann `PRICES_AS_OF` und `EFFORTS_AS_OF` auf den Tag der echten Prüfung setzen und denselben Tag in der README („Stand der Angaben“) nennen. Prüfen mit `pytest tests/test_models.py tests/test_pricing.py tests/test_efforts.py`.
- **Weiteren Anbieter ergänzen** (Muster: `openai_batch.py` oder `claude_batch.py`): ein Modul mit Client, Upload, Start, Zeilenleser, Status und Abbruch (mit Hintergrund-Modus wie `openai_background.py`, Bausteine in `background.py`), dazu `PROVIDER_…` in `config.py`, ein `Provider(...)` in `PROVIDERS` und die Modelle in `MODELS`. Dazu ein Fake (`tests/fake_*.py`, Re-Export in `tests/fakes.py`) und Tests nach dem Muster von `test_openai.py` samt Eintrag in `test_provider_parity.py`.
- **Neues Formularfeld:** Schlüssel in `keys.py` und `FORM_KEYS`, Feld in `StartRequest`, Weitergabe in der Startfunktion des Anbieters (`providers.py`), Feld in `Entry`, `reuse_inputs()` erweitern.
- **Neuer Dateityp:** Endung in `FILE_TYPES` (`files.py`), Textdateien zusätzlich in `TEXT_EXTENSIONS`. **Neues Ergebnisfeld:** in `Row` und `new_row()`, im Zeilenleser berechnen, in `show_rows()` ausgeben.

## Tests und CI

```bash
pip install -r requirements-dev.txt
pytest                      # alle Tests, ein bis drei Minuten
pytest -m "not ui"          # nur die schnellen Tests ohne Oberfläche
python -m ruff check && python -m pyright
```

Die Tests brauchen weder Internet noch API-Key: Alle Dienste sind durch Ersatzobjekte (`tests/fakes.py`) ersetzt. Einige Tests lesen die Doku (`docs_text()` in `tests/helpers.py`): die Python-Versionen im „Schnellstart“, die Stände mit `PRICES_AS_OF` und `EFFORTS_AS_OF`, das Beispiel für `conf/prices.toml`, die Key-Variablen und die Erwähnung von `.github/workflows/tests.yml`. Wer die README ändert, lässt die ganze Suite laufen.

Der Workflow `.github/workflows/tests.yml` läuft bei Push und Pull Request, auf Knopfdruck und montags um 05:17 UTC (die Abhängigkeiten stehen als `>=` in `requirements.txt`, der Wochenlauf meldet, wenn eine neue Version etwas bricht). Er führt `ruff`, `pytest`, `pyright` und `radon` aus, ohne Key und Secrets. Ändert sich die Python-Version in der README, muss die Matrix im Workflow mitziehen, bei der Mindestversion auch `target-version` in `[tool.ruff]` (sonst schlägt `tests/test_ci.py` an).

## Checkliste vor der Übergabe

- [ ] `pytest`, `ruff` und `pyright` laufen ohne Befund, der Lauf „Tests“ auf GitHub ist grün.
- [ ] Neue Abläufe haben einen Test, auch für ältere Einträge ohne die neuen Felder.
- [ ] Doku nur angepasst, wo sie sonst falsch wäre (Regel 12). Nichts als „mit der echten API geprüft“ ausgeben, was nur simuliert lief.
