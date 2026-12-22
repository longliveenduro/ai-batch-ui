"""Ergebniszeilen und Verlaufseinträge als benannte Strukturen (Issue #60): Row, Entry, new_row() und new_entry() in
records.py. Die Typen ändern nichts am Format: Zur Laufzeit sind sie gewöhnliche dicts, das JSON im Verlauf bleibt.
Dazu eine Prüfung der Lesezugriffe (Issue #69) und der Parameter-Annotationen (Issue #71) im Quelltext gegen die
Typen."""
import ast
import json
import re
from collections.abc import Callable
from datetime import datetime
from typing import get_type_hints

import pytest

from fakes import claude_errored, make_claude_message, make_interaction, make_openai_body, make_response
from helpers import (
    PACKAGE_DIR,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    ROOT,
    SOURCE_FILES,
    background_entry,
    batch_entry,
    claude_entry,
    finished_background,
    finished_batch,
    finished_claude_batch,
    finished_openai_batch,
    openai_entry,
    read_history,
    row,
    sync_entry,
    write_history,
)

PROMPTS = {"prompt-1": "Frage"}

# Je Zeilenleser zwei Eingaben: eine Antwort und ein Fall ohne Antwort (Fehler, fehlgeschlagen, abgelehnt). Jeder Leser
# baut die Zeile mit new_row(), also muss auch der Fall ohne Antwort genau dieselben Schlüssel haben. Die Leser haben
# verschiedene Signaturen, darum steht je Fall der Name des Lesers und die Liste seiner Argumente.
GEMINI_ANSWER = {"key": "prompt-1", "response": {
    "candidates": [{"content": {"parts": [{"text": "Hallo"}]}, "finishReason": "STOP"}],
    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 5, "thoughtsTokenCount": 7},
    "modelVersion": "gemini-4-carbon"}}
OPENAI_ANSWER = {"custom_id": "prompt-1", "error": None,
                 "response": {"status_code": 200, "body": make_openai_body("Hallo")}}
CLAUDE_ANSWER = {"custom_id": "prompt-1", "result": {"type": "succeeded", "message": make_claude_message("Hallo")}}
READER_CASES = {
    "gemini-batch": ("parse_line", [GEMINI_ANSWER, PROMPTS]),
    "gemini-batch-error": ("parse_line", [{"key": "prompt-1", "error": "Boom"}, PROMPTS]),
    "gemini-background": ("parse_interaction", [make_interaction("Hallo"), "prompt-1", PROMPTS]),
    "gemini-background-failed": ("parse_interaction", [make_interaction("", status="failed"), "prompt-1", PROMPTS]),
    "openai": ("parse_openai_line", [OPENAI_ANSWER, PROMPTS]),
    "openai-error": ("parse_openai_line", [{"custom_id": "prompt-1", "error": {"code": "x", "message": "y"}}, PROMPTS]),
    "openai-background": ("parse_openai_response", [make_openai_body("Hallo"), "prompt-1", PROMPTS]),
    "openai-background-failed": ("parse_openai_response", [make_response("", status="failed"), "prompt-1", PROMPTS]),
    "claude": ("parse_claude_line", [CLAUDE_ANSWER, PROMPTS]),
    "claude-errored": ("parse_claude_line", [{"custom_id": "prompt-1", "result": claude_errored()}, PROMPTS]),
}


@pytest.mark.parametrize("reader, args", READER_CASES.values(), ids=READER_CASES.keys())
def test_every_row_reader_returns_exactly_the_keys_of_Row(app, reader, args):
    result = getattr(app, reader)(*args)
    assert type(result) is dict  # ein TypedDict ist zur Laufzeit ein gewöhnliches dict
    assert set(result) == app.Row.__required_keys__
    assert "secs" in app.Row.__optional_keys__ and "secs" not in result  # nur Zeilen älterer synchroner Einträge


def test_every_function_that_returns_a_Row_has_cases_in_READER_CASES():
    """Ein neuer Zeilenleser (Rückgabetyp Row) gehört in die Fälle oben, sonst bliebe er ungeprüft."""
    source = "\n".join(p.read_text("utf-8") for p in SOURCE_FILES)
    readers = set(re.findall(r"^def (\w+)\(.*\) -> Row:", source, flags=re.M))
    assert readers == {reader for reader, _ in READER_CASES.values()}, "Ein Zeilenleser hat keine Fälle in READER_CASES"


def test_the_reader_in_the_entry_of_every_provider_has_cases_in_READER_CASES(app):
    """Issue #86: Der Zeilenleser steht im Eintrag des Anbieters (Feld parse_line). Ein neuer Anbieter bringt ihn mit,
    und dieser Test verlangt Fälle für ihn: Auch der Fall ohne Antwort muss genau die Schlüssel von Row haben."""
    covered = {reader for reader, _ in READER_CASES.values()}
    for name, spec in app.PROVIDERS.items():
        reader = spec.parse_line.__name__
        assert reader in covered, f"{name}: Der Zeilenleser {reader} hat keine Fälle in READER_CASES"
        assert getattr(app, reader) is spec.parse_line


def test_every_reader_has_a_case_with_an_answer_and_one_without(app):
    answers = {}
    for reader, args in READER_CASES.values():
        answers.setdefault(reader, []).append(bool(getattr(app, reader)(*args)["text"]))
    assert all(sorted(found) == [False, True] for found in answers.values()), answers


# ---------- new_row() ----------
def test_new_row_sets_defaults_for_what_is_left_out(app):
    assert app.new_row(key="prompt-1", model="m", finish="STOP") == {
        "key": "prompt-1", "prompt": "", "text": "", "model": "m", "finish": "STOP", "usage": {}, "error": None,
        "in": 0, "cached": 0, "think": 0, "out": 0}


def test_new_row_has_files_only_when_there_are_any(app):
    assert "files" not in app.new_row(key="k", model="m", finish="STOP")
    assert "files" not in app.new_row(key="k", model="m", finish="STOP", files=[])
    files = [{"id": "file_1"}, {"id": "file_2", "error": "weg"}]
    made = app.new_row(key="k", model="m", finish="STOP", files=files)
    assert made["files"] == files and set(made) == app.Row.__required_keys__ | {"files"}  # Issue #43


def test_new_row_has_tool_only_when_there_are_tool_use_tokens(app):
    """Issue #137: wie files nur in Zeilen, die welche haben. Ältere Zeilen und andere Anbieter haben das Feld nicht."""
    assert "tool" not in app.new_row(key="k", model="m", finish="STOP")
    assert "tool" not in app.new_row(key="k", model="m", finish="STOP", tool=0)
    made = app.new_row(key="k", model="m", finish="STOP", in_=215, tool=1660)
    assert made["tool"] == 1660 and made["in"] == 215  # in bleibt, was der Anbieter als Eingabe nennt
    assert set(made) == app.Row.__required_keys__ | {"tool"} and "tool" in app.Row.__optional_keys__


def test_new_row_writes_the_input_tokens_to_the_field_in(app):
    made = app.new_row(key="k", model="m", finish="STOP", in_=7, cached=3, think=2, out=5)
    assert (made["in"], made["cached"], made["think"], made["out"]) == (7, 3, 2, 5) and "in_" not in made


def test_new_row_gives_every_row_its_own_usage_dict(app):
    first = app.new_row(key="a", model="m", finish="STOP")
    second = app.new_row(key="b", model="m", finish="STOP")
    first["usage"]["x"] = 1
    assert second["usage"] == {}


def test_new_row_keeps_the_usage_and_the_error_object_it_is_given(app):
    usage, error = {"promptTokenCount": 3}, {"code": 400, "message": "Boom"}
    made = app.new_row(key="k", model="m", finish="STOP", usage=usage, error=error)
    assert made["usage"] is usage and made["error"] is error  # wie bei den früheren Literalen: nichts wird kopiert


def test_new_row_is_all_keywords_so_that_a_misspelled_name_is_an_error(app):
    with pytest.raises(TypeError):
        app.new_row(key="k", model="m", finish="STOP", prompt_text="x")  # kein stilles Feld zu viel
    with pytest.raises(TypeError):
        app.new_row(key="k", finish="STOP")  # model fehlt
    with pytest.raises(TypeError):
        app.new_row("k", "m", "STOP")  # nicht positionsweise: vier Zahlen ließen sich leicht vertauschen


# ---------- new_entry() ----------
ARGS = dict(label="Lauf", model="gemini-4-carbon", names=["Buch 1.pdf", "Buch 2.pdf"],
            prompts={"prompt-1": "Eins", "prompt-2": "Zwei"}, system="Sei kurz.", think="high", max_out=32768,
            created="2026-11-30T10:15:49")
ENTRY_KINDS = {
    "gemini": dict(name="batches/abc123", provider=PROVIDER_GEMINI),
    "openai": dict(name="batch_abc123", provider=PROVIDER_OPENAI),
    "claude": dict(name="msgbatch_abc123", provider=PROVIDER_CLAUDE, cache=True, code=True),
    "background": dict(name="bg-20261130-101549-3f9a", provider=PROVIDER_GEMINI, mode="background",
                       interactions={"prompt-1": "v1_a", "prompt-2": "v1_b"}),
}
# Die Felder in der Reihenfolge, in der die früheren Dict-Literale im Hauptskript und in start_background() sie
# schrieben: data/batch_jobs.json sieht bei neuen Einträgen unverändert aus.
COMMON_AFTER_NAME = ["label", "model", "pdf", "pdfs", "prompts", "system", "think", "max_out"]
EXPECTED_ORDER = {
    "gemini": ["name", "provider", *COMMON_AFTER_NAME, "created"],
    "openai": ["name", "provider", *COMMON_AFTER_NAME, "created"],
    "claude": ["name", "provider", *COMMON_AFTER_NAME, "cache", "code", "created"],
    "background": ["name", "provider", "mode", *COMMON_AFTER_NAME, "interactions", "created"],
}


def build(app, kind, **over):
    return app.new_entry(**{**ARGS, **ENTRY_KINDS[kind], **over})


@pytest.mark.parametrize("kind", ENTRY_KINDS)
def test_the_four_kinds_of_entries_keep_their_fields_values_and_order(app, kind):
    entry = build(app, kind)
    assert list(entry) == EXPECTED_ORDER[kind]
    expected = {**ARGS, **ENTRY_KINDS[kind], "pdf": "Buch 1.pdf, Buch 2.pdf", "pdfs": ["Buch 1.pdf", "Buch 2.pdf"]}
    del expected["names"]
    assert entry == expected
    assert type(entry) is dict and json.dumps(entry, ensure_ascii=False).startswith('{"name": ')


def test_new_entry_writes_exactly_the_required_fields_plus_the_four_optional_ones_it_knows(app):
    written = set().union(*(set(build(app, kind)) for kind in ENTRY_KINDS))
    assert written == app.Entry.__required_keys__ | {"mode", "cache", "code", "interactions"}
    for kind in ENTRY_KINDS:
        assert app.Entry.__required_keys__ <= set(build(app, kind)) <= set(app.Entry.__annotations__)


def test_mode_cache_code_and_interactions_are_only_in_the_entry_when_given(app):
    plain = app.new_entry(**ARGS, name="batches/x", provider=PROVIDER_GEMINI)
    assert not {"mode", "cache", "code", "interactions"} & set(plain)
    assert build(app, "claude", cache=False)["cache"] is False  # auch False ist eine Angabe: Der Eintrag nennt sie
    assert build(app, "claude", cache=True)["cache"] is True
    assert build(app, "claude", code=False)["code"] is False  # Code-Ausführung (Issue #43), wie der Cache
    assert build(app, "claude", code=True)["code"] is True
    assert "code" not in build(app, "claude", code=None)


def test_an_entry_without_files_has_pdf_none_and_an_empty_list(app):
    entry = build(app, "openai", names=[])
    assert entry["pdf"] is None and entry["pdfs"] == []


def test_new_entry_stamps_the_start_to_the_second_unless_given_and_keeps_max_out_an_int(app):
    entry = build(app, "gemini", created=None, max_out=32768.0)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", entry["created"])
    assert abs((datetime.now() - datetime.fromisoformat(entry["created"])).total_seconds()) < 60
    assert entry["max_out"] == 32768 and type(entry["max_out"]) is int


def test_new_entry_is_all_keywords_so_that_a_misspelled_name_is_an_error(app):
    with pytest.raises(TypeError):
        app.new_entry(**ARGS, name="n", provider=PROVIDER_GEMINI, sytem="x")  # kein stilles Feld zu viel
    with pytest.raises(TypeError):
        app.new_entry(**{k: v for k, v in ARGS.items() if k != "system"}, name="n", provider=PROVIDER_GEMINI)


# ---------- keyed_prompts() (Issue #61) ----------
def test_keyed_prompts_numbers_the_prompts_from_one_in_the_order_of_the_list(app):
    assert app.keyed_prompts(["Eins", "Zwei", "Drei"]) == {"prompt-1": "Eins", "prompt-2": "Zwei", "prompt-3": "Drei"}
    assert list(app.keyed_prompts(["b", "a"]).values()) == ["b", "a"]
    assert app.keyed_prompts([]) == {}


def test_keyed_prompts_gives_equal_prompts_their_own_keys(app):
    assert app.keyed_prompts(["gleich", "gleich"]) == {"prompt-1": "gleich", "prompt-2": "gleich"}


def test_sort_rows_reads_the_number_that_keyed_prompts_writes(app):
    keys = list(app.keyed_prompts([str(n) for n in range(12)]))  # auch zweistellig: prompt-10 steht nach prompt-9
    assert [r["key"] for r in app.sort_rows([row(key=k) for k in reversed(keys)])] == keys


def test_the_key_of_a_single_request_is_made_in_one_place_only():
    """Vor Issue #61 baute jeder der vier Starts seinen Schlüssel selbst (f"prompt-{i}")."""
    makers = [p.relative_to(ROOT).as_posix() for p in SOURCE_FILES if 'f"prompt-{' in p.read_text("utf-8")]
    assert makers == ["src/aibui/records.py"], makers


# ---------- Speichern und Laden ----------
def finish(app, entry):
    """Was providers.refresh() und der Tab „Jobs und Ergebnisse“ später in den Eintrag schreiben."""
    entry.update(description="Wofür der Lauf war – „Äpfel“", state="ended", error=None, api_model="modell-2026-09-01",
                 rows=[app.new_row(key="prompt-1", prompt="Eins", text="Antwort mit „Umlauten“ und ✓", model="m",
                                   finish="STOP", usage={"input_tokens": 3, "details": {"a": [1, 2]}}, in_=3, think=1,
                                   out=2),
                       app.new_row(key="prompt-2", prompt="Zwei", model="m", finish="unbekannt",
                                   error={"code": 400, "message": "Boom"})])
    return entry


@pytest.mark.parametrize("kind", ENTRY_KINDS)
def test_an_entry_built_with_new_entry_comes_back_unchanged_after_saving_and_loading(app, rt, home, kind):
    entry = build(app, kind)
    app.mutate_jobs(rt.lock, lambda jobs: jobs.insert(0, entry))
    assert app.load_jobs() == [entry] and list(app.load_jobs()[0]) == list(entry)  # auch die Reihenfolge der Felder
    app.mutate_jobs(rt.lock, lambda jobs: jobs[0].update(finish(app, jobs[0])))  # der Endzustand kommt später dazu
    saved = read_history(home)
    assert saved == [finish(app, entry)] and saved[0]["rows"][0]["in"] == 3
    assert app.load_jobs() == saved  # und erneutes Laden ändert nichts


# ---------- ältere Einträge und Zeilen ----------
HELPER_ENTRIES = {
    "batch_entry": batch_entry(), "finished_batch": finished_batch(), "openai_entry": openai_entry(),
    "finished_openai_batch": finished_openai_batch(), "claude_entry": claude_entry(),
    "finished_claude_batch": finished_claude_batch(), "sync_entry": sync_entry(),
    "background_entry": background_entry(), "finished_background": finished_background(),
}


@pytest.mark.parametrize("name", HELPER_ENTRIES)
def test_the_entries_of_the_test_helpers_use_only_fields_of_Entry_and_stay_readable(app, home, name):
    entry = HELPER_ENTRIES[name]
    assert set(entry) <= set(app.Entry.__annotations__), set(entry) - set(app.Entry.__annotations__)
    # ältere Einträge haben nicht alle Pflichtfelder (z. B. kein provider): Sie bleiben lesbar
    write_history(home, [entry])
    loaded = app.load_jobs()[0]
    assert loaded == entry
    assert app.entry_provider(loaded) in (PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE)
    assert app.entry_mode(loaded) in ("batch", "background", "sync") and app.entry_label(loaded)


def test_the_entries_of_the_helpers_include_ones_that_lack_required_fields(app):
    lacking = [name for name, entry in HELPER_ENTRIES.items() if not app.Entry.__required_keys__ <= set(entry)]
    assert "batch_entry" in lacking and "sync_entry" in lacking  # ohne provider: so sahen Einträge vor Issue #8 aus


def test_the_row_of_the_test_helper_uses_only_fields_of_Row(app):
    assert set(row()) == app.Row.__required_keys__
    assert set(row(secs=7)) == app.Row.__required_keys__ | {"secs"} and set(row(secs=7)) <= set(app.Row.__annotations__)


# ---------- Lesen: jeder gelesene Schlüssel ist ein Feld von Entry bzw. Row (Issue #69) ----------
# Beim Bauen ist ein falsch geschriebener Feldname ein TypeError, beim Lesen bleibt er stumm: j.get("provder") liefert
# nur None (Regel 3 in docs/entwickeln.md verlangt .get() für Felder, die ältere Einträge nicht haben), und auch ein
# Typprüfer meldet es nicht. Die Variablennamen im Code dagegen sind verlässlich. Darum sucht der Test mit ast jeden
# Zugriff name["…"] und name.get("…") mit einem Text als Schlüssel und prüft, dass der Schlüssel ein Feld des Typs
# ist, den der Name trägt. Kommt ein neuer Variablenname für einen Eintrag oder eine Zeile dazu, gehört er in diese
# Tabelle. Andere Dicts (z. B. der Ergebnisstand info) bleiben außen vor.
RECORD_VARIABLES = {"j": "Entry", "x": "Entry", "entry": "Entry", "r": "Row", "row": "Row"}


def record_reads(source):
    """Die lesenden Zugriffe name["…"] und name.get("…") mit einem Text als Schlüssel auf einen Namen aus
    RECORD_VARIABLES, als (Typ, Name, Schlüssel, Zeile) nach Zeile geordnet. Schreibende Zugriffe (name["…"] = …) und
    Schlüssel, die kein Text-Literal sind (name[feld]), zählen nicht."""
    reads = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            owner, key = node.value, node.slice
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
              and node.args):
            owner, key = node.func.value, node.args[0]
        else:
            continue
        if (isinstance(owner, ast.Name) and owner.id in RECORD_VARIABLES and isinstance(key, ast.Constant)
                and isinstance(key.value, str)):
            reads.append((RECORD_VARIABLES[owner.id], owner.id, key.value, key.lineno))
    return sorted(reads, key=lambda read: read[3])


def test_every_read_of_an_entry_or_a_row_names_a_field_of_Entry_or_Row(app):
    """Ein Tippfehler wie j.get("provder") liefert nur None und fiele sonst nie auf (Regel 3 und 4)."""
    fields = {name: {*type_.__required_keys__, *type_.__optional_keys__}
              for name, type_ in (("Entry", app.Entry), ("Row", app.Row))}
    seen, wrong = set(), []
    for path in SOURCE_FILES:  # das Hauptskript und alle Module von aibui
        for type_name, variable, key, line in record_reads(path.read_text("utf-8")):
            seen.add(type_name)
            if key not in fields[type_name]:
                wrong.append(f"{path.relative_to(ROOT).as_posix()}:{line}: „{key}“ ist kein Feld von {type_name} "
                             f"(gelesen über {variable})")
    assert seen == set(fields), f"Zugriffe nur auf {sorted(seen)} gefunden: Stimmen die Namen in RECORD_VARIABLES noch?"
    assert not wrong, "\n".join(wrong)


# ---------- Annotationen: Funktionen mit Parametern aus RECORD_VARIABLES tragen Entry bzw. Row (Issue #71) ----------
def record_parameters(source):
    """Alle Funktionsparameter mit einem Namen aus RECORD_VARIABLES als (erwarteter Typ, Funktion, Parameter,
    Annotation oder None, Zeile), nach Zeile geordnet."""
    params = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        args = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        if node.args.vararg:
            args.append(node.args.vararg)
        if node.args.kwarg:
            args.append(node.args.kwarg)
        for arg in args:
            if arg.arg in RECORD_VARIABLES:
                ann = ast.unparse(arg.annotation) if arg.annotation is not None else None
                params.append((RECORD_VARIABLES[arg.arg], node.name, arg.arg, ann, arg.lineno))
    return sorted(params, key=lambda item: (item[4], item[2]))


def test_every_parameter_for_an_entry_or_a_row_is_annotated():
    """Jeder Parameter aus RECORD_VARIABLES trägt die passende Annotation Entry oder Row (Regel 3/4)."""
    expected_types = set(RECORD_VARIABLES.values())
    seen, wrong = set(), []
    for path in SOURCE_FILES:  # das Hauptskript und alle Module von aibui
        rel = path.relative_to(ROOT).as_posix()
        for expected, func, param, ann, line in record_parameters(path.read_text("utf-8")):
            seen.add(expected)
            if ann is None:
                wrong.append(f"{rel}:{line}: {func}({param}) hat keine Annotation (erwartet {expected})")
            elif ann != expected:
                wrong.append(f"{rel}:{line}: {func}({param}) trägt „{ann}“ statt {expected}")
    assert seen == expected_types, (f"Parameter nur für {sorted(seen)} gefunden: "
                                    "Stimmen die Namen in RECORD_VARIABLES noch?")
    assert not wrong, "\n".join(wrong)


def test_history_functions_annotate_Entry(app):
    """load_jobs() liefert list[Entry], mutate_jobs() typisiert seine Änderungsfunktion mit list[Entry] (Issue #71)."""
    assert get_type_hints(app.load_jobs)["return"] == list[app.Entry]
    assert get_type_hints(app.mutate_jobs)["change"] == Callable[[list[app.Entry]], None]


# ---------- Aufbau des Moduls ----------
def test_records_needs_nothing_but_the_standard_library():
    """Das Modul steht in der Liste in aibui/__init__.py über denen, die es benutzen, und braucht selbst keines."""
    imported = set()
    for node in ast.walk(ast.parse((PACKAGE_DIR / "records.py").read_text("utf-8"))):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "records.py importiert ein anderes Modul von aibui"
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"datetime", "typing"}, imported
