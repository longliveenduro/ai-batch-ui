"""Prüft keys.py (Issue #66): Die Schlüssel im Session State und der Widgets stehen im Quelltext nur dort, die festen
als Konstanten, die zusammengesetzten als Funktionen. Ein Schlüssel als Text wäre bei einem Tippfehler kein Fehler,
sondern ein neuer, leerer Schlüssel. Die Werte stehen in diesem Test als Text: Sie sind der Vertrag mit den
Oberflächentests."""
import ast
import inspect
import re

import pytest

from helpers import APP_PATH, ROOT, SOURCE_FILES

# Die festen Schlüssel. Der Name der Konstanten in keys.py ist der Schlüssel in Großbuchstaben.
FIXED_KEYS = {
    "view", "provider", "mode", "system", "raw",
    "auto_name", "name_model", "name_think",
    "model_gemini", "think", "max_batch", "max_bg",
    "model_openai", "effort", "max_openai", "max_openai_bg",
    "model_claude", "effort_claude", "max_claude", "cache_claude", "code_claude", "code_gemini", "code_openai",
    "jobs_search", "sel",
    "starting", "drive_pdfs", "reused_note", "name_note",
}

# Die zusammengesetzten Schlüssel: Funktion -> (Argumente, Schlüssel). Der Name eines Eintrags steht hier wie bei Gemini
# mit „/“, der Schlüssel einer Zeile wie prompt-1.
COMPOSITE_KEYS = {
    "result_key": (("batches/abc",), "res:batches/abc"),
    "error_key": (("batches/abc",), "err:batches/abc"),
    "error_count_key": (("batches/abc",), "errn:batches/abc"),
    "detail_key": (("batches/abc",), "detail:batches/abc"),
    "check_key": (("batches/abc",), "chk:batches/abc"),
    "cancel_key": (("batches/abc",), "cx:batches/abc"),
    "download_key": (("batches/abc",), "dl:batches/abc"),
    "reuse_key": (("batches/abc",), "reuse:batches/abc"),
    "delete_key": (("batches/abc",), "del:batches/abc"),
    "title_key": (("batches/abc",), "title:batches/abc"),
    "description_key": (("batches/abc",), "descr:batches/abc"),
    "save_key": (("batches/abc",), "save:batches/abc"),
    "generate_key": (("batches/abc",), "gen:batches/abc"),
    "prompt_key": (("batches/abc", "prompt-1"), "prompt:batches/abc:prompt-1"),
    "copy_key": (("batches/abc", "prompt-1"), "copy:batches/abc:prompt-1"),
    "history_key": (("batches/abc", "prompt-1"), "hist:batches/abc:prompt-1"),
    "talk_key": (("batches/abc", "prompt-1"), "talk:batches/abc:prompt-1"),
    "file_key": (("batches/abc", "prompt-1", 0), "file:batches/abc:prompt-1:0"),
    "box_key": (("batches/abc", "prompt-1"), "box:batches/abc:prompt-1"),
    "label_key": (("background-gemini",), "label_background-gemini"),
}

SENTINEL = "\0"  # steht anstelle der Argumente, um den festen Anfang eines zusammengesetzten Schlüssels zu finden


@pytest.fixture
def keys(app):
    """Das Modul keys.py, wie die App es lädt."""
    return app.modules["keys"]


def fixed_keys(keys):
    """Die festen Schlüssel von keys.py: Name der Konstanten -> Schlüssel."""
    return {name: value for name, value in vars(keys).items() if name.isupper() and isinstance(value, str)}


def builders(keys):
    """Die Funktionen von keys.py, die zusammengesetzte Schlüssel bauen: Name -> Funktion."""
    return {name: fn for name, fn in vars(keys).items() if inspect.isfunction(fn) and fn.__module__ == keys.__name__}


def composite_prefixes(keys):
    """Der feste Anfang jedes zusammengesetzten Schlüssels: Name der Funktion -> Anfang. Er ergibt sich aus der Funktion
    selbst (alles vor dem ersten Argument) und nicht aus einer zweiten Liste, die abweichen könnte."""
    return {name: fn(*[SENTINEL] * len(inspect.signature(fn).parameters)).split(SENTINEL)[0]
            for name, fn in builders(keys).items()}


# ---------- die Werte ----------
def test_the_fixed_keys_have_the_values_the_ui_tests_and_the_docs_name(keys):
    found = fixed_keys(keys)
    difference = set(found.values()) ^ FIXED_KEYS
    assert not difference, f"keys.py und FIXED_KEYS weichen ab: {sorted(difference)}"
    assert len(found) == len(set(found.values())), "zwei Konstanten haben denselben Schlüssel"
    wrong = sorted(name for name, value in found.items() if name != value.upper())
    assert not wrong, f"Der Name einer Konstanten ist ihr Schlüssel in Großbuchstaben: {wrong}"


@pytest.mark.parametrize("name", sorted(COMPOSITE_KEYS))
def test_a_composite_key_is_built_the_way_the_docs_name_it(keys, name):
    args, expected = COMPOSITE_KEYS[name]
    assert getattr(keys, name)(*args) == expected


def test_keys_py_has_a_function_for_every_composite_key_listed_here_and_no_other(keys):
    difference = set(builders(keys)) ^ set(COMPOSITE_KEYS)
    assert not difference, (f"keys.py und COMPOSITE_KEYS weichen ab: {sorted(difference)}")


def test_no_key_can_collide_with_another(keys):
    """Der Name eines Eintrags ist beliebig: Beginnt ein Anfang wie ein anderer, könnten zwei Schlüssel gleich
    werden."""
    starts = sorted(composite_prefixes(keys).values())
    assert len(starts) == len(set(starts)), "zwei Funktionen beginnen ihren Schlüssel gleich"
    inside = [(a, b) for a in starts for b in starts if a != b and b.startswith(a)]
    assert not inside, f"ein Anfang steht am Anfang eines anderen: {inside}"
    like_fixed = [(key, start) for key in fixed_keys(keys).values() for start in starts if key.startswith(start)]
    assert not like_fixed, f"ein fester Schlüssel beginnt wie ein zusammengesetzter: {like_fixed}"


# ---------- kein Schlüssel als Text außerhalb von keys.py ----------
def is_session_state(node):
    """Ist der Ausdruck st.session_state?"""
    return isinstance(node, ast.Attribute) and node.attr == "session_state"


def is_name(node, name):
    return isinstance(node, ast.Name) and node.id == name


def session_state_names(tree):
    """Die Namen, die im Quelltext für st.session_state stehen: ss = st.session_state, auch in einer Zuweisung wie
    a, ss = x, st.session_state."""
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                pairs = list(zip(target.elts, node.value.elts, strict=False))
            else:
                pairs = [(target, node.value)]
            names |= {t.id for t, value in pairs if isinstance(t, ast.Name) and is_session_state(value)}
    return names


def text_parts(expr):
    """Die Textstücke, aus denen ein Ausdruck einen Schlüssel setzt: der Text selbst, die Seiten einer Verkettung
    ("res:" + name) und die festen Stücke eines f-Strings. Ein Aufruf wie keys.result_key(name) hat keine."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return [expr.value]
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return text_parts(expr.left) + text_parts(expr.right)
    if isinstance(expr, ast.JoinedStr):
        return [part.value for part in expr.values if isinstance(part, ast.Constant)]
    return []


def keys_as_text(source, prefixes):
    """Die Schlüssel, die ein Quelltext als Text enthält, als sortierte Liste von (Zeile, Text). Gesucht wird auf zwei
    Wegen. Erstens, wo ein Schlüssel gebraucht wird: in st.session_state["…"], .get(…), .pop(…), .setdefault(…) und
    "…" in st.session_state sowie als Argument key=… oder …_key=… eines Aufrufs. Zweitens jede Zeichenkette, die wie
    ein zusammengesetzter Schlüssel beginnt (prefixes, z. B. "errn:"): So fällt auch einer auf, der erst in einer
    Variablen landet."""
    tree = ast.parse(source)
    names = session_state_names(tree)

    def is_state(owner):
        return is_session_state(owner) or (isinstance(owner, ast.Name) and owner.id in names)

    found = set()
    for node in ast.walk(tree):
        key = None
        if isinstance(node, ast.Subscript) and is_state(node.value):
            key = node.slice
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args
              and node.func.attr in ("get", "pop", "setdefault") and is_state(node.func.value)):
            key = node.args[0]
        elif (isinstance(node, ast.Compare) and isinstance(node.ops[0], ast.In | ast.NotIn)
              and is_state(node.comparators[0])):
            key = node.left
        elif isinstance(node, ast.keyword) and node.arg and (node.arg == "key" or node.arg.endswith("_key")):
            key = node.value
        if key is not None:
            found |= {(key.lineno, text) for text in text_parts(key)}
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith(prefixes):
            found.add((node.lineno, node.value))
    return sorted(found)


def test_no_key_stands_as_text_outside_keys_py(keys):
    prefixes = tuple(composite_prefixes(keys).values())
    offenders = [f"{path.relative_to(ROOT).as_posix()}:{line}: „{text}“"
                 for path in SOURCE_FILES if path.name != "keys.py"
                 for line, text in keys_as_text(path.read_text("utf-8"), prefixes)]
    assert not offenders, ("Schlüssel stehen als Text im Quelltext, sie gehören nach keys.py:\n"
                           + "\n".join(offenders))


# Gegenprobe: Der Suchlauf muss jede Schreibweise finden und darf anderes nicht melden (id, Quelltext, gefundener Text)
FOUND = [
    ("subscript", 'st.session_state["sel"] = 1', "sel"),
    ("get", 'st.session_state.get("sel")', "sel"),
    ("pop", 'st.session_state.pop("sel", None)', "sel"),
    ("setdefault", 'st.session_state.setdefault("sel", 1)', "sel"),
    ("in", '"sel" in st.session_state', "sel"),
    ("alias", 'ss = st.session_state\nss["sel"] = 1', "sel"),
    ("alias_in_a_tuple", 'x, ss = 1, st.session_state\nss.get("sel")', "sel"),
    ("widget_key", 'st.selectbox("Eintrag", [], key="sel")', "sel"),
    ("field_key", 'Provider(model_key="model_x")', "model_x"),
    ("concatenation", 'st.button("x", key="res:" + name)', "res:"),
    ("f_string", 'st.button("x", key=f"talk:{name}:{row}")', "talk:"),
    ("in_a_variable", 'errn_key = f"errn:{name}"', "errn:"),
    ("in_a_tuple", 'for prefix in ("res:", "err:"):\n    pass', "err:"),
]
SPARED = [
    ("constant", "st.session_state[keys.SEL] = 1"),
    ("function", "st.session_state.get(keys.result_key(name))"),
    ("widget_constant", 'st.button("x", key=keys.reuse_key(name))'),
    ("field_constant", "Provider(model_key=keys.MODEL_GEMINI)"),
    ("field_of_an_entry", 'j.get("provider")'),  # ein Feld des Eintrags, kein Schlüssel
    ("sort_key", 'rows.sort(key=lambda r: r["n"])'),
    ("api_key", "Anthropic(api_key=api_key)"),
    ("not_the_session_state", 'ss = {}\nss["sel"] = 1'),
    ("text", 'text = "Fehler: nichts"'),
    ("docstring", '"""Doku: errn:<n> ist der Zähler."""'),
]


@pytest.mark.parametrize("source, text", [pytest.param(s, t, id=i) for i, s, t in FOUND])
def test_the_search_for_keys_as_text_finds_every_way_to_write_one(keys, source, text):
    found = keys_as_text(source, tuple(composite_prefixes(keys).values()))
    assert text in {t for _, t in found}, source


@pytest.mark.parametrize("source", [pytest.param(s, id=i) for i, s in SPARED])
def test_the_search_for_keys_as_text_spares_what_is_no_key(keys, source):
    assert keys_as_text(source, tuple(composite_prefixes(keys).values())) == [], source


# ---------- nichts Ungenutztes ----------
def test_every_key_in_keys_py_is_used_somewhere(keys):
    used = "\n".join(path.read_text("utf-8") for path in SOURCE_FILES if path.name != "keys.py")
    unused = [name for name in (*fixed_keys(keys), *builders(keys)) if not re.search(rf"\bkeys\.{name}\b", used)]
    assert not unused, f"in keys.py, aber nirgends gebraucht: {unused}"


# ---------- FORM_KEYS ----------
def widget_keys(keys, source):
    """Die Schlüssel, mit denen ein Quelltext Widgets zeichnet (key=keys.NAME oder key=keys.fn(…)): bei einer Konstanten
    ihr Wert, bei einer Funktion der feste Anfang ihres Schlüssels (label_). Schlüssel je Eintrag enthalten ein „:“, sie
    gehören nicht zum Formular und zählen nicht."""
    starts = composite_prefixes(keys)
    used = set()
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.keyword) and node.arg == "key"):
            continue
        value = node.value
        if isinstance(value, ast.Attribute) and is_name(value.value, "keys"):
            used.add(getattr(keys, value.attr))
        elif (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
              and is_name(value.func.value, "keys") and ":" not in starts[value.func.attr]):
            used.add(starts[value.func.attr])
    return used


def test_every_form_widget_with_a_key_is_kept_alive_between_runs(app):
    """Wer ein Formularfeld mit Schlüssel ergänzt, muss es in FORM_KEYS aufnehmen (sonst vergisst Streamlit den Wert,
    sobald das Feld einen Lauf lang fehlt). Die Schlüssel, die das Hauptskript für seine Widgets nennt (aus keys.py),
    sind die gemeinsamen Felder (COMMON_FORM_KEYS), die eines Anbieters stehen in dessen Beschreibung (Issue #62) und
    gehen daraus in FORM_KEYS ein: Nennt das Hauptskript einen solchen Schlüssel, schlägt der Test an. Ausnahmen stehen
    hier mit Begründung."""
    used = widget_keys(app.modules["keys"], APP_PATH.read_text("utf-8"))  # das Hauptskript enthält nur die Oberfläche
    exempt = {"provider": "steht vor jedem st.stop() und fehlt nie",
              "view": "der Tab-Zustand hält Streamlit selbst",
              "sel": "Auswahl im Jobs-Tab: Ihre Optionen ändern sich, ein alter Wert wäre dort ungültig",
              "label_": "Namensfeld je Modus: leer ist der Standardwert (neuer Name), ein Verlust schadet nicht",
              "jobs_search": "Suchfeld im Jobs-Tab: leer ist der Standardwert, ein verlorener Suchtext schadet nicht"}
    assert used - set(exempt) == set(app.COMMON_FORM_KEYS), (
        "Die Schlüssel im Hauptskript und COMMON_FORM_KEYS weichen ab")
    of_providers = {key for spec in app.PROVIDERS.values() for key in spec.form_keys()}
    assert set(app.FORM_KEYS) == set(app.COMMON_FORM_KEYS) | of_providers, "FORM_KEYS und die Formularfelder weichen ab"
    assert len(app.FORM_KEYS) == len(set(app.FORM_KEYS)), "ein Schlüssel steht doppelt in FORM_KEYS"
