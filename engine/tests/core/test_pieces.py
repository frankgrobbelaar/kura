"""One episode in several files: which piece of it each is, told from the copies of one."""

import pytest

from kura.core.pieces import last_piece, piece_of, pieces_of


@pytest.mark.parametrize(
    ("name", "piece"),
    [
        ("The Legend of Thunder - Part 2", ("The Legend of Thunder", 2)),
        ("The Legend of Thunder, Part Two", ("The Legend of Thunder", 2)),
        ("The Legend of Thunder Part III", ("The Legend of Thunder", 3)),
        ("The Legend of Thunder pt2", ("The Legend of Thunder", 2)),
        ("The Legend of Thunder CD1", ("The Legend of Thunder", 1)),
        ("The Legend of Thunder (Disc 2)", ("The Legend of Thunder", 2)),
        ("The Legend of Thunder (2 of 3)", ("The Legend of Thunder", 2)),
        ("The Legend of Thunder 2 of 3", ("The Legend of Thunder", 2)),
        ("The Legend of Thunder - Part 2 of 3", ("The Legend of Thunder", 2)),
        ("pt2", ("", 2)),
        ("The Legend of Thunder", None),
        ("The Legend of Thunder 2", None),  # a title's own number, as far as this tells
        ("The Legend of Thunder (2)", None),  # a copy's, as often
        ("Part of It", None),
        ("Party 2", None),
        ("Dvd", None),
    ],
)
def test_the_piece_a_name_ends_with(name: str, piece: tuple[str, int] | None):
    assert last_piece(name) == piece


def test_a_bare_number_in_brackets_is_a_piece_where_asked_for():
    assert last_piece("The Legend of Thunder (2)", counted=True) == ("The Legend of Thunder", 2)
    assert last_piece("The Legend of Thunder", counted=True) is None


@pytest.mark.parametrize(
    ("stem", "piece"),
    [
        ("Pokemon - S00E05 - The Legend of Thunder - Part 2 [480p]", 2),
        ("Pokemon.S00E05.The.Legend.of.Thunder.Part.2.480p.DVDRip.x264-GRP", 2),
        ("Pokemon - S00E05 - pt2", 2),  # Kura's own name for one
        ("Pokemon - S00E05 - The Legend of Thunder - pt2 (2)", 2),  # and for its copy
        ("Pokemon - S00E05b - The Legend of Thunder", 2),
        ("Pokemon S00E05a", 1),
        ("Dragon Ball Z - OVA 01b - Plan to Eradicate The Saiyans (1993)", 2),
        ("[Group] Pokemon - 05a", 1),
        ("The Legend of Thunder CD2", 2),
        ("Pokemon - S00E05 - The Legend of Thunder", None),
        ("Pokemon - S01E05v2 - Showdown in Pewter City", None),
        ("Attack on Titan S3 Part 2 - 05", None),  # the season's part
        ("Akira 3D", None),
        ("[Group] Naruto - 05 [1234ABCD]", None),
    ],
)
def test_the_piece_a_files_name_says_it_is(stem: str, piece: int | None):
    assert piece_of(stem) == piece


def test_files_that_say_which_piece_they_are_hold_an_episode_together():
    names = {1: "Thunder - Part 1", 2: "Thunder - Part 2", 3: "Thunder - Part 2 (2)"}

    assert pieces_of(names) == {1: 1, 2: 2, 3: 2}


def test_one_file_in_pieces_of_a_title_that_has_none_is_a_piece_beside_the_rest():
    # The release leaves the first one's number out.
    names = {1: "The Legend of Thunder", 2: "The Legend of Thunder - Part 2"}

    assert pieces_of(names, "The Legend of Thunder!") == {2: 2}
    assert pieces_of(names) == {}  # nothing says what the episode is called


def test_an_episode_whose_own_title_has_a_part_isnt_in_pieces():
    names = {1: "Pokemon - S02E02", 2: "Pokemon - S02E02 - The Kidnapped Riolu Part 2"}

    assert pieces_of(names, "The Kidnapped Riolu (2)") == {}


def test_copies_of_one_episode_arent_its_pieces():
    names = {1: "Pokemon - S01E05 - Part 1", 2: "Pokemon - S01E05", 3: "Pokemon - S01E05 (2)"}

    assert pieces_of(names, "Showdown in Pewter City") == {}


def test_a_specials_files_all_counted_from_one_are_its_pieces():
    counted = {n: f"The Legend of Thunder ({n})" for n in (1, 2, 3)}

    assert pieces_of(counted, special=True) == {1: 1, 2: 2, 3: 3}
    assert pieces_of(counted) == {}  # Windows' name for a regular episode's copies
    assert pieces_of({**counted, 4: "The Legend of Thunder"}, special=True) == {}
    assert pieces_of({2: counted[2], 3: counted[3]}, special=True) == {}
