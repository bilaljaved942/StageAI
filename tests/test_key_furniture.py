"""Room-type key-item rules (pure Python, no models)."""

from stageai.qc.checks import KEY_FURNITURE


def key_ok(room, found):
    need = KEY_FURNITURE[room]
    return (not need) or any(g <= set(found) for g in need)


def test_office_needs_a_desk_not_just_a_chair():
    assert not key_ok("home office", {"chair", "rug"})
    assert key_ok("home office", {"desk"})
    assert key_ok("home office", {"cabinet", "chair"})   # desk with drawers, as segmented


def test_dining_needs_a_table():
    assert not key_ok("dining room", {"chair", "rug"})
    assert key_ok("dining room", {"table", "chair"})


def test_bedroom_needs_a_bed():
    assert not key_ok("bedroom", {"lamp", "rug"})
    assert key_ok("bedroom", {"bed"})


def test_plain_room_as_kitchen_needs_island_counter_or_stools():
    assert not key_ok("kitchen (open)", {"shelf", "cabinet"})
    assert key_ok("kitchen (open)", {"stool", "cabinet"})
    assert key_ok("kitchen", set())   # fitted kitchen: light touch
