from collections import Counter

from deadtrack.patches.text import content_hash, to_lines


def _by_title(posts, needle):
    return next(p for p in posts if needle in p.title)


def test_steam_bbcode_sections_and_counts(steam_posts):
    p = _by_title(steam_posts, "11-26-2026")
    lines = to_lines(p.body, p.body_format)
    bullets = Counter(ln.section for ln in lines if ln.is_bullet)
    assert bullets == {"": 1, "General": 95, "Items": 29, "Heroes": 166}
    assert all("[" not in ln.text[:1] for ln in lines)  # headers never become lines


def test_sub_bullets_point_at_their_parent(steam_posts):
    p = _by_title(steam_posts, "11-26-2026")
    lines = to_lines(p.body, p.body_format)
    sub = next(ln for ln in lines if ln.text.startswith("Doorman Door Recall no longer grants a charge"))
    assert sub.depth == 2
    parent = lines[sub.parent]
    assert parent.depth == 1 and parent.section == sub.section


def test_notes_without_headers_keep_hero_prefix(steam_posts):
    p = _by_title(steam_posts, "11-04-2026")
    lines = to_lines(p.body, p.body_format)
    assert len(lines) == 36 and all(ln.is_bullet and ln.section == "" for ln in lines)
    assert lines[0].text.startswith("Healbane: Stacks now diminish 20% more aggressively")
    assert any(ln.text == "Rat King: Ammo increased from 24 to 26" for ln in lines)


def test_recent_forum_posts_are_link_stubs(forum_posts):
    # Since late 2026 the forum changelog only embeds a preview of the Steam
    # post, so Steam is the real text source and these stubs are not patches.
    forum = _by_title(forum_posts, "09-16-2026")
    lines = to_lines(forum.body, forum.body_format)
    assert sum(ln.is_bullet for ln in lines) == 0
    assert not any("<" in ln.text or "&amp;" in ln.text for ln in lines)


def test_html_entities_and_escaped_brackets():
    body = '<div class="bbWrapper"><b>\\[ Heroes ]</b><br />\n- Mo &amp; Krill: Burrow radius +0.5m<br />-- note</div>'
    lines = to_lines(body, "html")
    assert [(ln.section, ln.depth, ln.text) for ln in lines] == [
        ("Heroes", 1, "Mo & Krill: Burrow radius +0.5m"),
        ("Heroes", 2, "note"),
    ]
    assert lines[1].parent == 0


def test_hash_changes_with_text_only():
    a = to_lines("[p]- A: x from 1 to 2[/p]", "bbcode")
    b = to_lines("[p]-  A: x from 1 to 2 [/p]", "bbcode")
    c = to_lines("[p]- A: x from 1 to 3[/p]", "bbcode")
    assert content_hash(a) == content_hash(b) != content_hash(c)
