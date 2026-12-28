"""Asking AniList: searches by any name, and single entries."""

import json
from pathlib import Path
from typing import cast

from kura.anilist import API, AniList
from kura.core.catalog import TitleKind
from tests.fake_web import Asked, FakeWeb, reply

ANSWERS = Path(__file__).parent / "data" / "anilist"


def saved(name: str) -> object:
    return json.loads((ANSWERS / f"{name}.json").read_text(encoding="utf-8"))


def test_a_search_asks_for_anime_by_name_and_reads_the_answer():
    web = FakeWeb({f"POST {API}": saved("cowboy-bebop")})

    found = AniList(web).search("Cowboy Bebop", 5)

    assert [(entry.id, entry.kind) for entry in found[:2]] == [
        (1, TitleKind.SERIES),
        (5, TitleKind.MOVIE),
    ]
    variables = web.asked[0].payload["variables"]
    assert variables == {"search": "Cowboy Bebop", "count": 5}
    assert "type: ANIME" in str(web.asked[0].payload["query"])


def test_one_entry_by_its_number():
    bebop = json.loads(json.dumps(saved("cowboy-bebop")))["data"]["Page"]["media"][0]

    def answer(asked: Asked) -> object:
        variables = asked.payload["variables"]
        return {"data": {"Media": bebop}} if variables == {"id": 1} else None

    web = FakeWeb({f"POST {API}": answer})

    entry = AniList(web).entry(1)

    assert entry is not None
    assert entry.title == "Cowboy Bebop"


def test_an_entry_anilist_doesnt_have_is_none():
    web = FakeWeb(
        {f"POST {API}": reply({"errors": [{"message": "Not Found.", "status": 404}]}, 404)}
    )

    assert AniList(web).entry(999_999_999) is None


def answering(names: dict[str, str]) -> FakeWeb:
    """AniList as it answers these searches (a saved answer's name each), and nothing for the
    rest, as it does for a name with a word or a letter none of an entry's names has."""

    def answer(asked: Asked) -> object:
        variables = asked.payload["variables"]
        assert isinstance(variables, dict)
        file = names.get(str(cast("dict[str, object]", variables)["search"]))
        return saved(file) if file else {"data": {"Page": {"media": []}}}

    return FakeWeb({f"POST {API}": answer})


def searched(web: FakeWeb) -> list[str]:
    """The names AniList was asked for, in order."""
    asked: list[str] = []
    for request in web.asked:
        variables = request.payload["variables"]
        assert isinstance(variables, dict)
        asked.append(str(cast("dict[str, object]", variables)["search"]))
    return asked


def test_a_name_is_asked_for_in_plain_letters():
    # AniList finds nothing for "Pokémon 4Ever", and the film for "Pokemon 4Ever".
    web = answering({"Pokemon 4Ever": "cowboy-bebop"})

    assert AniList(web).search("Pokémon 4Ever")

    assert searched(web) == ["Pokemon 4Ever"]


def test_a_name_only_found_as_it_is_written_is_asked_for_so():
    web = answering({"Pokémon": "cowboy-bebop"})

    assert AniList(web).search("Pokémon")

    assert searched(web) == ["Pokemon", "Pokémon"]


def test_a_japanese_name_is_asked_for_as_it_is():
    # Its marks are its letters (ガ isn't カ), and "½" isn't "1/2".
    web = answering({})
    anilist = AniList(web)

    anilist.search("機動戦士ガンダム")
    anilist.search("Ranma ½")

    assert searched(web) == ["機動戦士ガンダム", "Ranma ½"]


def test_a_series_films_are_asked_for_all_at_once():
    web = answering({"Pokemon": "pokemon-films"})

    found = AniList(web).films("Pokémon")

    assert {entry.kind for entry in found} == {TitleKind.MOVIE}
    assert len(found) == 18
    assert "format: MOVIE" in str(web.asked[0].payload["query"])
