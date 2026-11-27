"""BAN-MAIL-1 (RULING-BAN-MAIL-T0 section 5 M6): the client's literals are read from the fold's C#, not typed again.

The fold (887617f3) is not an ancestor of this branch, so its files stand in data/ban_mail_fold/ (RULING-BAN-MAIL-T1
Q5 and Q7): BanRules.cs, BanUI.cs and BanState.cs byte for byte, and of ApiClient.cs one excerpt of three ranges:
StampVersionHeader whole (it sets X-Ban-Token, and the condition it sets it under) and the four ban request
methods. Before any literal is read, each whole copy's git blob id (sha1 over "blob <length>", a zero byte and the
bytes) is recomputed against manifest.json, and the excerpt's sha256 likewise; a difference refuses.

What is read, and what each must match on the server:
- the header the client sends the ban token in, set once and only when BanRules.CarriesBanToken(req.url) holds, is
  the header _ban_caller reads;
- the four requests of the excerpt (method and path) are routes of main.app, and the paths BanRules names are too;
- the JSON keys the excerpt sends are fields of the request models (SteamAuthRequest, _BanAppealReq), the thread's
  query words are parameters of its handler, and its page size is within MAIL_PAGE_MAX;
- AppealSubjectMax, AppealBodyMax and MintSpacingSeconds equal MAIL_SUBJECT_MAX, MAIL_BODY_MAX and
  BAN_MINT_SPACING_S;
- every snake-case word BanRules and BanState quote is a word the server's ban routes write (the string constants
  of their functions), or one of OTHER below, each with the surface it belongs to.
Each check has a mutant (a changed copy, a renamed key, a moved limit) that turns it red; the copies as they stand
are the control. Follow-up (filed): once the fold's files reach main, this test reads them from plugin/, and the
copies and the manifest go, in one commit.
"""
import ast
import hashlib
import inspect
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import main  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402

DATA = os.path.join(HERE, "data", "ban_mail_fold")
MANIFEST = json.load(open(os.path.join(DATA, "manifest.json"), encoding="utf-8"))
FOLD = "887617f3677b16f94f4a32f2d8edebe2cc80cc98"

# The server functions whose string constants are the words the ban routes write.
SERVER_FUNCS = ("_ban_facts", "_ban_mint_spaced", "_ban_mint", "steam_auth_banned", "_ban_caller", "ban_me",
                "_ban_appeal_rate_or_raise", "ban_appeal_send", "ban_appeal_thread")
# Quoted words of BanRules/BanState that belong to another surface, and where that surface is checked.
OTHER = {
    "custom": "the admin ban form's length picker id (BAN-CAP), not a ban route's word",
    "ban_reason": "GET /mod/check/{own}, the fallback; checked against check_player_registered below",
    "seconds_left": "GET /mod/check/{own}, the fallback; checked against check_player_registered below",
    "expires_at": "GET /mod/check/{own}, the fallback; checked against check_player_registered below",
    "self": "a from word the client also takes as the player's own; the server writes only you or admin",
    "player": "a from word the client also takes as the player's own; the server writes only you or admin",
    "true": "a JSON word", "false": "a JSON word", "null": "a JSON word",
    "detail": "FastAPI's error envelope, which carries the ban routes' codes",
}
FALLBACK = ("ban_reason", "seconds_left", "expires_at")


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def load():
    """The copies' bytes, each checked against the manifest first."""
    out = {}
    assert MANIFEST["fold_commit"] == FOLD
    for name, row in MANIFEST["files"].items():
        data = open(os.path.join(DATA, name), "rb").read()
        if blob_id(data) != row["blob"]:
            raise AssertionError("%s is not the fold's %s (blob %s)" % (name, row["source"], row["blob"]))
        out[name] = data.decode("utf-8")
    ex = MANIFEST["excerpt"]
    data = open(os.path.join(DATA, ex["file"]), "rb").read()
    if hashlib.sha256(data).hexdigest() != ex["sha256"]:
        raise AssertionError("the excerpt is not the one the manifest names")
    out["excerpt"] = data.decode("utf-8")
    return out


def _consts(fn):
    tree = ast.parse(inspect.getsource(fn).lstrip())
    doc = None
    body = tree.body[0].body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        doc = id(body[0].value)
    return {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) != doc}


def server_words():
    words = set()
    for name in SERVER_FUNCS:
        words |= _consts(getattr(main, name))
    return words


def _routes():
    return {(m, r.path) for r in main.app.routes if isinstance(r, APIRoute) for m in r.methods}


def _methods(excerpt):
    """{method name: its source} for each `internal static void` of the excerpt."""
    parts = re.split(r"(?=internal static void )", excerpt)
    return {re.match(r"internal static void (\w+)\(", p).group(1): p for p in parts[1:]}


def failures(texts, consts=None):
    consts = consts or {"subject": main.MAIL_SUBJECT_MAX, "body": main.MAIL_BODY_MAX,
                        "spacing": main.BAN_MINT_SPACING_S, "page": main.MAIL_PAGE_MAX}
    bad = []
    rules, state, excerpt = texts["BanRules.cs"], texts["BanState.cs"], texts["excerpt"]
    routes = _routes()
    methods = _methods(excerpt)
    if sorted(methods) != ["BanAppealSend", "BanAppealThread", "BanMe", "PostSteamBanned"]:
        bad.append("the excerpt's methods are %s" % sorted(methods))
        return bad
    # requests: method and path
    asked = set()
    for name, src in methods.items():
        for verb, path in re.findall(r'(Post|Get)Request\(\s*\$"\{baseUrl\}(/api/v1/[^"?{]+)', src):
            asked.add((verb.upper(), path))
        for path in re.findall(r'string url = \$"\{baseUrl\}(/api/v1/[^"?{]+)', src):
            if "GetRequest(url" in src:
                asked.add(("GET", path))
    want = {("POST", "/api/v1/auth/steam/banned"), ("GET", "/api/v1/ban/me"), ("POST", "/api/v1/ban/appeal"),
            ("GET", "/api/v1/ban/appeal")}
    if asked != want:
        bad.append("the client asks %s" % sorted(asked))
    for call in sorted(asked - routes):
        bad.append("no route %s %s" % call)
    for path in sorted(set(re.findall(r'"(/api/v1/ban/[a-z_/]+)"', rules))):
        if not any(p == path for _m, p in routes):
            bad.append("BanRules names %s, no route" % path)
    # the header: StampVersionHeader, the excerpt's text before its first request method
    stamp = re.split(r"(?=internal static void )", excerpt)[0]
    sets = re.findall(r'if \(([^\n]*)\)\s*\n\s*req\.SetRequestHeader\("([A-Za-z-]+)", banTok\);', stamp)
    if "private static void StampVersionHeader(" not in stamp or len(sets) != 1 \
            or "BanRules.CarriesBanToken(req.url)" not in sets[0][0]:
        bad.append("the ban token's header is set %s" % sets)
    elif sets[0][1] not in _consts(main._ban_caller):
        bad.append("the client sends the ban token as %r, which _ban_caller does not read" % sets[0][1])
    # request keys
    sent = {name: set(re.findall(r'\\"([a-z_]+)\\":', src)) for name, src in methods.items()}
    if not sent["PostSteamBanned"] or sent["PostSteamBanned"] - set(main.SteamAuthRequest.model_fields):
        bad.append("the mint sends %s" % sorted(sent["PostSteamBanned"]))
    if sent["BanAppealSend"] != set(main._BanAppealReq.model_fields):
        bad.append("the appeal sends %s" % sorted(sent["BanAppealSend"]))
    thread = methods["BanAppealThread"]
    page = re.findall(r"[?&]limit=(\d+)", thread)
    if len(page) != 1 or not 1 <= int(page[0]) <= consts["page"]:
        bad.append("the thread asks limit %s" % page)
    params = set(inspect.signature(main.ban_appeal_thread).parameters)
    for word in re.findall(r"[?&]([a-z_]+)=", thread):
        if word not in params:
            bad.append("the thread sends %s, no parameter" % word)
    # limits
    for const, key in (("AppealSubjectMax", "subject"), ("AppealBodyMax", "body"), ("MintSpacingSeconds", "spacing")):
        m = re.findall(r"internal const (?:int|double) %s = ([0-9.]+);" % const, rules)
        if len(m) != 1 or float(m[0]) != float(consts[key]):
            bad.append("%s is %s, the server's %s" % (const, m, consts[key]))
    # words
    words = server_words()
    quoted = set(re.findall(r'"([a-z][a-z_]{1,40})"', rules)) | set(re.findall(r'"([a-z][a-z_]{1,40})"', state))
    for w in sorted(quoted - words - set(OTHER)):
        bad.append("the client quotes %r, which no ban route writes" % w)
    fallback = _consts(main.check_player_registered)
    for w in FALLBACK:
        if w in quoted and w not in fallback:
            bad.append("the fallback key %r is not check_player_registered's" % w)
    return bad


def test_the_copies_are_the_folds_and_every_literal_matches_the_server():
    texts = load()
    assert failures(texts) == []
    # the words checked are many, and the ban routes' own codes are among them
    quoted = set(re.findall(r'"([a-z][a-z_]{1,40})"', texts["BanRules.cs"]))
    assert {"ban_token", "appeal_rev", "not_banned", "ban_session_required", "appeal_rate_limited"} <= quoted


@pytest.mark.parametrize("which", ["copy", "excerpt"])
def test_a_changed_copy_is_refused(monkeypatch, which):
    load()                                                   # control
    real = open

    def flipped(path, mode="r", *a, **k):
        f = real(path, mode, *a, **k)
        name = os.path.basename(str(path))
        if "b" in mode and name == ("BanRules.cs" if which == "copy" else MANIFEST["excerpt"]["file"]):
            data = f.read()
            f.close()
            import io
            return io.BytesIO(data[:-2] + bytes([data[-2] ^ 1]) + data[-1:])
        return f
    monkeypatch.setattr("builtins.open", flipped)
    with pytest.raises(AssertionError):
        load()


@pytest.mark.parametrize("mutant", ["renamed_response_key", "renamed_request_key", "moved_limit", "moved_path",
                                    "unknown_page_size", "renamed_header", "header_without_its_condition"])
def test_each_mutant_turns_the_literal_check_red(mutant):
    texts = load()
    assert failures(texts) == []                             # control
    t = dict(texts)
    if mutant == "renamed_response_key":
        assert t["BanRules.cs"].count('"appeal_rev"') >= 1
        t["BanRules.cs"] = t["BanRules.cs"].replace('"appeal_rev"', '"appeal_revision"')
    elif mutant == "renamed_request_key":
        t["excerpt"] = t["excerpt"].replace('\\"idempotency_key\\"', '\\"idem_key\\"')
    elif mutant == "moved_limit":
        t["BanRules.cs"] = t["BanRules.cs"].replace("AppealBodyMax = 2000;", "AppealBodyMax = 2001;")
    elif mutant == "moved_path":
        t["excerpt"] = t["excerpt"].replace("/api/v1/ban/me", "/api/v1/ban/mine")
    elif mutant == "renamed_header":
        assert t["excerpt"].count('"X-Ban-Token"') == 1
        t["excerpt"] = t["excerpt"].replace('"X-Ban-Token"', '"X-Ban-Tokn"')
    elif mutant == "header_without_its_condition":
        t["excerpt"] = t["excerpt"].replace("BanRules.CarriesBanToken(req.url) && ", "")
    else:
        t["excerpt"] = t["excerpt"].replace("?limit=50", "?limit=51")
    assert t != texts
    assert failures(t), mutant
