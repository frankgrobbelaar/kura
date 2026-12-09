"""The links the owner keeps with a title: saved in their order, shown in its About, and in the
export."""

import csv
import io
import sqlite3
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kura.config import DataPaths
from kura.export import export_data
from tests.shelf import library


@pytest.fixture
def shelf(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """A made-up show the library has an episode of."""
    library(conn, tmp_path / "Anime", ["Starfall Academy (2018)/Season 01/S01E01.mkv"])
    with conn:
        conn.execute(
            """INSERT INTO titles (id, kind, name, tmdb_type, tmdb_id, anilist_id)
               VALUES (1, 'series', 'Starfall Academy', 'tv', 4101, 9101)"""
        )
        conn.execute("UPDATE files SET title_id = 1, season = 1, episode = 1")


MAL = {"name": "MyAnimeList", "url": "https://myanimelist.net/anime/0/Starfall_Academy"}
WIKI = {"name": "", "url": "en.wikipedia.org/wiki/Starfall_Academy"}


def test_links_are_kept_in_order_and_shown_in_the_titles_about(client: TestClient, shelf: None):
    saved = client.put("/titles/1/links", json={"links": [MAL, WIKI, {"name": "", "url": " "}]})

    assert saved.status_code == 200
    expected = [
        {
            "name": "MyAnimeList",
            "url": "https://myanimelist.net/anime/0/Starfall_Academy",
            "site": "myanimelist.net",
        },
        {
            "name": "",
            "url": "https://en.wikipedia.org/wiki/Starfall_Academy",
            "site": "en.wikipedia.org",
        },
    ]
    assert saved.json() == expected  # the empty row is dropped
    assert client.get("/titles/1").json()["about"]["links"] == expected
    # A franchise's page shows its lead's About, links and all.
    assert client.get("/titles/1/about").json()["links"] == expected

    client.put("/titles/1/links", json={"links": [WIKI]})
    assert [link["site"] for link in client.get("/titles/1").json()["about"]["links"]] == [
        "en.wikipedia.org"
    ]


def test_a_link_that_isnt_a_web_address_changes_nothing_and_says_why(
    client: TestClient, shelf: None
):
    client.put("/titles/1/links", json={"links": [MAL]})

    refused = client.put(
        "/titles/1/links", json={"links": [WIKI, {"name": "Fan forum", "url": "starfall fans"}]}
    )

    assert refused.status_code == 422
    assert "“starfall fans” isn't a web address" in refused.json()["detail"]
    assert [link["name"] for link in client.get("/titles/1").json()["about"]["links"]] == [
        "MyAnimeList"
    ]


def test_a_title_keeps_twenty_links_at_most(client: TestClient, shelf: None):
    many = [{"name": f"Page {n}", "url": f"example.com/{n}"} for n in range(21)]

    refused = client.put("/titles/1/links", json={"links": many})

    assert refused.status_code == 422
    assert refused.json()["detail"] == "A title keeps 20 links at most."


def test_there_are_no_links_for_a_title_kura_hasnt_got(client: TestClient, shelf: None):
    assert client.put("/titles/9/links", json={"links": [MAL]}).status_code == 404


def test_the_export_lists_every_link(
    client: TestClient, paths: DataPaths, shelf: None, tmp_path: Path
):
    client.put("/titles/1/links", json={"links": [MAL, WIKI]})

    exported = export_data(paths, tmp_path / "out")

    assert exported is not None
    with zipfile.ZipFile(exported) as zipped:
        rows = list(csv.DictReader(io.StringIO(zipped.read("links.csv").decode("utf-8-sig"))))
    assert [(row["title"], row["name"], row["address"]) for row in rows] == [
        ("Starfall Academy", "MyAnimeList", "https://myanimelist.net/anime/0/Starfall_Academy"),
        ("Starfall Academy", "", "https://en.wikipedia.org/wiki/Starfall_Academy"),
    ]
