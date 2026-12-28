"""Videos called by a title of their own, with only the folder they're in, or a show's name before
it, to say which show's they are."""

import sqlite3
from pathlib import Path

import pytest

from kura import credentials, review
from kura.config import DataPaths
from tests.services import internet
from tests.shelf import identify, library


@pytest.fixture
def root(paths: DataPaths, tmp_path: Path) -> Path:
    credentials.save(paths, "tmdb", "a-test-key")
    return tmp_path / "Anime"


type Spot = tuple[str, int, int]  # the show, and the season and number in it


def placed(conn: sqlite3.Connection) -> dict[str, Spot | None]:
    """Where each video sits, by its path in the library without its ending; None for a waiting
    one."""
    rows = conn.execute(
        """SELECT f.path, f.season, f.episode, t.name FROM files f
           LEFT JOIN titles t ON t.id = f.title_id AND f.matched = 'sure'"""
    ).fetchall()
    return {
        Path(row["path"]).with_suffix("").as_posix().split("/Anime/", 1)[1]: (
            (row["name"], row["season"], row["episode"]) if row["name"] else None
        )
        for row in rows
    }


@pytest.mark.parametrize("minutes", [5, 24, 75])
@pytest.mark.parametrize(
    ("name", "special"),
    [
        ("Pokemon/Mewtwo Returns Special", 1),
        ("Pokemon/Mewtwo Returns Special (2000)", 1),
        ("Pokemon/2000 Mewtwo Returns Special", 1),
        ("Pokemon/Mewtwo Returns (TV Special) (2000)", 1),
        ("Pokemon/TV Special - Mewtwo Returns", 1),
        ("Pokemon/Pokemon Mewtwo Returns Special", 1),
        ("Pokemon/Pokemon - Mewtwo Returns Special", 1),
        ("Pokemon/The Mastermind of Mirage Pokemon Special", 5),
        ("Pokemon/Mega Evolution Special 2", 7),
        ("Pokemon/Pokemon Mega Evolution Special 2", 7),
        ("Pokemon (1997)/Pokemon (1997) - Mewtwo Returns", 1),
        ("Pokemon (1997)/Specials/Pokemon (1997) - Mewtwo Returns", 1),
        ("Downloads/Pokemon (1997) - Mewtwo Returns", 1),
        ("Downloads/Pokemon TV Special - Mewtwo Returns", 1),
        ("Downloads/Pokemon.Mewtwo.Returns.Special.480p.DVDRip.x264-GRP", 1),
    ],
)
def test_a_special_called_by_its_own_name_is_its_shows(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str, special: int, minutes: float
):
    library(conn, root, [f"{name}.mkv"], minutes=minutes)

    done = identify(paths, conn, internet())

    assert placed(conn) == {name: ("Pokémon", 0, special)}
    assert done.unsure == 0


@pytest.mark.parametrize(
    "name",
    [
        "Pokemon (1997)/Pokemon (1997) - Challenge of the Samurai",
        "Downloads/Pokemon (1997) - Challenge of the Samurai",
    ],
)
def test_so_is_an_episode(paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str):
    library(conn, root, [f"{name}.mkv"])

    identify(paths, conn, internet())

    assert placed(conn) == {name: ("Pokémon", 1, 4)}


def test_the_parts_of_a_special_called_by_its_own_name_are_that_special(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = [f"Pokemon/Mewtwo Returns Special - Part {part}" for part in (1, 2)]
    names += [f"Pokemon/The Mastermind of Mirage Pokemon Special Part {part}" for part in (1, 2)]
    library(conn, root, [f"{name}.mkv" for name in names], minutes=20)

    identify(paths, conn, internet())

    spots = [("Pokémon", 0, 1)] * 2 + [("Pokémon", 0, 5)] * 2
    assert placed(conn) == dict(zip(names, spots, strict=True))


@pytest.mark.parametrize("key", [True, False])
@pytest.mark.parametrize(
    "name",
    [
        "Winter Vacation Special",
        "Winter Vacation Special 2",
        "Zebra Crossing",
        "Pokemon (1997) - Zebra Crossing",
    ],
)
def test_one_its_show_doesnt_list_waits_with_the_show_as_the_guess(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str, key: bool
):
    if not key:
        credentials.forget(paths, "tmdb")
    library(conn, root, [f"Pokemon (1997)/{name}.mkv"], minutes=24)

    assert identify(paths, conn, internet(tmdb=key)).sure == 0

    [file] = review.waiting(conn)
    assert file.guesses[0]["title"] == "Pokémon"


def test_a_special_in_a_shows_folder_isnt_surely_another_shows(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Pokemon (1997)/My Hero Academia Special (2016).mkv"])

    assert identify(paths, conn, internet()).sure == 0

    [file] = review.waiting(conn)
    assert file.guesses[0]["title"] == "Pokémon"


def test_a_film_in_a_shows_folder_is_offered_the_films_first(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Pokemon (1997)/The Red Turtle (1950).mkv"], minutes=80)

    assert identify(paths, conn, internet()).sure == 0

    [file] = review.waiting(conn)
    assert [guess["title"] for guess in file.guesses][:2] == ["The Red Turtle", "Pokémon"]
    assert file.guesses[1]["reasons"] == ["It's in this series' folder"]
