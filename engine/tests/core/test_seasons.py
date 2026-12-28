"""A show's seasons by the names TMDB gives them."""

import pytest

from kura.core.seasons import (
    beside_its_show,
    season_called,
    seasons_called,
    shows_named_first,
)

# Pokémon's, as TMDB names them.
POKEMON = {
    0: "Specials",
    1: "Indigo League",
    2: "Adventures in the Orange Islands",
    3: "The Johto Journeys",
    4: "Johto League Champions",
    5: "Master Quest",
    6: "Advanced",
    7: "Advanced Challenge",
    8: "Advanced Battle",
    9: "Battle Frontier",
    10: "Diamond and Pearl",
    11: "Battle Dimension",
    14: "Black & White",
    15: "Rival Destinies",
    17: "XY",
    18: "Kalos Quest",
    19: "XYZ",
    20: "Sun & Moon",
    21: "Ultra Adventures",
}


@pytest.mark.parametrize(
    ("text", "season"),
    [
        ("Indigo League", 1),
        ("indigo-league", 1),
        ("Orange Islands", 2),  # part of its name
        ("Johto Journeys", 3),  # without "The"
        ("Advanced", 6),  # the whole of one name, and the start of two more
        ("Advanced Challenge", 7),
        ("Diamond & Pearl", 10),
        ("DP Battle Dimension", 11),  # with the words before it that a release adds
        ("Diamond and Pearl: Battle Dimension", 11),
        ("the Series: Black and White", 14),
        ("Black & White - Rival Destinies", 15),  # the last of the two it names
        ("the Series XY", 17),
        ("XYZ", 19),
        ("Sun and Moon Ultra Adventures", 21),
        ("Kalos Quest Arc", 18),
        ("Rival Destines", 15),  # misspelt
    ],
)
def test_a_season_is_found_by_its_name(text: str, season: int):
    assert season_called(text, POKEMON) == season


@pytest.mark.parametrize(
    "text",
    [
        "Johto",  # two seasons' names have it
        "League",
        "Kalos",  # one word of "Kalos Quest": a folder called so may hold XY and XYZ as well
        "Horizons",  # another show's
        "Season 2",  # a number, no name
        "Specials",
        "The Movie",
        "",
    ],
)
def test_a_name_that_is_no_season_s_or_more_than_one_s_finds_none(text: str):
    assert season_called(text, POKEMON) is None


def test_a_season_s_name_may_have_the_show_s_before_it():
    names = {1: "Pokémon: Indigo League", 2: "Pokémon: Adventures on the Orange Islands"}

    assert season_called("Indigo League", names, "Pokémon") == 1
    assert season_called("Orange Islands", names, "Pokémon") == 2


def test_seasons_with_numbers_for_names_are_found_by_none():
    names = {1: "Season 1", 2: "Season 2", 3: "Part 3"}

    assert season_called("Season", names) is None
    assert season_called("Part 3", names) is None


@pytest.mark.parametrize("names", [POKEMON, {1: "Season 1", 2: "Season 2"}])
def test_a_number_alone_is_the_season_of_that_number(names: dict[int, str]):
    # "Pokemon 2" beside "Pokemon 1", "Overlord II": what a release calls a show's second season.
    assert [season_called(text, names) for text in ("2", "02", "II")] == [2, 2, 2]
    assert seasons_called("2", names) == [2]
    assert season_called("0", names) is None  # its specials
    assert season_called("26", names) is None  # it has no more: a title's own number
    assert season_called("1999", names) is None


def test_what_a_name_says_beside_its_show_is_what_follows_the_shows():
    shows = ("Pokémon", "ポケットモンスター")

    assert beside_its_show("Pokemon Orange Islands", shows) == "Orange Islands"
    assert beside_its_show("Pokemon Orange Islands", shows, "Pokemon") == "Orange Islands"
    assert beside_its_show("Orange Islands", shows, "Pokemon") == "Orange Islands"
    assert beside_its_show("Pokemon 02", shows, "Pokemon") == "02"
    assert beside_its_show("Pokemon", shows, "Pokemon") is None
    assert beside_its_show("Digimon Adventure", shows) is None


def test_the_names_a_show_may_have_are_what_comes_first_in_a_longer_one():
    # Before a dash or a colon first, then its first words.
    assert shows_named_first("Pokemon - Indigo League") == ["Pokemon", "Pokemon Indigo"]
    assert shows_named_first("Pokemon Advanced Challenge") == ["Pokemon", "Pokemon Advanced"]
    assert shows_named_first("One Piece East Blue") == ["One", "One Piece", "One Piece East"]
    assert shows_named_first("The Seven Deadly Sins Imperial Wrath of the Gods") == [
        "The Seven",
        "The Seven Deadly",  # enough for a search to find "The Seven Deadly Sins"
    ]
    assert shows_named_first("Bleach") == []


def test_a_name_of_more_than_one_season_is_none_of_them_but_is_some_seasons():
    names = {3: "The Johto Journeys", 4: "Johto League Champions"}

    assert season_called("Johto", names) is None
    assert seasons_called("Johto", names) == [3, 4]
    assert seasons_called("Kalos", {18: "Kalos Quest"}) == [18]
    assert seasons_called("Old rips", names) == []
