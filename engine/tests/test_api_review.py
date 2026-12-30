"""Files waiting for a match: the owner's choice, pinned, and "not anime"."""

import json
import sqlite3
import time
from datetime import date
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient

from kura import credentials, titles
from kura.anilist import API as ANILIST
from kura.anilist import AniList
from kura.api import create_app
from kura.cache import Cache
from kura.config import DataPaths
from kura.tmdb import API as TMDB
from kura.web import Service
from tests.conftest import TOKEN
from tests.fake_web import Asked, FakeWeb, reply
from tests.services import SAVED, internet, tmdb_show
from tests.shelf import identify, library
from tests.tmdb_data import tv_details

COWBOY_BEBOP = json.loads((SAVED / "cowboy-bebop.json").read_text(encoding="utf-8"))
SERIES = next(m for m in COWBOY_BEBOP["data"]["Page"]["media"] if m["id"] == 1)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "Anime"


@pytest.fixture
def waiting(paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb) -> FakeWeb:
    """Four [subs] episodes in Downloads that Kura couldn't name, as on the design's board."""
    library(conn, root, [f"Downloads/[subs] ep0{n} final.mkv" for n in (3, 4, 5, 6)])
    identify(paths, conn, internet())
    stood_in = internet()
    web.answers.update(stood_in.answers)
    return web


def test_the_files_kura_couldnt_name_wait_with_their_facts(client: TestClient, waiting: FakeWeb):
    found = client.get("/review").json()

    assert [f["episode"] for f in found] == [3, 4, 5, 6]
    first = found[0]
    assert (first["group"], first["kind"], first["height"], first["codec"]) == (
        "subs",
        "episode",
        540,
        "hevc",
    )
    assert first["audio"] == ["jpn"]
    assert len(first["alike"]) == 3  # the other [subs] files beside it


def test_searching_anilist_scores_its_entries_against_the_file(
    client: TestClient, waiting: FakeWeb
):
    [first, *_] = client.get("/review").json()

    found = client.get(f"/review/{first['id']}/search", params={"q": "Cowboy Bebop"}).json()

    assert found[0]["anilistId"] == 1
    assert found[0]["title"] == "Cowboy Bebop"
    assert 0 <= found[0]["confidence"] <= 100


def test_a_search_takes_the_file_for_what_the_owner_says_it_is(
    client: TestClient, paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb
):
    library(conn, root, ["Downloads/PKMN 03.avi"], minutes=74)
    identify(paths, conn, internet())
    web.answers.update(internet().answers)
    [file] = client.get("/review").json()

    def found(**said: str) -> list[str]:
        asked = {"q": "Pokemon", **said}
        guesses = client.get(f"/review/{file['id']}/search", params=asked).json()
        return [guess["kind"] for guess in guesses]

    assert found()[0] == "series"  # its name reads as an episode's
    assert found(kind="movie")[:18] == ["movie"] * 18  # every film AniList finds by the name


def test_searches_wait_out_anilists_limit_with_the_rest_of_kura(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb
):
    library(conn, root, ["Downloads/[subs] ep03 final.mkv"])
    identify(paths, conn, internet())
    waited: list[float] = []
    app = create_app(TOKEN, paths, transport=web)
    service = Service("AniList", web, sleep=waited.append)
    app.state.anilist = AniList(service=service, cache=Cache(paths.cache))
    spent = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(time.time() + 30)}
    web.answers[f"POST {ANILIST}"] = reply({"data": {"Page": {"media": []}}}, headers=spent)
    headers = {"Authorization": f"Bearer {TOKEN}"}

    with TestClient(app, base_url="http://127.0.0.1", headers=headers) as client:
        [first] = client.get("/review").json()
        for text in ("Trigun", "Akira"):
            client.get(f"/review/{first['id']}/search", params={"q": text})

    assert len(waited) == 1  # the second waited for the minute's reset
    assert 0 < waited[0] <= 30


def test_the_owners_choice_places_the_files_and_sticks(
    client: TestClient, waiting: FakeWeb, paths: DataPaths, conn: sqlite3.Connection
):
    credentials.save(paths, "tmdb", "a-test-key")
    waiting.answers[f"POST {ANILIST}"] = lambda asked: _entry_or_search(asked)
    [first, *_] = client.get("/review").json()

    answer = client.post(
        f"/review/{first['id']}", json={"anilistId": 1, "kind": "episode", "also": first["alike"]}
    )

    assert answer.json()["placed"] == 4
    rows = conn.execute(
        "SELECT episode, season, matched, pinned FROM files ORDER BY episode"
    ).fetchall()
    assert [tuple(row) for row in rows] == [(n, 1, "sure", 1) for n in (3, 4, 5, 6)]
    assert client.get("/review").json() == []

    identify(paths, conn, internet())  # a rescan
    assert conn.execute("SELECT COUNT(*) FROM files WHERE pinned = 1").fetchone()[0] == 4


def test_a_choice_kura_cant_place_asks_which_episode(
    client: TestClient, paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Old DVDs/VTS_01_1.VOB"])
    identify(paths, conn, internet())
    web.answers.update(internet().answers)
    [found] = client.get("/review").json()

    answer = client.post(f"/review/{found['id']}", json={"anilistId": 813, "kind": "episode"})

    assert answer.status_code == 422
    assert answer.json()["detail"].startswith("Which episode is it?")
    assert len(client.get("/review").json()) == 1

    answer = client.post(
        f"/review/{found['id']}", json={"anilistId": 813, "kind": "episode", "episode": 150}
    )

    assert answer.json()["placed"] == 1
    row = conn.execute("SELECT season, episode, pinned FROM files").fetchone()
    assert tuple(row) == (5, 11, 1)


def test_the_owner_gives_the_season_with_the_episode(
    client: TestClient, waiting: FakeWeb, paths: DataPaths, conn: sqlite3.Connection
):
    credentials.save(paths, "tmdb", "a-test-key")
    [first, *_] = client.get("/review").json()
    choice = {"anilistId": 813, "kind": "episode", "episode": 8}

    unsure = client.post(f"/review/{first['id']}", json={**choice, "season": 0})
    answer = client.post(f"/review/{first['id']}", json={**choice, "season": 3})

    assert unsure.status_code == 422  # season 0 holds the specials: a special says so
    assert answer.json()["placed"] == 1
    row = conn.execute("SELECT season, episode FROM files WHERE id = ?", (first["id"],)).fetchone()
    assert tuple(row) == (3, 8)


def test_a_titles_new_match_takes_the_season_given_for_the_file_shown_alone(
    client: TestClient, paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, [f"Cowboy Bebop/Cowboy Bebop - 0{n}.mkv" for n in (1, 2)])
    identify(paths, conn, internet())
    web.answers.update(internet().answers)
    [bebop] = [row[0] for row in conn.execute("SELECT id FROM titles")]
    [first] = client.get("/review", params={"title": bebop}).json()

    client.post(
        f"/review/{first['id']}",
        json={"anilistId": 813, "kind": "episode", "title": bebop, "season": 3, "episode": 1},
    )

    rows = conn.execute("SELECT path, season, episode FROM files ORDER BY path")
    assert [(Path(row[0]).name, row[1], row[2]) for row in rows] == [
        ("Cowboy Bebop - 01.mkv", 3, 1),
        ("Cowboy Bebop - 02.mkv", 1, 2),  # the rest of the title by their names, as before
    ]


def test_a_titles_match_changes_for_all_its_files_at_once(
    client: TestClient, paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, [f"Cowboy Bebop/Cowboy Bebop - 0{n}.mkv" for n in (1, 2, 3)])
    identify(paths, conn, internet())
    web.answers.update(internet().answers)
    [bebop] = [row[0] for row in conn.execute("SELECT id FROM titles")]

    [first] = client.get("/review", params={"title": bebop}).json()
    answer = client.post(
        f"/review/{first['id']}", json={"anilistId": 813, "kind": "episode", "title": bebop}
    )

    assert (first["episode"], len(first["alike"]), first["guesses"][0]["title"]) == (
        1,
        2,
        "Cowboy Bebop",
    )
    assert (answer.json()["placed"], answer.json()["waiting"]) == (3, 0)
    moved_to = answer.json()["titleId"]
    rows = conn.execute("SELECT title_id, season, episode, pinned FROM files ORDER BY episode")
    assert [tuple(row) for row in rows] == [(moved_to, 1, n, 1) for n in (1, 2, 3)]
    assert client.get(f"/titles/{moved_to}").json()["name"] == "Dragon Ball Z"
    assert client.get("/review", params={"title": bebop}).json() == []


def test_not_anime_is_left_out_for_good(
    client: TestClient, waiting: FakeWeb, conn: sqlite3.Connection
):
    [first, *_] = client.get("/review").json()

    assert client.post(f"/review/{first['id']}/ignore").status_code == 204

    assert len(client.get("/review").json()) == 3
    row = conn.execute("SELECT matched, pinned FROM files WHERE id = ?", (first["id"],)).fetchone()
    assert tuple(row) == ("ignored", 1)


def test_not_anime_is_listed_and_can_wait_for_a_match_again(
    client: TestClient, waiting: FakeWeb, conn: sqlite3.Connection
):
    [first, *_] = client.get("/review").json()
    client.post(f"/review/{first['id']}/ignore")

    [listed] = client.get("/review/ignored").json()
    assert (listed["id"], listed["path"], listed["size"]) == (
        first["id"],
        first["path"],
        first["size"],
    )
    assert client.delete(f"/review/{first['id']}/ignore").status_code == 204

    assert client.get("/review/ignored").json() == []
    assert first["id"] in [f["id"] for f in client.get("/review").json()]
    row = conn.execute(
        "SELECT matched, pinned, identified_at FROM files WHERE id = ?", (first["id"],)
    ).fetchone()
    assert tuple(row) == ("none", 0, None)  # looked up afresh at the next scan


def test_searching_by_a_name_only_tmdb_knows_finds_it_through_tmdb(
    client: TestClient, waiting: FakeWeb, paths: DataPaths
):
    credentials.save(paths, "tmdb", "a-test-key")
    [first, *_] = client.get("/review").json()

    found = client.get(f"/review/{first['id']}/search", params={"q": "Bola de Dragon Z"}).json()

    assert found[0]["anilistId"] == 813
    assert found[0]["reasons"][0] == "TMDB knows it as Dragon Ball Z"


def test_a_search_with_tmdb_away_shows_what_anilist_finds(
    client: TestClient, waiting: FakeWeb, paths: DataPaths
):
    credentials.save(paths, "tmdb", "a-test-key")
    [first, *_] = client.get("/review").json()
    waiting.answers[f"GET {TMDB}/search/tv"] = reply({"status_message": "No."}, status=400)

    found = client.get(f"/review/{first['id']}/search", params={"q": "Mewtwo Strikes Back"}).json()

    assert f"GET {TMDB}/search/tv" in waiting.paths()
    assert found


@pytest.fixture
def turtle(paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb) -> int:
    """The Red Turtle, which AniList doesn't list, waiting since a scan without a TMDB key."""
    library(conn, root, ["Movies/The Red Turtle (2016)/The Red Turtle (2016).mp4"], minutes=80)
    identify(paths, conn, internet())
    web.answers.update(internet().answers)
    credentials.save(paths, "tmdb", "a-test-key")
    return conn.execute("SELECT id FROM files").fetchone()[0]


@pytest.mark.parametrize(
    "name", ["the red turtle", "La Tortue rouge", "レッドタートル ある島の物語"]
)
def test_a_film_anilist_doesnt_list_is_found_on_tmdb_by_any_of_its_names(
    client: TestClient, turtle: int, name: str
):
    [found] = client.get(f"/review/{turtle}/search", params={"q": name}).json()

    assert (found["anilistId"], found["tmdbType"], found["tmdbId"]) == (None, "movie", 337703)
    assert (found["title"], found["kind"], found["year"]) == ("The Red Turtle", "movie", 2016)
    assert found["cover"] == "/poster-movie-337703.jpg"
    assert found["reasons"][0] == "Only TMDB knows it"
    assert found["confidence"] >= 75


def test_choosing_a_film_only_tmdb_knows_makes_it_a_title_of_tmdbs_alone(
    client: TestClient, turtle: int, paths: DataPaths, conn: sqlite3.Connection
):
    answer = client.post(
        f"/review/{turtle}", json={"tmdbType": "movie", "tmdbId": 337703, "kind": "movie"}
    )

    assert answer.json()["placed"] == 1
    row = conn.execute(
        """SELECT f.matched, f.pinned, f.anilist_id, t.tmdb_type, t.tmdb_id, t.anilist_id
           FROM files AS f JOIN titles AS t ON t.id = f.title_id"""
    ).fetchone()
    assert tuple(row) == ("sure", 1, None, "movie", 337703, None)
    shown = client.get(f"/titles/{answer.json()['titleId']}").json()
    assert (shown["name"], shown["kind"]) == ("The Red Turtle", "movie")

    identify(paths, conn, internet())  # a rescan
    row = conn.execute("SELECT pinned, title_id FROM files").fetchone()
    assert tuple(row) == (1, answer.json()["titleId"])


def test_a_choice_names_what_the_file_is(client: TestClient, turtle: int):
    answer = client.post(f"/review/{turtle}", json={"kind": "movie", "tmdbType": "movie"})

    assert answer.status_code == 422


def test_offline_a_choice_changes_nothing_and_says_so(
    client: TestClient, waiting: FakeWeb, conn: sqlite3.Connection
):
    [first, *_] = client.get("/review").json()
    waiting.offline = True

    answer = client.post(f"/review/{first['id']}", json={"anilistId": 1})

    assert answer.status_code == 503
    assert answer.json()["detail"].endswith("Nothing was changed; try again in a moment.")
    assert conn.execute("SELECT COUNT(*) FROM files WHERE pinned = 1").fetchone()[0] == 0


def _entry_or_search(asked: Asked) -> object:
    variables = cast("dict[str, object]", asked.payload["variables"])
    if variables.get("id") == 1:
        return {"data": {"Media": SERIES}}
    return COWBOY_BEBOP


def test_a_titles_specials_keep_their_kind_and_files_that_dont_fit_wait(
    client: TestClient, paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb
):
    credentials.save(paths, "tmdb", "a-test-key")
    names = ["Cowboy Bebop - SP02.mkv", "Cowboy Bebop - 01.mkv", "Cowboy Bebop - 02.mkv"]
    library(conn, root, [f"Bebop/{name}" for name in names])
    identify(paths, conn, internet())
    web.answers.update(internet().answers)
    bebop = conn.execute("SELECT title_id FROM files WHERE path LIKE '%- 01.mkv'").fetchone()[0]
    with conn:  # the special, placed by the owner earlier
        conn.execute(
            """UPDATE files SET title_id = ?, season = 0, episode = 2, matched = 'sure',
                      pinned = 1
               WHERE path LIKE '%SP02.mkv'""",
            (bebop,),
        )

    [first] = client.get("/review", params={"title": bebop}).json()
    answer = client.post(
        f"/review/{first['id']}", json={"anilistId": 813, "kind": "episode", "title": bebop}
    ).json()

    assert (first["kind"], first["episode"], len(first["alike"])) == ("episode", 1, 2)
    assert (answer["placed"], answer["waiting"]) == (2, 1)
    rows = conn.execute("SELECT path, title_id, season, episode, matched FROM files ORDER BY path")
    assert [(Path(row[0]).name, *tuple(row)[1:]) for row in rows] == [
        ("Cowboy Bebop - 01.mkv", answer["titleId"], 1, 1, "sure"),
        ("Cowboy Bebop - 02.mkv", answer["titleId"], 1, 2, "sure"),
        ("Cowboy Bebop - SP02.mkv", None, None, None, "unsure"),  # not a second episode 2
    ]
    [waiting] = client.get("/review").json()
    assert Path(waiting["path"]).name == "Cowboy Bebop - SP02.mkv"


def test_a_file_from_another_title_cant_change_this_ones_match(
    client: TestClient, paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Bebop/Cowboy Bebop - 01.mkv", "DBZ/Dragon Ball Z - 001.mkv"])
    identify(paths, conn, internet())
    web.answers.update(internet().answers)
    [(bebop, _), (_, dbz_file)] = conn.execute(
        "SELECT title_id, id FROM files ORDER BY path"
    ).fetchall()

    answer = client.post(
        f"/review/{dbz_file}", json={"anilistId": 813, "kind": "episode", "title": bebop}
    )

    assert answer.status_code == 404


@pytest.fixture
def bebop(paths: DataPaths, conn: sqlite3.Connection, root: Path, web: FakeWeb) -> list[int]:
    """Three Cowboy Bebop episodes Kura matched by itself: their files, in episode order."""
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, [f"Cowboy Bebop/Cowboy Bebop - 0{n}.mkv" for n in (1, 2, 3)])
    identify(paths, conn, internet())
    web.answers.update(internet().answers)
    return [row[0] for row in conn.execute("SELECT id FROM files ORDER BY path")]


def test_one_video_is_asked_about_alone_with_what_its_matched_to_now(
    client: TestClient, bebop: list[int], conn: sqlite3.Connection
):
    [title] = [row[0] for row in conn.execute("SELECT id FROM titles")]

    [found] = client.get("/review", params={"file": bebop[1]}).json()

    assert (found["id"], found["episode"], found["alike"]) == (bebop[1], 2, [])
    assert found["matched"] == {
        "titleId": title,
        "name": "Cowboy Bebop",
        "files": 3,
        "anilistId": 1,
        "tmdbType": None,
        "tmdbId": None,
    }
    assert [guess["anilistId"] for guess in found["guesses"]].count(1) == 1  # among its guesses


def test_one_videos_new_match_moves_it_alone_and_sticks(
    client: TestClient, bebop: list[int], paths: DataPaths, conn: sqlite3.Connection
):
    [title] = [row[0] for row in conn.execute("SELECT id FROM titles")]

    answer = client.post(f"/review/{bebop[1]}", json={"anilistId": 813, "kind": "episode"}).json()

    assert (answer["placed"], answer["waiting"], answer["title"]) == (1, 0, "Dragon Ball Z")
    rows = conn.execute("SELECT title_id, episode, pinned FROM files ORDER BY path").fetchall()
    assert [tuple(row) for row in rows] == [
        (title, 1, 0),
        (answer["titleId"], 2, 1),  # by its own name's number, in the title chosen
        (title, 3, 0),
    ]
    [again] = client.get("/review", params={"file": bebop[1]}).json()
    assert (again["matched"]["name"], again["matched"]["files"]) == ("Dragon Ball Z", 1)
    assert again["matched"]["anilistId"] == 813
    now = again["guesses"][0]  # what the owner chose leads the guesses Kura had
    assert (now["anilistId"], now["title"], now["kind"]) == (813, "Dragon Ball Z", "series")
    assert (now["confidence"], now["reasons"]) == (100, ["Your choice"])
    assert [guess["anilistId"] for guess in again["guesses"]].count(813) == 1

    identify(paths, conn, internet())  # a rescan
    row = conn.execute("SELECT title_id, pinned FROM files WHERE id = ?", (bebop[1],)).fetchone()
    assert tuple(row) == (answer["titleId"], 1)


def test_what_a_video_is_matched_to_now_shows_the_poster_the_owner_chose(
    client: TestClient, bebop: list[int], conn: sqlite3.Connection
):
    client.post(f"/review/{bebop[1]}", json={"anilistId": 813, "kind": "episode"})
    with conn:
        conn.execute("UPDATE titles SET poster = '/its-own.jpg' WHERE name = 'Dragon Ball Z'")

    [found] = client.get("/review", params={"file": bebop[1]}).json()
    assert found["guesses"][0]["cover"] == "/its-own.jpg"

    with conn:
        conn.execute("UPDATE titles SET poster_choice = '/chosen.jpg' WHERE name = 'Dragon Ball Z'")
    [found] = client.get("/review", params={"file": bebop[1]}).json()
    assert found["guesses"][0]["cover"] == "/chosen.jpg"


def test_the_owners_own_choice_leads_the_guesses_wherever_kura_ranked_it(
    client: TestClient, bebop: list[int], conn: sqlite3.Connection
):
    [found] = client.get("/review", params={"file": bebop[0]}).json()
    kept = found["guesses"][0]  # what the scan matched it to
    other = {**kept, "anilistId": 6, "title": "Trigun", "confidence": 97}
    with conn:  # the owner chose the second of Kura's guesses
        conn.execute(
            "UPDATE files SET guesses = ?, confidence = 100, pinned = 1 WHERE id = ?",
            (json.dumps([other, kept]), bebop[0]),
        )

    [again] = client.get("/review", params={"file": bebop[0]}).json()

    assert [guess["anilistId"] for guess in again["guesses"]] == [1, 6]
    now = again["guesses"][0]
    assert (now["confidence"], now["reasons"]) == (100, ["Your choice"])
    assert (now["title"], now["episodes"], now["cover"]) == (  # the rest as Kura kept it
        kept["title"],
        kept["episodes"],
        kept["cover"],
    )


def test_a_match_of_kuras_own_keeps_its_place_among_the_guesses(
    client: TestClient, bebop: list[int], conn: sqlite3.Connection
):
    [found] = client.get("/review", params={"file": bebop[0]}).json()
    kept = found["guesses"][0]
    other = {**kept, "anilistId": 6, "title": "Trigun", "confidence": 97}
    with conn:  # matched to the second of its guesses, as its episodes' own titles can make it
        conn.execute(
            "UPDATE files SET guesses = ? WHERE id = ?", (json.dumps([other, kept]), bebop[0])
        )

    [again] = client.get("/review", params={"file": bebop[0]}).json()

    assert [guess["anilistId"] for guess in again["guesses"]] == [6, 1]
    assert again["guesses"][1] == kept
    assert again["matched"]["anilistId"] == 1


def test_a_video_the_library_no_longer_holds_isnt_asked_about(
    client: TestClient, bebop: list[int], conn: sqlite3.Connection
):
    with conn:
        conn.execute("UPDATE files SET gone_at = '2026-01-01' WHERE id = ?", (bebop[0],))

    assert client.get("/review", params={"file": bebop[0]}).json() == []
    assert client.get("/review", params={"file": 999}).json() == []


def test_a_matched_video_can_be_set_aside_as_not_anime(
    client: TestClient, bebop: list[int], conn: sqlite3.Connection
):
    [title] = [row[0] for row in conn.execute("SELECT id FROM titles")]

    assert client.post(f"/review/{bebop[2]}/ignore").status_code == 204

    row = conn.execute(
        "SELECT title_id, season, episode, matched, pinned FROM files WHERE id = ?", (bebop[2],)
    ).fetchone()
    assert tuple(row) == (None, None, None, "ignored", 1)
    assert [each["id"] for each in client.get("/review/ignored").json()] == [bebop[2]]
    assert len(client.get(f"/titles/{title}").json()["videos"]) == 2
    [found] = client.get("/review", params={"file": bebop[2]}).json()
    assert found["matched"] is None


def test_a_video_matched_to_a_film_only_tmdb_knows_says_so(client: TestClient, turtle: int):
    chosen = client.post(
        f"/review/{turtle}", json={"tmdbType": "movie", "tmdbId": 337703, "kind": "movie"}
    ).json()

    [found] = client.get("/review", params={"file": turtle}).json()

    assert found["matched"] == {
        "titleId": chosen["titleId"],
        "name": "The Red Turtle",
        "files": 1,
        "anilistId": None,
        "tmdbType": "movie",
        "tmdbId": 337703,
    }
    now = found["guesses"][0]
    assert (now["anilistId"], now["tmdbType"], now["tmdbId"]) == (None, "movie", 337703)
    assert (now["title"], now["cover"]) == ("The Red Turtle", "/poster-movie-337703.jpg")


def test_a_video_kept_where_it_is_stays_there_for_good(
    client: TestClient, bebop: list[int], paths: DataPaths, conn: sqlite3.Connection
):
    [title] = [row[0] for row in conn.execute("SELECT id FROM titles")]
    with conn:  # a special its name doesn't tell of, due to be looked up again
        conn.execute(
            """UPDATE files SET season = 0, episode = 7, confidence = 80, identified_at = NULL
               WHERE id = ?""",
            (bebop[1],),
        )

    answer = client.post(f"/review/{bebop[1]}/keep")

    assert answer.status_code == 204
    identify(paths, conn, internet())  # a rescan
    row = conn.execute(
        "SELECT title_id, season, episode, matched, confidence, pinned FROM files WHERE id = ?",
        (bebop[1],),
    ).fetchone()
    assert tuple(row) == (title, 0, 7, "sure", 100, 1)


def test_a_video_without_a_match_has_none_to_keep(
    client: TestClient, waiting: FakeWeb, conn: sqlite3.Connection
):
    [first, *_] = client.get("/review").json()

    answers = [client.post(f"/review/{file_id}/keep") for file_id in (first["id"], 999)]

    assert [answer.status_code for answer in answers] == [404, 404]
    assert answers[0].json()["detail"] == "That video has no match to keep."
    assert conn.execute("SELECT COUNT(*) FROM files WHERE pinned = 1").fetchone()[0] == 0


# The show's own list on "Which anime is this?" (board 3.3).


def _picked(
    client: TestClient,
    file_id: int,
    kind: str,
    *,
    anilist: int = 1,
    alike: bool = False,
) -> dict[str, object]:
    """What a guess's show lists for a file, as the page asks for it (Cowboy Bebop's, unless
    another AniList entry is given), read alone or with the files like it."""
    asked = {"anilist": anilist, "kind": kind, "alike": alike}
    answer = client.get(f"/review/{file_id}/episodes", params=asked)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _states(found: dict[str, object]) -> dict[tuple[int, int], str]:
    listed = cast("list[dict[str, object]]", found["episodes"])
    return {
        (cast("int", each["season"]), cast("int", each["number"])): cast("str", each["state"])
        for each in listed
    }


def _spot(conn: sqlite3.Connection, file_id: int) -> tuple[object, ...]:
    row = conn.execute(
        "SELECT season, episode, episode_end, part, pinned FROM files WHERE id = ?", (file_id,)
    ).fetchone()
    return tuple(row)


def test_a_guess_lists_its_shows_episodes_and_where_the_files_name_puts_it(
    client: TestClient, waiting: FakeWeb, paths: DataPaths, conn: sqlite3.Connection
):
    credentials.save(paths, "tmdb", "a-test-key")
    waiting.answers[f"POST {ANILIST}"] = _entry_or_search
    [first, *_] = client.get("/review").json()
    kept = "SELECT (SELECT COUNT(*) FROM titles), (SELECT COUNT(*) FROM anilist_links)"
    before = tuple(conn.execute(kept).fetchone())

    found = _picked(client, first["id"], "episode")

    listed = cast("list[dict[str, object]]", found["episodes"])
    assert len(listed) == 29  # Cowboy Bebop's 26 episodes and its 3 specials
    assert {
        "season": 1,
        "number": 2,
        "name": "Stray Dog Strut",
        "minutes": 24,
        "state": "missing",
    } in listed
    assert set(_states(found).values()) == {"missing"}  # the library holds none of it
    assert found["at"] == {"season": 1, "episode": 3, "last": None, "part": None}  # "ep03"
    assert found["sits"] is False  # by its name: it isn't the show's yet
    assert tuple(conn.execute(kept).fetchone()) == before  # only looked at: nothing is saved


def test_the_list_says_what_the_library_holds_and_where_a_video_sits(
    client: TestClient, bebop: list[int]
):
    found = _picked(client, bebop[1], "episode")

    states = _states(found)
    assert [states[(1, number)] for number in (1, 2, 3, 4)] == [
        "held",
        "missing",  # its own episode: no other video holds it
        "held",
        "missing",
    ]
    assert found["at"] == {"season": 1, "episode": 2, "last": None, "part": None}
    assert found["sits"] is True  # where it is, whatever its name says


def test_an_episode_still_to_air_says_so(client: TestClient, waiting: FakeWeb, paths: DataPaths):
    credentials.save(paths, "tmdb", "a-test-key")
    waiting.answers[f"POST {ANILIST}"] = _entry_or_search
    airing = tv_details(
        30991,
        "Cowboy Bebop",
        (26,),
        first_aired=date(1998, 4, 3),
        status="Returning Series",
        aired={(1, 26): date(2099, 1, 1)},
    )
    waiting.answers[f"GET {TMDB}/tv/30991"] = tmdb_show(airing)
    [first, *_] = client.get("/review").json()

    states = _states(_picked(client, first["id"], "episode"))

    assert (states[(1, 25)], states[(1, 26)]) == ("missing", "upcoming")


def test_a_film_has_no_list_to_pick_from(client: TestClient, bebop: list[int]):
    nothing: dict[str, object] = {"episodes": [], "at": None, "sits": False}

    assert _picked(client, bebop[0], "movie") == nothing  # the owner says it's a film
    assert _picked(client, bebop[0], "episode", anilist=5) == nothing  # the entry is one


def test_an_anime_only_anilist_lists_has_no_list_till_the_library_holds_it(
    client: TestClient, waiting: FakeWeb
):
    waiting.answers[f"POST {ANILIST}"] = _entry_or_search  # and no TMDB key
    [first, *_] = client.get("/review").json()

    found = _picked(client, first["id"], "episode")

    assert found == {"episodes": [], "at": None, "sits": False}


def test_offline_a_guesss_list_says_so(client: TestClient, waiting: FakeWeb):
    [first, *_] = client.get("/review").json()
    waiting.offline = True

    answer = client.get(f"/review/{first['id']}/episodes", params={"anilist": 1})

    assert answer.status_code == 503
    # It only looked, so nothing could have changed: the page says what to do instead.
    assert answer.json()["detail"] == "Kura couldn't reach the service (no internet)."


def test_a_file_that_holds_several_takes_the_run_of_them_ticked(
    client: TestClient, bebop: list[int], conn: sqlite3.Connection
):
    specials = {"anilistId": 1, "kind": "special", "episode": 2, "last": 3}
    episodes = {"anilistId": 1, "kind": "episode", "season": 1, "episode": 5, "last": 6}

    client.post(f"/review/{bebop[1]}", json=specials)
    client.post(f"/review/{bebop[2]}", json=episodes)

    assert _spot(conn, bebop[1]) == (0, 2, 3, None, 1)
    assert _spot(conn, bebop[2]) == (1, 5, 6, None, 1)


def test_one_part_of_a_special_takes_the_next_file_as_its_other_part(
    client: TestClient, waiting: FakeWeb, paths: DataPaths, conn: sqlite3.Connection
):
    credentials.save(paths, "tmdb", "a-test-key")
    waiting.answers[f"POST {ANILIST}"] = _entry_or_search
    [first, second, *_] = client.get("/review").json()
    choice = {"anilistId": 1, "kind": "special", "episode": 2, "part": 1, "other": second["id"]}

    answer = client.post(f"/review/{first['id']}", json=choice).json()

    assert answer["placed"] == 2
    assert _spot(conn, first["id"]) == (0, 2, None, 1, 1)
    assert _spot(conn, second["id"]) == (0, 2, None, 2, 1)
    assert titles.pieces(conn) == {first["id"]: 1, second["id"]: 2}  # pieces, never copies
    assert len(client.get("/review").json()) == 2
    at = _picked(client, second["id"], "special")["at"]
    assert at == {"season": 0, "episode": 2, "last": None, "part": 2}  # as the owner said


def test_the_second_part_takes_the_next_file_as_the_first(
    client: TestClient, waiting: FakeWeb, paths: DataPaths, conn: sqlite3.Connection
):
    credentials.save(paths, "tmdb", "a-test-key")
    waiting.answers[f"POST {ANILIST}"] = _entry_or_search
    [first, second, *_] = client.get("/review").json()
    choice = {"anilistId": 1, "kind": "special", "episode": 2, "part": 2, "other": second["id"]}

    client.post(f"/review/{first['id']}", json=choice)

    assert (_spot(conn, first["id"])[3], _spot(conn, second["id"])[3]) == (2, 1)


def test_a_new_choice_forgets_the_part_said_before(
    client: TestClient, bebop: list[int], conn: sqlite3.Connection
):
    special = {"anilistId": 1, "kind": "special", "episode": 2}
    client.post(f"/review/{bebop[1]}", json={**special, "part": 2})
    said = _spot(conn, bebop[1])

    client.post(f"/review/{bebop[1]}", json=special)

    assert (said, _spot(conn, bebop[1])) == ((0, 2, None, 2, 1), (0, 2, None, None, 1))


def test_an_extra_is_none_of_the_specials_listed(
    client: TestClient,
    bebop: list[int],
    paths: DataPaths,
    conn: sqlite3.Connection,
    root: Path,
):
    library(conn, root, ["Cowboy Bebop/Cowboy Bebop - S00E02.mkv"])
    identify(paths, conn, internet())
    [named] = [row[0] for row in conn.execute("SELECT id FROM files WHERE path LIKE '%S00E02%'")]
    by_name = _spot(conn, named)

    client.post(f"/review/{named}", json={"anilistId": 1, "kind": "special", "extra": True})

    assert by_name[:2] == (0, 2)  # its name says a special's number
    assert _spot(conn, named) == (0, None, None, None, 1)  # the owner's word counts
    found = _picked(client, named, "special")
    assert (found["at"], found["sits"]) == (None, True)  # in the show, at none of its list


def test_a_video_placed_as_a_special_is_asked_about_as_one(client: TestClient, bebop: list[int]):
    client.post(f"/review/{bebop[1]}", json={"anilistId": 1, "kind": "special", "episode": 2})

    [special] = client.get("/review", params={"file": bebop[1]}).json()
    [episode] = client.get("/review", params={"file": bebop[0]}).json()

    assert (special["kind"], episode["kind"]) == ("special", "episode")


def test_the_list_ticks_where_the_choice_then_puts_the_file(
    client: TestClient, waiting: FakeWeb, paths: DataPaths, conn: sqlite3.Connection
):
    credentials.save(paths, "tmdb", "a-test-key")
    [first, *_] = client.get("/review").json()
    choice = {"anilistId": 813, "kind": "episode", "also": first["alike"]}  # Dragon Ball Z

    found = _picked(client, first["id"], "episode", anilist=813, alike=True)
    client.post(f"/review/{first['id']}", json=choice)
    at = cast("dict[str, object]", found["at"])

    assert (at["season"], at["episode"], at["last"]) == _spot(conn, first["id"])[:3] == (1, 3, None)


def test_the_list_reads_a_file_with_the_files_like_it(
    client: TestClient, web: FakeWeb, paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # The release leaves out TMDB's eighteenth: a file with no title of its own goes as the ones
    # around it do, as the choice made for them all would put it.
    credentials.save(paths, "tmdb", "a-test-key")
    titles_ = (
        (19, " - The Ghost of Maidens Peak"),
        (20, ""),
        (21, " - Abra and the Psychic Showdown"),
    )
    library(conn, root, [f"PKMN/PKMN - S01E{number}{title}.mkv" for number, title in titles_])
    identify(paths, conn, internet())
    web.answers.update(internet().answers)
    [_, bare, _] = client.get("/review").json()
    assert len(bare["alike"]) == 2

    def at(found: dict[str, object]) -> tuple[object, object]:
        spot = cast("dict[str, object]", found["at"])
        return spot["season"], spot["episode"]

    alone = _picked(client, bare["id"], "episode", anilist=527)
    together = _picked(client, bare["id"], "episode", anilist=527, alike=True)

    assert (at(alone), at(together)) == ((1, 20), (1, 21))


def test_a_show_only_tmdb_knows_lists_its_episodes_by_tmdbs_number(
    client: TestClient, waiting: FakeWeb, paths: DataPaths
):
    credentials.save(paths, "tmdb", "a-test-key")
    [first, *_] = client.get("/review").json()

    found = client.get(f"/review/{first['id']}/episodes", params={"tmdb": 30991}).json()
    neither = client.get(f"/review/{first['id']}/episodes")

    assert len(found["episodes"]) == 29  # Cowboy Bebop, as TMDB lists it
    assert neither.status_code == 422  # which show is it?
