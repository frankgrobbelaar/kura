"""One episode in several files: which piece of it each file is.

A release cuts a long special in two or three files ("The Legend of Thunder - Part 1", "… CD2",
"S00E12b"). They're no copies of each other, though each is the same episode.
"""

import re
from collections.abc import Mapping

from kura.core.scene import as_words, read_scene, without_copy_marker

_IN_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_IN_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}
_LAST = re.compile(
    r"[\s._,-]*[(\[]?(?<![^\W_])(?:"
    rf"(?:cd|dis[ck]|dvd|part|pt)[\s._-]*(?P<part>\d{{1,2}}|{'|'.join(_IN_WORDS)}|iv|vi?|i{{1,3}})"
    r"(?:\s*of\s*[a-z0-9]{1,5})?|(?P<of>\d{1,2})\s*of\s*\d{1,2})[)\]]?\s*$",
    re.IGNORECASE,
)
_COUNTED = re.compile(r"[\s._-]*\((?P<number>\d{1,2})\)\s*$")
# A letter after an episode's or a special's number: "OVA 01b - …", "[Group] Pokemon - 05a".
_LETTERED = re.compile(
    r"(?:\s[-–]\s*|\b(?:ova|oad|ona|sp|special|episode|ep)[\s._-]*)\d{1,4}(?P<letter>[a-c])"
    r"(?![a-z0-9])",
    re.IGNORECASE,
)


def last_piece(name: str, *, counted: bool = False) -> tuple[str, int] | None:
    """A name without the piece it ends with, and which piece that is: "The Legend of Thunder -
    Part 2", "… pt2", "… CD2" and "… (2 of 3)" are the second of "The Legend of Thunder". With
    `counted` a bare "(2)" is one too, which says a file is a copy as often. None without one."""
    if found := _LAST.search(name):
        said = (found["part"] or found["of"]).casefold()
        number = _IN_WORDS.get(said) or _IN_ROMAN.get(said) or int(said)
        return name[: found.start()], number
    if counted and (found := _COUNTED.search(name)):
        return name[: found.start()], int(found["number"])
    return None


def piece_of(stem: str) -> int | None:
    """Which piece of its episode a file's name (without its extension) says it is, by the end of
    the episode's own title (`last_piece`) or a letter after its number ("S00E05b")."""
    stem = without_copy_marker(stem)[0]
    name = as_words(stem)
    if scene := read_scene(stem):
        if scene.piece:
            return scene.piece
        name = scene.episode_title if scene.coded else scene.title
    if name and (found := last_piece(name)):
        return found[1]
    lettered = _LETTERED.search(stem)
    return " abc".index(lettered["letter"].casefold()) if lettered else None


def pieces_of[T](
    names: Mapping[T, str], title: str | None = None, *, special: bool = False
) -> dict[T, int]:
    """Which piece each of one episode's files is, by their names (without their extensions), when
    they hold it together. Empty when they're copies of it, as far as their names say.

    One numbered past the first isn't the whole of an episode whose own `title` has no such part;
    where nothing gives its title, two numbers have to tell. A special's files all named with a
    number in brackets, from "(1)" on, are its pieces too: an episode's are its copies."""
    own = last_piece(title, counted=True) if title else None
    said = {
        file: piece
        for file, name in names.items()
        if (piece := piece_of(name)) is not None and (own is None or piece != own[1])
    }
    numbers = set(said.values())
    if len(numbers) > 1 or (title and len(names) > 1 and numbers and max(numbers) > 1):
        return said
    if special and own is None:
        counted = {
            file: int(found["number"])
            for file, name in names.items()
            if (found := _COUNTED.search(name))
        }
        numbers = set(counted.values())
        from_one = numbers == set(range(1, len(numbers) + 1))
        if len(numbers) > 1 and from_one and len(counted) == len(names):
            return counted
    return {}
