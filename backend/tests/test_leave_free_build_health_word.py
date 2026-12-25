"""LEAVE-FREE-1's build discriminator: /health carries `leave_free_build`,
the module constant main._LEAVE_FREE_BUILD (2), on both health_check arms,
required by the schema. It names build identity only: 1 = this build serves
the two room-exit routes and the leave record (migration 438), 2 = a leave of
one mode's queue frees the place of that mode alone. Without this
key the train could not tell a refreshed box from a stale one (learnings 780,
794). A constant equal on both roles, so the train can read it through the
edge. The form is test_admin_overview_build_health_word.py's, with one mutant
per arm: the word taken out of that arm turns the check red."""
import ast
import asyncio
import copy

import pydantic
import pytest

import main
import schemas

KEY = "leave_free_build"
CONST = "_LEAVE_FREE_BUILD"
NEIGHBOUR = "bot_text_build"
NEIGHBOUR_CONST = "_BOT_TEXT_BUILD"


class _DownSession:
    """A session whose server is gone: every statement raises."""

    async def execute(self, *a, **k):
        raise OSError("leave_free_build: the database is down")

    async def rollback(self):
        pass


def _main_tree():
    with open(main.__file__, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def _health_try(tree):
    (health,) = [n for n in ast.walk(tree)
                 if isinstance(n, ast.AsyncFunctionDef) and n.name == "health_check"]
    (tried,) = [n for n in ast.walk(health) if isinstance(n, ast.Try)]
    return tried


def _marker_problems(tree, key=KEY, const=CONST):
    """Every way the tree misses the marker, as sentences; empty when both
    arms pass the constant, nothing else in main.py passes the key, and the
    constant is bound once, to 2 (the train refuses a falsy word)."""
    problems = []
    tried = _health_try(tree)
    connected = [ast.unparse(k.value) for s in tried.body for k in ast.walk(s)
                 if isinstance(k, ast.keyword) and k.arg == key]
    degraded = [ast.unparse(k.value) for h in tried.handlers for k in ast.walk(h)
                if isinstance(k, ast.keyword) and k.arg == key]
    if connected != [const]:
        problems.append(f"connected arm passes {connected}")
    if degraded != [const]:
        problems.append(f"degraded arm passes {degraded}")
    everywhere = [k for k in ast.walk(tree)
                  if isinstance(k, ast.keyword) and k.arg == key]
    if len(everywhere) != 2:
        problems.append(f"{len(everywhere)} keywords in main.py")
    stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name)
              and n.id == const and isinstance(n.ctx, ast.Store)]
    bindings = [n for n in tree.body if isinstance(n, ast.Assign)
                and [ast.unparse(t) for t in n.targets] == [const]]
    if len(stores) != 1 or len(bindings) != 1 or ast.unparse(bindings[0].value) != "2":
        problems.append(f"{len(stores)} stores, bindings {[ast.unparse(b) for b in bindings]}")
    return problems


def _without_word(tree, arm, key):
    """A copy of the tree with the keyword `key` removed from one arm of
    health_check ("connected": the try body, "degraded": its handlers), and
    how many keywords the removal took."""
    mutant = copy.deepcopy(tree)
    tried = _health_try(mutant)
    roots = tried.body if arm == "connected" else tried.handlers
    removed = 0
    for root in roots:
        for node in ast.walk(root):
            if isinstance(node, ast.Call):
                kept = [k for k in node.keywords if k.arg != key]
                removed += len(node.keywords) - len(kept)
                node.keywords = kept
    return mutant, removed


def test_both_arms_carry_the_build_marker():
    assert _marker_problems(_main_tree()) == []


def _bindings(tree, const=CONST):
    """The module-level statements that assign `const` alone."""
    return [n for n in tree.body if isinstance(n, ast.Assign)
            and [ast.unparse(t) for t in n.targets] == [const]]


def _binding_problems(tree, const=CONST, value="2"):
    """What the health word needs of its constant, as sentences: one store of
    the name in main.py, made by one module-level statement, binding the
    pinned value. Empty when so. The statement's place is not read."""
    stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name)
              and n.id == const and isinstance(n.ctx, ast.Store)]
    bindings = _bindings(tree, const)
    if len(stores) != 1 or len(bindings) != 1:
        return [f"{len(stores)} stores, {len(bindings)} module-level bindings"]
    if ast.unparse(bindings[0].value) != value:
        return [f"bound to {ast.unparse(bindings[0].value)}"]
    return []


def test_the_constant_is_bound_once_at_module_level_to_its_value():
    """M-a: the constant is assigned exactly once, at module level, to the
    pinned value 2. Its place in the module is not asserted."""
    assert _binding_problems(_main_tree()) == []


def test_the_binding_check_reads_no_place_and_turns_red_on_a_second_binding_or_value():
    """On one parse, changed in place: the binding moved to the module's
    first statement leaves the check green; a second binding of the name, or
    another value, turns it red with its own sentence."""
    tree = _main_tree()
    (binding,) = _bindings(tree)
    tree.body.insert(0, tree.body.pop(tree.body.index(binding)))
    assert _binding_problems(tree) == []
    tree.body.append(copy.deepcopy(binding))
    assert _binding_problems(tree) == ["2 stores, 2 module-level bindings"]
    tree.body.pop()
    binding.value = ast.Constant(1)
    assert _binding_problems(tree) == ["bound to 1"]


@pytest.mark.parametrize("arm", ["connected", "degraded"])
def test_the_word_taken_out_of_one_arm_turns_the_check_red(arm):
    """The mutant per arm: the word removed from that arm alone (exactly one
    keyword) and the check names that arm."""
    mutant, removed = _without_word(_main_tree(), arm, KEY)
    assert removed == 1, removed
    problems = _marker_problems(mutant)
    assert any(p.startswith(f"{arm} arm passes []") for p in problems), problems


@pytest.mark.parametrize("arm", ["connected", "degraded"])
def test_control_a_neighbour_word_taken_out_leaves_the_check_green(arm):
    """The control: the same removal of another build word from that arm is
    a real change of the tree and leaves this marker's check green."""
    mutant, removed = _without_word(_main_tree(), arm, NEIGHBOUR)
    assert removed == 1, removed
    assert _marker_problems(mutant) == []
    assert _marker_problems(mutant, key=NEIGHBOUR, const=NEIGHBOUR_CONST) != []


def test_the_schema_requires_the_word_and_the_answer_carries_it():
    """HealthResponse declares it an int with no default, so an arm that left
    it out would raise rather than drop the key; the degraded answer, built
    for real, reads 2."""
    field = schemas.HealthResponse.model_fields.get(KEY)
    assert field is not None and field.annotation is int and field.is_required(), field
    answer = asyncio.run(main.health_check(db=_DownSession())).model_dump()
    assert answer["status"] == "degraded" and answer[KEY] == 2, answer
    answer.pop(KEY)
    with pytest.raises(pydantic.ValidationError):
        schemas.HealthResponse(**answer)
