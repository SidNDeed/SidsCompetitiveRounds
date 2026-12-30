"""MDPL class K: rule K's store census admits by hand the account deletion's three arming forms (the integrator's
ruling of 17 Nov 2026 12:03:04Z, Q1; the third with batch B, 24 Dec 2026).

closed_walk.K_ADMITTED_STORES holds three rows: main.py's `setattr(db, name, fn)` in _deletion_arm_every_statement,
and in that function's undo `delattr(db, name)` and `setattr(db, name, former[name])`, which puts back what stood
under the name when the arming began. The census reads the names each form stores from the code at walk
time (the keys of the function's dict `installed`) and records them as stores of those names.

1. THE ROWS. Each row names main.py, its function and place, its form, the dict and the reviewed count, and carries
   a reason. No row holds a stored name. Over main.py as it stands, the census refuses nothing and records the
   names it reads at the forms' lines. Those names are the four the review read (execute, flush, commit and
   begin_nested): this test pins them, the admission does not.
2. A MUTANT PER SITE. Without one row, the census refuses that row's form at its line, as it does today, and the
   other forms stay admitted. With all rows it refuses nothing (the control).
3. THE CONTROLS ASKED, each plant with a twin (the same place, an edit that leaves the reading whole):
   - a third dynamic setattr in main.py stays refused, both in another function and as a second copy in the same
     loop;
   - the admission without its names refuses as today: rows whose dict the function never binds give exactly the
     refusals of the module read with no file;
   - a fifth key, a missing key, a key that is not a constant, and a use of the dict the reading does not account
     for each make every form refused;
   - THE THIRD ROW ADMITS THE UNDO AND NOTHING ELSE: beside it in undo's loop, a setattr under another name, on
     another object or of another value stays refused, each at its own line, while the three forms stay admitted; a
     second copy of its text refuses both copies; its text outside undo is refused. And the undo's one statement and
     the one binding of `former` are pinned as they were read;
   - a rule K-m read of a method named flush is refused by the recorded store. The class is planted in a module
     file named main.py that holds the arming function as main.py has it. The same read of a method named
     flushed is not refused. With no admission row, the read is refused as today, by the census's refusal.
4. MDPL CLASS K2 (the ruling of 17 Nov 2026 14:10:47Z, 1): the rows read `installed` and the loop's `name`
   through the resolver, so a binding of either name in any form the resolver knows refuses every row. One plant
   per form and place, each with a twin (the same edit under another identifier) that stays admitted; and a
   check that each plant adds exactly one binding and that the plants cover every kind the resolver's _collect
   gives a plain name.
Every part reads main.py's source and imports closed_walk; none imports main."""
import ast
import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import closed_walk as cw  # noqa: E402
from closed_walk import Unclassified  # noqa: E402

MAIN = os.path.normpath(os.path.join(HERE, "..", "api", "main.py"))
FN = "_deletion_arm_every_statement"
SET_FORM = "setattr(db, name, fn)"
DEL_FORM = "delattr(db, name)"
BACK_FORM = "setattr(db, name, former[name])"
UNDO_LINE = "                " + BACK_FORM + " if name in former else " + DEL_FORM
REVIEWED = {"execute", "flush", "commit", "begin_nested"}
TODAY = "a %s whose name no constant gives"


@pytest.fixture(autouse=True)
def _fresh_census_cache(monkeypatch):
    monkeypatch.setattr(cw, "_STORE_CENSUS", {})


def _source():
    with open(MAIN, encoding="utf-8") as fh:
        return fh.read()


def _census(tree, path=MAIN):
    cw._STORE_CENSUS.clear()
    return object.__new__(cw.Bindings)._store_census(tree, path)


def _fn(tree):
    got = [st for st in tree.body if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef))
           and st.name == FN]
    assert len(got) == 1
    return got[0]


def _form_line(tree, form):
    got = [c.lineno for c in ast.walk(_fn(tree)) if isinstance(c, ast.Call) and ast.unparse(c) == form]
    assert len(got) == 1, form
    return got[0]


def _edit(src, anchor, new_lines=(), replace=False):
    """`src` with `new_lines` put after the one line equal to `anchor`, or in its place."""
    lines = src.split("\n")
    hits = [i for i, line in enumerate(lines) if line == anchor]
    assert len(hits) == 1, (anchor, len(hits))
    i = hits[0]
    lines[i:i + 1] = list(new_lines) if replace else [lines[i]] + list(new_lines)
    return "\n".join(lines)


def _rows_refused(tree):
    """The refusals of the three forms, in the rows' order, which is the census's own: undo's two share a line."""
    got = [(_form_line(tree, SET_FORM), TODAY % "setattr"), (_form_line(tree, DEL_FORM), TODAY % "delattr"),
           (_form_line(tree, BACK_FORM), TODAY % "setattr")]
    assert got == sorted(got)
    return got


# --- 1. the rows ----------------------------------------------------------------------------------------------

def test_k_rows_name_main_py_a_place_a_form_a_dict_a_count_and_a_reason():
    rows = cw.K_ADMITTED_STORES
    assert [r[3] for r in rows] == [SET_FORM, DEL_FORM, BACK_FORM]
    assert [r[2] for r in rows] == [FN, "undo", "undo"]
    for r in rows:
        assert len(r) == 7 and r[0] == "main.py" and r[1] == FN and r[4] == "installed" and r[5] == 4
        assert isinstance(r[6], str) and len(r[6]) > 40
    assert not REVIEWED & {x for r in rows for x in r if isinstance(x, str)}


def test_k_main_py_census_refuses_nothing_and_records_the_names_read():
    tree = ast.parse(_source())
    c = _census(tree)
    assert c["refused"] == []
    s, d = _form_line(tree, SET_FORM), _form_line(tree, DEL_FORM)
    for name in sorted(REVIEWED):
        assert s in c["stores"][name] and d in c["stores"][name], name
    got = cw._k_admitted(tree, MAIN)
    assert sorted(sorted(v) for v in got.values()) == [sorted(REVIEWED)] * 3


def test_k_the_module_read_with_no_file_or_another_file_name_is_refused_as_today():
    tree = ast.parse(_source())
    assert _census(tree, None)["refused"] == _rows_refused(tree)
    assert _census(tree, os.path.join(HERE, "main_copy.py"))["refused"] == _rows_refused(tree)


# --- 2. a mutant per site -------------------------------------------------------------------------------------

@pytest.mark.parametrize("site", [0, 1, 2], ids=["setattr", "delattr", "put_back"])
def test_k_each_site_is_admitted_by_its_own_row(site, monkeypatch):
    tree = ast.parse(_source())
    refusals = _rows_refused(tree)
    rows = cw.K_ADMITTED_STORES
    monkeypatch.setattr(cw, "K_ADMITTED_STORES", tuple(r for i, r in enumerate(rows) if i != site))
    c = _census(tree)
    assert c["refused"] == [refusals[site]]
    others = [r[0] for i, r in enumerate(refusals) if i != site]
    assert all(c["stores"][n].count(other) == others.count(other) for other in others for n in REVIEWED)
    monkeypatch.setattr(cw, "K_ADMITTED_STORES", rows)
    assert _census(tree)["refused"] == []


# --- 3. the controls asked ------------------------------------------------------------------------------------

ELSEWHERE = ("", "", "def _k_plant(db, extra):", "    for name, fn in extra.items():", "        setattr(db, %s, fn)")


@pytest.mark.parametrize("twin", [False, True], ids=["plant", "twin"])
def test_k_a_third_dynamic_setattr_in_another_function_stays_refused(twin):
    src = _source().rstrip("\n")
    lines = list(ELSEWHERE)
    lines[-1] = lines[-1] % ('"rollback"' if twin else "name")
    tree = ast.parse(src + "\n".join(lines) + "\n")
    plant = len(src.split("\n")) + len(lines) - 1
    c = _census(tree)
    if twin:
        assert c["refused"] == [] and plant in c["stores"]["rollback"]
    else:
        assert c["refused"] == [(plant, TODAY % "setattr")]
    assert all(_form_line(tree, SET_FORM) in c["stores"][n] for n in REVIEWED)


@pytest.mark.parametrize("twin", [False, True], ids=["plant", "twin"])
def test_k_a_second_copy_in_the_same_loop_refuses_both_copies(twin):
    copy = '        setattr(db, "rollback", fn)' if twin else "        " + SET_FORM
    src = _edit(_source(), "        " + SET_FORM, [copy])
    tree = ast.parse(src)
    c = _census(tree)
    d = _form_line(tree, DEL_FORM)
    if twin:
        assert c["refused"] == []
    else:
        hits = sorted(k.lineno for k in ast.walk(_fn(tree)) if isinstance(k, ast.Call) and ast.unparse(k) == SET_FORM)
        assert len(hits) == 2 and c["refused"] == [(hits[0], TODAY % "setattr"), (hits[1], TODAY % "setattr")]
    assert all(d in c["stores"][n] for n in REVIEWED)


# label: (the forms the census must refuse, in the order it lists them, the lines put in place of undo's one
# statement, the twin's lines). `other` and `session` are names the row does not hold.
_IN = "                "
BACK_PLANTS = {
    "another name": (["setattr(db, other, former[name])"], [UNDO_LINE, _IN + "setattr(db, other, former[name])"],
                     [UNDO_LINE, _IN + 'setattr(db, "rollback", former[name])']),
    "another object": (["setattr(session, name, former[name])"],
                       [UNDO_LINE, _IN + "setattr(session, name, former[name])"],
                       [UNDO_LINE, _IN + 'setattr(session, "rollback", former[name])']),
    "another value": (["setattr(db, name, other[name])"], [UNDO_LINE, _IN + "setattr(db, name, other[name])"],
                      [UNDO_LINE, _IN + 'setattr(db, "rollback", other[name])']),
    "a second copy": ([BACK_FORM, BACK_FORM], [UNDO_LINE, _IN + BACK_FORM],
                      [UNDO_LINE, _IN + 'setattr(db, "rollback", former[name])']),
}


@pytest.mark.parametrize("twin", [False, True], ids=["plant", "twin"])
@pytest.mark.parametrize("plant", sorted(BACK_PLANTS))
def test_k_the_third_row_admits_the_undo_and_no_other_setattr_beside_it(plant, twin):
    forms, new, twin_new = BACK_PLANTS[plant]
    tree = ast.parse(_edit(_source(), UNDO_LINE, twin_new if twin else new, True))
    c = _census(tree)
    d = _form_line(tree, DEL_FORM)
    if twin:
        assert c["refused"] == [] and c["stores"]["rollback"] == [d + 1], plant
    else:
        lines = sorted(k.lineno for k in ast.walk(_fn(tree)) if isinstance(k, ast.Call) and ast.unparse(k) in forms)
        assert len(lines) == len(forms) and c["refused"] == [(n, TODAY % "setattr") for n in lines], plant
        assert lines[-1] == d + 1 and "rollback" not in c["stores"]
    kept = 1 if not twin and plant == "a second copy" else 2         # the undo's own admitted forms at its line
    assert all(c["stores"][n].count(d) == kept and _form_line(tree, SET_FORM) in c["stores"][n] for n in REVIEWED)


@pytest.mark.parametrize("twin", [False, True], ids=["plant", "twin"])
def test_k_the_third_rows_text_outside_undo_is_refused(twin):
    """The same text in the arming's own loop, where the row's place does not hold it. The twin names its method."""
    src = _edit(_source(), UNDO_LINE, [_IN + DEL_FORM], True)
    moved = "        " + ('setattr(db, "rollback", former[name])' if twin else BACK_FORM)
    tree = ast.parse(_edit(src, "        " + SET_FORM, [moved]))
    c = _census(tree)
    s = _form_line(tree, SET_FORM)
    assert c["refused"] == ([] if twin else [(s + 1, TODAY % "setattr")])
    assert all(s in c["stores"][n] and _form_line(tree, DEL_FORM) in c["stores"][n] for n in REVIEWED)


def test_k_the_undo_and_what_it_puts_back_stand_as_they_were_read():
    """The row binds the names that are stored, not the value. So the value is pinned here: `former` is bound once, to
    a copy of the session's own attributes, before the first method is put on, and undo's loop is one statement, only
    for a name under which the arming's own function still stands."""
    tree = ast.parse(_source())
    fn = _fn(tree)
    binds = [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == "former" and not isinstance(n.ctx, ast.Load)]
    made = [st for st in fn.body if isinstance(st, ast.Assign) and st.targets == binds]
    assert len(binds) == len(made) == 1
    assert ast.unparse(made[0]) == "former = dict(getattr(db, '__dict__', {}))"
    assert made[0].lineno < _form_line(tree, SET_FORM)
    (undo,) = [st for st in fn.body if isinstance(st, ast.FunctionDef) and st.name == "undo"]
    (loop,) = [st for st in undo.body if isinstance(st, ast.For)]
    assert ast.dump(loop) == ast.dump(ast.parse(
        "for name, fn in installed.items():\n    if mine.get(name) is fn:\n        " + UNDO_LINE.strip()).body[0])


def test_k_the_admission_without_its_names_refuses_as_today(monkeypatch):
    tree = ast.parse(_source())
    rows = tuple(r[:4] + ("absent",) + r[5:] for r in cw.K_ADMITTED_STORES)
    monkeypatch.setattr(cw, "K_ADMITTED_STORES", rows)
    got = _census(tree)["refused"]
    assert got == _rows_refused(tree) == _census(tree, None)["refused"]


KEY_PLANTS = {
    # name: (anchor, new lines, replace?, twin's new lines)
    "fifth key": ('        installed["begin_nested"] = begin_nested', ['    installed["rollback"] = commit'], False,
                  ['    installed["commit"] = commit']),
    "missing key": ('        installed["commit"] = commit', ["        pass"], True,
                    ['        installed["commit"] = flush']),
    "key not a constant": ('        installed["flush"] = flush', ["        installed[key] = flush"], True,
                           ['        installed[("flush")] = flush']),
    "a use the reading does not account for": ('        installed["begin_nested"] = begin_nested',
                                               ["    installed.update(rollback=commit)"], False,
                                               ["    for _k, _v in installed.items():", "        pass"]),
}


@pytest.mark.parametrize("twin", [False, True], ids=["plant", "twin"])
@pytest.mark.parametrize("plant", sorted(KEY_PLANTS))
def test_k_the_dict_keys_are_read_from_the_code(plant, twin):
    anchor, new, replace, twin_new = KEY_PLANTS[plant]
    tree = ast.parse(_edit(_source(), anchor, twin_new if twin else new, replace))
    c = _census(tree)
    if twin:
        assert c["refused"] == [], plant
        assert all(_form_line(tree, SET_FORM) in c["stores"][n] for n in REVIEWED)
    else:
        assert c["refused"] == _rows_refused(tree), plant


# --- 4. MDPL class K2: every binding form of either name refuses every row -----------------------------------
#
# The ruling of 17 Nov 2026 14:10:47Z, 1: a row reads `installed` and the loop's `name` through the resolver
# (Bindings over the function, the place and the loop), so a binding of either name in any form the resolver knows
# refuses every row: assignment of each kind, for and with targets, except-as, import-as, def and class names,
# parameters of the arming function and of every nested function, global and nonlocal, the walrus, comprehension
# targets and match captures. Each plant is red under class K's reading where K saw no ast.Name; its twin makes the
# same edit under another identifier (installed2, name2), which the reading must leave admitted. A plant's lines
# spell its identifier @X. `installed` plants stand in the arming function's body after the dict is built (no plant
# reads the name); `name` plants stand inside the setattr loop before the setattr, or in undo.

_AFTER_DICT = '        installed["begin_nested"] = begin_nested'
_SET_LINE = "        " + SET_FORM
_ARM_DEF = "def _deletion_arm_every_statement(db, deadline):"
_UNDO_DEF = "    def undo():"
_UNDO_LOOP_IF = "            if mine.get(name) is fn:"
_UNDO_FIRST = '        mine = getattr(db, "__dict__", {})'


def _forms(pad, value):
    """The statement-level binding forms of @X, each as lines at indent `pad`, `value` the bound value's text."""
    p, q, r = pad, pad + "    ", pad + "        "
    return {
        "assign": [p + "@X = " + value],
        "augmented assign": [p + "@X += " + value],
        "annotated assign": [p + "@X: object = " + value],
        "delete": [p + "del @X"],
        "for target": [p + "for @X in ():", q + "pass"],
        "with target": [p + "with _k_cm() as @X:", q + "pass"],
        "except as": [p + "try:", q + "pass", p + "except Exception as @X:", q + "pass"],
        "import as": [p + "import collections as @X"],
        "from import as": [p + "from collections import OrderedDict as @X"],
        "def name": [p + "def @X():", q + "pass"],
        "async def name": [p + "async def @X():", q + "pass"],
        "class name": [p + "class @X:", q + "pass"],
        "lambda parameter": [p + "_k_f = lambda @X: 0"],
        "nested function parameter": [p + "def _k_g(@X=None):", q + "pass"],
        "nested function *parameter": [p + "def _k_g(*@X):", q + "pass"],
        "nested function **parameter": [p + "def _k_g(**@X):", q + "pass"],
        "nested function keyword-only parameter": [p + "def _k_g(*, @X=None):", q + "pass"],
        "nested function positional-only parameter": [p + "def _k_g(@X=None, /):", q + "pass"],
        "global in a nested function": [p + "def _k_g():", q + "global @X"],
        "nonlocal in a nested function": [p + "def _k_g():", q + "nonlocal @X"],
        "walrus": [p + "(@X := " + value + ")"],
        "list comprehension target": [p + "[0 for @X in ()]"],
        "dict comprehension target": [p + "{0: 0 for @X in ()}"],
        "generator target": [p + "sum(0 for @X in ())"],
        "match capture": [p + "match 0:", q + "case @X:", r + "pass"],
        "match as": [p + "match 0:", q + "case 1 as @X:", r + "pass"],
        "match star": [p + "match 0:", q + "case [*@X]:", r + "pass"],
        "match mapping rest": [p + "match 0:", q + "case {**@X}:", r + "pass"],
    }


# plant label: (the identifier, the anchor line, the lines put after it or in its place, in its place?)
BINDING_PLANTS = {}
for _label, _lines in _forms("    ", "{}").items():
    BINDING_PLANTS["installed: " + _label] = ("installed", _AFTER_DICT, _lines, False)
for _label, _lines in _forms("        ", "'flush'").items():
    BINDING_PLANTS["name in the setattr loop: " + _label] = ("name", _SET_LINE, _lines + [_SET_LINE], True)
for _ident in ("installed", "name"):
    BINDING_PLANTS[_ident + ": parameter of the arming function"] = (
        _ident, _ARM_DEF, ["def _deletion_arm_every_statement(db, deadline, @X=None):"], True)
    BINDING_PLANTS[_ident + ": parameter of undo"] = (_ident, _UNDO_DEF, ["    def undo(@X=None):"], True)
    BINDING_PLANTS[_ident + ": global in undo"] = (_ident, _UNDO_FIRST, ["        global @X"], False)
    BINDING_PLANTS[_ident + ": nonlocal in undo"] = (_ident, _UNDO_FIRST, ["        nonlocal @X"], False)
BINDING_PLANTS["name in undo's loop: import as"] = (
    "name", _UNDO_LOOP_IF, ["            import os as @X", _UNDO_LOOP_IF], True)
BINDING_PLANTS["name in undo's loop: except as"] = (
    "name", _UNDO_LOOP_IF, ["            try:", "                pass", "            except Exception as @X:",
                            "                pass", _UNDO_LOOP_IF], True)


@pytest.mark.parametrize("twin", [False, True], ids=["plant", "twin"])
@pytest.mark.parametrize("plant", sorted(BINDING_PLANTS))
def test_k2_a_binding_of_either_name_in_any_form_refuses_both_rows(plant, twin):
    ident, anchor, lines, replace = BINDING_PLANTS[plant]
    spelled = ident + "2" if twin else ident
    tree = ast.parse(_edit(_source(), anchor, [ln.replace("@X", spelled) for ln in lines], replace))
    c = _census(tree)
    if twin:
        assert c["refused"] == [], plant
        assert all(_form_line(tree, SET_FORM) in c["stores"][n] and _form_line(tree, DEL_FORM) in c["stores"][n]
                   for n in REVIEWED), plant
    else:
        assert c["refused"] == _rows_refused(tree), plant


def test_k2_the_plants_cover_every_binding_form_the_resolver_collects():
    """Each plant adds exactly one binding of its identifier to the resolver's table over the arming function, and
    together they cover every kind the resolver's _collect gives a plain name: param, local, def, import and global
    (a mutation is the dict's own item store, read by the key plants above)."""
    src = _source()
    base = cw.Bindings(None, fn=_fn(ast.parse(src)))
    kinds = set()
    for plant, (ident, anchor, lines, replace) in sorted(BINDING_PLANTS.items()):
        tree = ast.parse(_edit(src, anchor, [ln.replace("@X", ident) for ln in lines], replace))
        b = cw.Bindings(None, fn=_fn(tree))
        was = [k for k, _n in base.sites.get(ident, ())]
        now = [k for k, _n in b.sites.get(ident, ())]
        extra = list(now)
        for k in was:
            extra.remove(k)
        assert len(now) == len(was) + 1 and len(extra) == 1, (plant, was, now)
        kinds.add(extra[0])
    assert kinds == {"param", "local", "def", "import", "global"}, kinds


PLANT_CLASS = ("", "", "class KPlant:", "    def flush(self):", "        return 1", "",
               "    def flushed(self):", "        return 1", "")


def _plant_module(tmp_path, monkeypatch):
    """A module file named main.py holding main.py's arming function, as its source has it, and class KPlant."""
    src = _source()
    seg = ast.get_source_segment(src, _fn(ast.parse(src)))
    d = tmp_path / "kplant"
    d.mkdir()
    path = d / "main.py"
    path.write_text(seg + "\n" + "\n".join(PLANT_CLASS), encoding="utf-8")
    name = "mdpl_k_plant_main_%d" % id(tmp_path)
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, mod)
    spec.loader.exec_module(mod)
    line = _form_line(ast.parse(path.read_text(encoding="utf-8")), SET_FORM)
    return mod, line


def test_k_m_read_of_a_stored_name_is_refused_by_the_recorded_store(tmp_path, monkeypatch):
    mod, line = _plant_module(tmp_path, monkeypatch)
    b = object.__new__(cw.Bindings)
    assert b.k_method(mod.KPlant, mod, "flushed", 7) is None
    with pytest.raises(Unclassified) as e:
        b.k_method(mod.KPlant, mod, "flush", 7)
    assert e.value.args[0][0] == 7
    assert e.value.args[0][1].startswith("an attribute store of the name flush at line %d," % line)


def test_k_m_read_with_no_admission_is_refused_as_today(tmp_path, monkeypatch):
    mod, line = _plant_module(tmp_path, monkeypatch)
    monkeypatch.setattr(cw, "K_ADMITTED_STORES", ())
    b = object.__new__(cw.Bindings)
    with pytest.raises(Unclassified) as e:
        b.k_method(mod.KPlant, mod, "flushed", 7)
    assert e.value.args[0] == (7, "%s at line %d, a store rule K's census does not read" % (TODAY % "setattr",
                                                                                          line))
