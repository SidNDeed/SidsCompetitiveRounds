"""SHOP-AND-ARTIST 5, the admin list: the pictures stay in it.

GET /admin/cosmetic-submissions carries each picture as png_base64, and the
client reads it there and nowhere else (parts[1], no line when it is missing):
without it the administrators would see no picture and hear nothing of it. So a
caller that asks for nothing new gets the list as it was. `pictures=links` gives
png_path in its place, and frame 1 of GET /admin/cosmetic-frames is the
submission's own picture.

shop_pg.py says what a mutant is.
"""

import base64
import inspect
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shop_pg import artist, main, red, remade, said, scene  # noqa: E402

FIELDS = {
    "id", "name", "slot", "png_bytes", "artist_steam_id", "artist_name", "render_scale", "render_offset_x",
    "render_offset_y", "placement_revision", "placement_status", "review_kind", "shop_sku", "approved_render_scale",
    "approved_render_offset_x", "approved_render_offset_y", "approved_placement_revision",
    "published_placement_revision", "created_at", "frame_count", "anim_fps",
}


def _admin(env):
    """The administrator's check lets the call through and says what it was asked."""
    asked = []

    async def ok(db, admin, action, target, mark):
        asked.append((action, target))
    env.mp.setattr(main, "_require_admin", ok)
    return asked


def listed(**kw):
    """The list as a caller gets it who sends `kw`: what is not sent has the route's own default."""
    p = inspect.signature(main.admin_cosmetic_submissions).parameters
    if "pictures" in p:
        kw.setdefault("pictures", p["pictures"].default.default)
    return lambda db: main.admin_cosmetic_submissions(admin_steam_id="1", sig="s", db=db, **kw)


def framed(sub, n=None):
    return lambda db: main.admin_cosmetic_frames(admin_steam_id="1", submission_id=sub, frame_no=n, sig="s", db=db)


async def uploads(env):
    """A picture and an animation of three frames, waiting for review: their ids."""
    a = await artist(env)
    out = []
    for name, pic, frames in (("Still", b"still-1", 1), ("Moving", b"moving-1", 3)):
        out.append(await env.conn.fetchval(
            "INSERT INTO cosmetic_submissions (artist_steam_id, name, slot, png_data, png_bytes, status, frame_count,"
            " created_at) VALUES ($1, $2, 'eyes', $3, $4, 'pending', $5, now() + make_interval(secs => $6))"
            " RETURNING id", a.sid, name, pic, len(pic), frames, float(frames)))
    for n in (2, 3):
        await env.conn.execute(
            "INSERT INTO cosmetic_submission_frames (submission_id, frame_no, png_data, png_bytes)"
            " VALUES ($1, $2, $3, 8)", out[1], n, b"moving-%d" % n)
    return a, out


def raw(text):
    return base64.b64decode(text)


async def the_list_as_it_was(env):
    asked = _admin(env)
    a, (still, moving) = await uploads(env)
    ans = await env.ok(listed())
    got = ans["submissions"]
    assert all("png_base64" in r for r in got), ("the list carries the pictures", [sorted(r) for r in got][:1])
    assert [(r["id"], raw(r["png_base64"])) for r in got] == [(still, b"still-1"), (moving, b"moving-1")], (
        "each its own", [r["id"] for r in got])
    assert [set(r) for r in got] == [FIELDS | {"png_base64"}] * 2, ("the fields as they were", [
        set(r) ^ (FIELDS | {"png_base64"}) for r in got])
    assert [(r["name"], r["frame_count"], r["artist_name"], r["review_kind"]) for r in got] == [
        ("Still", 1, a.name, "initial"), ("Moving", 3, a.name, "initial")], got
    assert asked == [("cosmetic-subs", "list")], ("what the signature covers", asked)
    # the frames beside it
    assert (await env.ok(framed(moving))).body == {"submission_id": moving, "frames": [
        {"frame_no": 2, "png_bytes": 8}, {"frame_no": 3, "png_bytes": 8}]}, "the frames' numbers"
    two = await env.ok(framed(moving, 2))
    assert (two["frame_no"], raw(two["png_base64"])) == (2, b"moving-2"), ("frame 2", two)
    assert said(await env.call(framed(moving, 4))) == (404, "frame_not_found"), "no fourth frame"
    assert said(await env.call(framed(still, 2))) == (404, "frame_not_found"), "a still picture has no second frame"


def test_control_the_admin_list_still_carries_the_pictures(monkeypatch):
    """Green before and after the change: this is what the shipped clients read."""
    scene(monkeypatch, the_list_as_it_was, prefix="alist")


def test_mutant_the_links_by_default(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "admin_cosmetic_submissions", remade("admin_cosmetic_submissions", (
            'Query("inline")', 'Query("links")')))
        await the_list_as_it_was(env)
    red(monkeypatch, body, "the list carries the pictures", prefix="alist")


async def links_when_asked(env):
    _admin(env)
    _a, (still, moving) = await uploads(env)
    before = (await env.ok(listed()))["submissions"]
    got = (await env.ok(listed(pictures="links")))["submissions"]
    assert [set(r) for r in got] == [FIELDS | {"png_path"}] * 2, ("links in place of pictures", [
        set(r) ^ (FIELDS | {"png_path"}) for r in got])
    for was, now in zip(before, got):
        assert {k: now[k] for k in FIELDS} == {k: was[k] for k in FIELDS}, ("nothing else differs", now)
        path = "/api/v1/admin/cosmetic-frames?submission_id=%d&frame_no=1" % now["id"]
        assert now["png_path"] == path, ("the link", now["png_path"])
        one = await env.ok(framed(now["id"], 1))
        assert one.body == {"submission_id": now["id"], "frame_no": 1, "png_base64": was["png_base64"]}, (
            "frame 1 is the picture", now["id"])
    assert said(await env.call(framed(moving, 4))) == (404, "frame_not_found"), ("no other frame", moving)
    assert said(await env.call(framed(still + moving + 9, 1))) == (404, "frame_not_found"), "no such submission"


def test_links_only_when_asked(monkeypatch):
    scene(monkeypatch, links_when_asked, prefix="alist")


def test_mutant_any_frame_is_the_picture(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "admin_cosmetic_frames", remade("admin_cosmetic_frames", (
            "WHERE id = :i AND CAST(:n AS integer) = 1", "WHERE id = :i AND CAST(:n AS integer) > 0")))
        await links_when_asked(env)
    red(monkeypatch, body, "no other frame", prefix="alist")
