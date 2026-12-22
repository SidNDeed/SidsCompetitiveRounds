"""With data consent off the version check carries no sign-in, and the deletion of the
player's data keeps the one it needs.

ApiClient.StampVersionHeader puts the session token on a request. The version check goes
out without data consent, and a session made before consent was switched off is still held,
so the stamp asks for consent there. The conditions of the block that holds the token are
read from the source and worked out for the four cases.
"""
import re
from pathlib import Path

from _cs_structure import code_of, guard_chain

API = Path(__file__).resolve().parents[2] / "plugin" / "ApiClient.cs"
STAMP = "private static void StampVersionHeader(UnityWebRequest req)"
BYPASS = "private static bool IsConsentBypassed(string url)"
DELETE = "private static IEnumerator DoDelete(string url, Action<bool, string> callback"
RULE = "Plugin.DataConsentGranted || !IsConsentBypassed(req.url)"
END = "\n        }\n"


def _excerpt():
    """The three methods alone: the whole file is slow to walk."""
    src = API.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    parts = []
    for sig in (STAMP, BYPASS, DELETE):
        assert src.count(sig) == 1, sig
        at = src.index(sig)
        parts.append(src[at:src.index(END, at)] + END)
    return "\n".join(parts)


def _may_carry(conditions, consent, version_check):
    """The conditions' value while a session is held."""
    text = " && ".join("(" + c + ")" for c in conditions)
    for words, value in (("string.IsNullOrEmpty(SteamAuth.SessionToken)", False),
                         ("Plugin.DataConsentGranted", consent),
                         ("IsConsentBypassed(req.url)", version_check)):
        text = text.replace(words, str(value))
    text = text.replace("true", "True").replace("||", " or ").replace("&&", " and ").replace("!", " not ")
    asked = set(re.findall(r"\w+", text)) - {"True", "False", "or", "and", "not"}
    assert not asked, "the conditions ask something else: %s" % conditions
    return eval(text)


def _problems(text):
    conditions = guard_chain(text, STAMP, "SteamAuth.SessionToken);")
    probs = ["consent %s, version check %s: the sign-in is on the wrong side" % (consent, check)
             for consent in (True, False) for check in (True, False)
             if _may_carry(conditions, consent, check) != (consent or not check)]
    if re.sub(r"\s+", "", code_of(text, BYPASS)) != \
            '{if(string.IsNullOrEmpty(url))returnfalse;returnurl.Contains("/api/v1/mod-version");}':
        probs.append("another address counts as the version check")
    if code_of(text, DELETE).count("StampVersionHeader(request);") != 1:
        probs.append("the deletion is not stamped")
    return probs


def test_the_version_check_carries_no_sign_in_without_consent():
    text = _excerpt()
    assert _problems(text) == []
    for name, old, new in (
        ("no condition", RULE, "true"),
        ("the deletion loses its sign-in too", RULE, "Plugin.DataConsentGranted"),
        ("no sign-in with consent either", RULE, "!IsConsentBypassed(req.url)"),
        ("every address counts as the version check", 'url.Contains("/api/v1/mod-version")', 'url.Contains("/api/v1/")'),
        ("the deletion is not stamped", "StampVersionHeader(request);", ""),
    ):
        assert text.count(old) == 1, name
        assert _problems(text.replace(old, new)), name + " stayed green"
    assert _problems(text.replace("{", "{ // control", 1)) == []
