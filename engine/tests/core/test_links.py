"""The links the owner keeps with a title: web addresses only, as typed or with https:// put in
front, each named as the owner names it or by its site."""

import pytest

from kura.core.links import (
    LONGEST_NAME,
    MOST,
    Link,
    LinkError,
    kept_links,
    link_of,
    site,
    web_address,
)


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        (
            "https://en.wikipedia.org/wiki/Starfall_Academy",
            "https://en.wikipedia.org/wiki/Starfall_Academy",
        ),
        ("http://example.com/page", "http://example.com/page"),
        (
            "myanimelist.net/anime/0/Starfall_Academy",
            "https://myanimelist.net/anime/0/Starfall_Academy",
        ),
        ("  www.example.org  ", "https://www.example.org"),
        ("example.com:8443/starfall", "https://example.com:8443/starfall"),
        ("HTTPS://Example.com/Starfall", "HTTPS://Example.com/Starfall"),
    ],
)
def test_a_web_address_is_kept_as_typed_with_https_put_in_front_when_it_has_none(
    typed: str, kept: str
):
    assert web_address(typed) == kept


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "   ",
        "starfall academy fans",
        "javascript:alert(1)",
        "file:///C:/Anime/starfall.mkv",
        "mailto:someone@example.com",
        "ftp://example.com/files",
        "ms-settings:display",
        "https://",
        "https://localhost/starfall",
        "https://example.com:99999/starfall",
        "https://example.com/" + "a" * 2100,
        "example.com/" + "a" * 1990,  # too long once https:// goes in front
    ],
)
def test_anything_but_a_web_address_is_refused(typed: str):
    assert web_address(typed) is None


def test_a_link_keeps_its_name_tidied_and_its_address():
    assert link_of("  Fan   wiki ", "fandom.example.com/starfall") == Link(
        "Fan wiki", "https://fandom.example.com/starfall"
    )
    assert link_of("", "https://www.imdb.com/title/tt0000000/") == Link(
        "", "https://www.imdb.com/title/tt0000000/"
    )
    assert len(link_of("x" * 200, "example.com").name) == LONGEST_NAME


def test_a_link_that_isnt_one_says_why():
    with pytest.raises(LinkError, match="“starfall academy fans” isn't a web address"):
        link_of("Fan forum", "starfall academy fans")
    with pytest.raises(LinkError, match="Give “Trailer” its web address"):
        link_of("Trailer", "  ")


def test_a_links_site_names_it_when_it_has_no_name():
    assert site("https://www.imdb.com/title/tt0000000/") == "imdb.com"
    assert site("https://myanimelist.net/anime/0/Starfall_Academy") == "myanimelist.net"


def test_a_list_of_links_drops_empty_rows_and_an_address_given_twice():
    kept = kept_links(
        [
            ("MyAnimeList", "myanimelist.net/anime/0/Starfall_Academy"),
            ("", ""),
            ("Again", "https://myanimelist.net/anime/0/Starfall_Academy"),
            ("", "en.wikipedia.org/wiki/Starfall_Academy"),
        ]
    )

    assert kept == [
        Link("MyAnimeList", "https://myanimelist.net/anime/0/Starfall_Academy"),
        Link("", "https://en.wikipedia.org/wiki/Starfall_Academy"),
    ]


def test_a_title_keeps_so_many_links_at_most():
    assert len(kept_links([("", f"example.com/{n}") for n in range(MOST)])) == MOST
    with pytest.raises(LinkError, match=f"A title keeps {MOST} links at most"):
        kept_links([("", f"example.com/{n}") for n in range(MOST + 1)])
