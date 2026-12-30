"""AniList and TMDB as the tests stand them in: real AniList answers saved in tests/data/anilist,
and TMDB answers built in TMDB's shape (tests/tmdb_data.py), for Dragon Ball Z, Cowboy Bebop, My
Hero Academia and Pokémon, and The Red Turtle, which only TMDB knows."""

import json
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from typing import cast

from kura.anilist import API as ANILIST
from kura.core.words import normalize
from kura.tmdb import API as TMDB
from tests.fake_web import Answer, Asked, FakeWeb
from tests.tmdb_data import DBZ_SEASONS, movie_details, movie_search, tv_details, tv_search

SAVED = Path(__file__).parent / "data" / "anilist"

# What AniList answers, by what it's asked: real answers saved in tests/data/anilist. These are
# the answers to exactly these searches; as AniList does, a search with a word none of an entry's
# names has finds nothing ("Dragonball GT", "Dragon Ball Z - Movie 03 - The Tree of Might").
ANILIST_EXACT = {
    "dragon ball z: the tree of might": "dragon-ball-z-the-tree-of-might",
    "dragonball": "dragonball",
    "dragon ball gt": "dragon-ball-gt",
    "dragon ball super broly": "dragon-ball-super-broly",
    "dragon ball super: broly": "dragon-ball-super-broly",
    "pokemon": "pokemon",
    "mewtwo strikes back": "mewtwo-strikes-back",
    "pokemon: mewtwo strikes back": "pokemon-mewtwo-strikes-back",
    "pokemon 2000": "pokemon-2000",
    "pokemon journeys": "pokemon-journeys",
    "pokemon 3 - the movie": "pokemon-3-the-movie",
    "pokemon: the power of us": "pokemon-the-power-of-us",
    "pokemon the movie: the power of us": "pokemon-the-power-of-us",
    "pokemon - mewtwo returns": "pokemon-mewtwo-returns",
    "pokemon - hoopa - the mischief pokemon": "pokemon-hoopa",
}
# These answer any search that starts with them, more kindly than AniList.
ANILIST_ANSWERS = {
    "dragon ball z": "dragon-ball-z",
    "dbz": "dragon-ball-z",
    "cowboy bebop": "cowboy-bebop",
    "one piece": "one-piece",
    "my hero academia": "my-hero-academia",
}

DBZ_DETAILS = {
    **tv_details(12971, "Dragon Ball Z", DBZ_SEASONS, first_aired=date(1989, 4, 26)),
    "overview": "Five years after winning the World Martial Arts tournament, Goku is now living a"
    " peaceful life with his wife and son.",
    "genres": [
        {"id": 16, "name": "Animation"},
        {"id": 10759, "name": "Action & Adventure"},
        {"id": 10765, "name": "Sci-Fi & Fantasy"},
    ],
    "production_companies": [{"id": 5542, "name": "Toei Animation"}],
    "episode_run_time": [24],
    "last_air_date": "1996-01-31",
}
BEBOP_DETAILS = tv_details(
    30991,
    "Cowboy Bebop",
    (26,),
    first_aired=date(1998, 4, 3),
    specials=3,
    special_dates=(date(1998, 4, 3), date(1998, 6, 26), date(2012, 12, 21)),
    titles={(1, 1): "Asteroid Blues", (1, 2): "Stray Dog Strut"},
)


# My Hero Academia's first seven seasons, and two of its specials by the names TMDB gives them.
HEROES_DETAILS = tv_details(
    65930,
    "My Hero Academia",
    (13, 25, 25, 25, 25, 25, 21),
    first_aired=date(2016, 4, 3),
    specials=2,
    special_dates=(date(2020, 8, 16), date(2020, 8, 16)),
    titles={
        (0, 1): "Make It! Do-or-Die Survival Training (1)",
        (0, 2): "Make It! Do-or-Die Survival Training (2)",
    },
)


# Pokémon as TMDB has it: one show of many seasons, each with a name of its own, that AniList
# keeps as an anime for several (its first five seasons here) and lists the films of apart.
POKEMON = 60572
POKEMON_TITLES = {
    (1, 1): "Pokémon - I Choose You!",
    (1, 2): "Pokémon Emergency!",
    (1, 3): "Ash Catches a Pokémon",
    (1, 4): "Challenge of the Samurai",
    (1, 5): "Showdown in Pewter City",
    (1, 17): "Island of the Giant Pokémon",
    (1, 18): "Beauty and the Beach",
    (1, 19): "Tentacool & Tentacruel",
    (1, 20): "The Ghost of Maiden's Peak",
    (1, 21): "Bye Bye Butterfree",
    (1, 22): "Abra and the Psychic Showdown",
    (2, 1): "Pallet Party Panic",
    (2, 2): "A Scare in the Air",
    (3, 1): "Don't Touch That 'Dile",
    (0, 1): "Mewtwo Returns",
    (0, 2): "The Legend of Thunder! (1)",
    (0, 3): "The Legend of Thunder! (2)",
    (0, 4): "The Legend of Thunder! (3)",
    (0, 5): "The Mastermind of Mirage Pokémon",
    (0, 6): "Mega Evolution Special I",
    (0, 7): "Mega Evolution Special II",
    (0, 8): "Hoopa: The Mischief Pokémon",
}
POKEMON_DETAILS = tv_details(
    POKEMON,
    "Pokémon",
    (82, 36, 41, 52, 65),
    first_aired=date(1997, 4, 1),
    specials=8,
    special_dates=(
        date(2000, 12, 30),
        *[date(2001, 12, 30)] * 3,
        date(2006, 10, 13),
        date(2014, 4, 3),
        date(2014, 11, 6),
        date(2015, 7, 19),
    ),
    titles=POKEMON_TITLES,
    season_names={
        1: "Indigo League",
        2: "Adventures in the Orange Islands",
        3: "The Johto Journeys",
        4: "Johto League Champions",
        5: "Master Quest",
    },
)
POKEMON_FILMS = {
    10228: ("Pokémon: The First Movie - Mewtwo Strikes Back", date(1998, 7, 18), 75),
    12599: ("Pokémon: The Movie 2000", date(1999, 7, 17), 81),
    10991: ("Pokémon 3: The Movie", date(2000, 7, 8), 74),
    571891: ("Pokémon: Mewtwo Strikes Back - Evolution", date(2019, 7, 12), 98),
    436931: ("Pokémon the Movie: I Choose You!", date(2017, 7, 15), 98),
    494407: ("Pokémon the Movie: The Power of Us", date(2018, 7, 13), 98),
}


# Mewtwo Returns, which AniList lists as a special, as TMDB keeps it too: among its films.
MEWTWO_RETURNS = (16808, "Pokémon: Mewtwo Returns", date(2000, 12, 30))

# The Red Turtle, a co-production of Studio Ghibli's that AniList doesn't list: TMDB knows it by
# its English and French names, and by its Japanese one among its others.
RED_TURTLE = 337703
RED_TURTLE_NAMES = ("the red turtle", "la tortue rouge", "レッドタートル ある島の物語")
RED_TURTLE_FOUND = {
    "page": 1,
    "results": [
        {
            "id": RED_TURTLE,
            "title": "The Red Turtle",
            "original_title": "La Tortue rouge",
            "release_date": "2016-06-29",
            "genre_ids": [16, 14],
            "original_language": "fr",
            "poster_path": f"/poster-movie-{RED_TURTLE}.jpg",
            "popularity": 20.0,
        }
    ],
}


def anilist(airing: Mapping[int, int]) -> Callable[[Asked], object]:
    """AniList's searches and entries. `airing` moves a show's next episode on in its answers
    about one entry: what AniList says now, while a search kept from days ago says less."""

    def answer(asked: Asked) -> object:
        variables = cast("dict[str, object]", asked.payload["variables"])
        if "id" in variables:
            anime_id = cast("int", variables["id"])
            media = saved_entry(anime_id)
            if media is not None and anime_id in airing:
                known = cast("dict[str, object]", media)
                media = {**known, "nextAiringEpisode": {"episode": airing[anime_id]}}
            return {"data": {"Media": media}}
        search = str(variables.get("search", "")).casefold()
        file = ANILIST_EXACT.get(search) or next(
            (f for name, f in ANILIST_ANSWERS.items() if search.startswith(name)), None
        )
        if file is None:
            return {"data": {"Page": {"media": []}}}
        films = "format: MOVIE" in str(asked.payload["query"])  # a series' films alone
        if films and (SAVED / f"{file}-films.json").exists():
            file = f"{file}-films"
        found = json.loads((SAVED / f"{file}.json").read_text(encoding="utf-8"))
        if films:
            page = found["data"]["Page"]
            page["media"] = [media for media in page["media"] if media["format"] == "MOVIE"]
        return found

    return answer


def saved_entry(anime_id: int) -> object:
    """One entry from the saved searches, as AniList answers a question about it."""
    for file in sorted(SAVED.glob("*.json")):
        answer = json.loads(file.read_text(encoding="utf-8"))
        for media in answer["data"]["Page"]["media"]:
            if media["id"] == anime_id:
                return media
    return None


def tmdb_show(details: dict[str, object]) -> Callable[[Asked], object]:
    """A /tv/{id} that answers the way TMDB does: the show, or the show with seasons appended."""

    def answer(asked: Asked) -> object:
        wanted = asked.query.get("append_to_response")
        if wanted is None:
            return {key: value for key, value in details.items() if not key.startswith("season/")}
        return {"id": details["id"], **{key: details[key] for key in wanted.split(",")}}

    return answer


def tmdb_search_tv(asked: Asked) -> object:
    query = asked.query["query"].casefold()
    # TMDB knows Dragon Ball Z by its Spanish name too, as AniList doesn't.
    if query in ("dragon ball z", "bola de dragon z"):
        return tv_search((12971, "Dragon Ball Z", date(1989, 4, 26)))
    if query == "cowboy bebop":
        return tv_search((30991, "Cowboy Bebop", date(1998, 4, 3)))
    if query == "my hero academia":
        return tv_search((65930, "My Hero Academia", date(2016, 4, 3)))
    if normalize(query) == "pokemon":
        return tv_search((POKEMON, "Pokémon", date(1997, 4, 1)))
    return {"results": []}


def tmdb_search_movie(asked: Asked) -> object:
    query = asked.query["query"].casefold()
    if query.startswith("cowboy bebop"):
        return movie_search((11299, "Cowboy Bebop: The Movie", date(2001, 9, 1)))
    if query.startswith("my hero academia"):
        return movie_search((505262, "My Hero Academia: Two Heroes", date(2018, 8, 3)))
    if query in RED_TURTLE_NAMES:
        return RED_TURTLE_FOUND
    words = set(normalize(query).split())
    if "pokemon" in words:
        found = [
            (movie_id, name, released)
            for movie_id, (name, released, _) in POKEMON_FILMS.items()
            if words <= set(normalize(name).split())
        ]
        return movie_search(*found)
    return {"results": []}


def internet(*, tmdb: bool = True, airing: Mapping[int, int] | None = None) -> FakeWeb:
    answers: dict[str, Answer] = {f"POST {ANILIST}": anilist(airing or {})}
    if tmdb:
        answers |= {
            f"GET {TMDB}/search/tv": tmdb_search_tv,
            f"GET {TMDB}/search/movie": tmdb_search_movie,
            f"GET {TMDB}/tv/12971": tmdb_show(DBZ_DETAILS),
            f"GET {TMDB}/tv/12971/alternative_titles": {
                "id": 12971,
                "results": [{"iso_3166_1": "ES", "title": "Bola de Dragón Z", "type": ""}],
            },
            f"GET {TMDB}/tv/30991": tmdb_show(BEBOP_DETAILS),
            f"GET {TMDB}/movie/11299": movie_details(
                11299, "Cowboy Bebop: The Movie", date(2001, 9, 1), 115
            ),
            f"GET {TMDB}/tv/65930": tmdb_show(HEROES_DETAILS),
            f"GET {TMDB}/movie/505262": movie_details(
                505262, "My Hero Academia: Two Heroes", date(2018, 8, 3), 96
            ),
            f"GET {TMDB}/tv/{POKEMON}": tmdb_show(POKEMON_DETAILS),
            **{
                f"GET {TMDB}/movie/{movie_id}": movie_details(movie_id, *film)
                for movie_id, film in POKEMON_FILMS.items()
            },
            f"GET {TMDB}/movie/{RED_TURTLE}": {
                **movie_details(RED_TURTLE, "The Red Turtle", date(2016, 6, 29), 80),
                "original_title": "La Tortue rouge",
            },
            f"GET {TMDB}/movie/{RED_TURTLE}/alternative_titles": {
                "id": RED_TURTLE,
                "titles": [
                    {"iso_3166_1": "JP", "title": "レッドタートル ある島の物語", "type": ""}
                ],
            },
        }
    return FakeWeb(answers)


def special_as_a_film() -> FakeWeb:
    """The internet, with Mewtwo Returns among TMDB's films: a special on AniList, as an OVA or a
    special that's one video often is."""
    web = internet()
    films = cast("Callable[[Asked], object]", web.answers[f"GET {TMDB}/search/movie"])

    def search(asked: Asked) -> object:
        if "mewtwo returns" in asked.query["query"].casefold():
            return movie_search(MEWTWO_RETURNS)
        return films(asked)

    web.answers[f"GET {TMDB}/search/movie"] = search
    web.answers[f"GET {TMDB}/movie/{MEWTWO_RETURNS[0]}"] = movie_details(*MEWTWO_RETURNS, 63)
    return web
