"""data/pipeline.yaml, read and written fast. A pipeline holds tens of thousands of postings, and ruamel's round trip
takes many seconds to read or write one: so each entry's text is kept as it was read, an entry the user commented on is
read through ruamel (which keeps the comments), the rest by a small reader for the plain lines a scan writes, and a write
writes again only the entries that changed. A file in any other form falls back to ruamel's round trip, whole."""

import io
import json
import re
from dataclasses import dataclass
from datetime import date, datetime

from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.tokens import CommentToken

_LINE = re.compile(r"(- |  )([A-Za-z_][A-Za-z0-9_]*): (.*)")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_NOT_A_STRING = {"true", "false", "null", "~", "yes", "no", "on", "off", "y", "n", ".nan", ".inf", "-.inf", "+.inf", "=", "<<"}
_NUMBER_LIKE = re.compile(r"[-+]?(?:0[xob])?[0-9a-fA-F_.,:]*[0-9][0-9a-fA-F_.,:eE+-]*")
_INDICATORS = set("-?:,[]{}#&*!|>'\"%@`\\ ")
_DOUBLE_QUOTED = re.compile(r'"(?:[^"\\]|\\["\\/bfnrt]|\\u(?![dD][89a-fA-F])[0-9a-fA-F]{4})*"')


def _plain(text: str) -> bool:
    """Whether a string can be written without quotes and reads back as the same string: kept to what is surely so."""
    return (bool(text) and text.isprintable() and text[0] not in _INDICATORS and text[-1] not in " :"
            and ": " not in text and " #" not in text and text.lower() not in _NOT_A_STRING and not text.startswith("<<")
            and not _NUMBER_LIKE.fullmatch(text))


def _read_value(text: str):
    """A value as the plain lines a scan writes hold it; raises ValueError for any other."""
    if text.startswith("'"):
        inner = text[1:-1]
        if len(text) < 2 or not text.endswith("'") or "'" in inner.replace("''", "") or not inner.isprintable():
            raise ValueError(text)
        return inner.replace("''", "'")
    if text.startswith('"'):
        if not _DOUBLE_QUOTED.fullmatch(text) or not text.isprintable():
            raise ValueError(text)
        return json.loads(text)
    if _DATE.fullmatch(text):
        return date.fromisoformat(text)
    if not _plain(text):
        raise ValueError(text)
    return text


def _write_value(value) -> str | None:
    """A value as a plain line holds it, the way ruamel writes it; None for one only ruamel writes."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    if not isinstance(value, str) or not value.isprintable():
        return None
    if _plain(value):
        return value
    if "'" in value and '"' not in value and "\\" not in value:
        return f'"{value}"'
    return "'" + value.replace("'", "''") + "'"


_ANCHOR = re.compile(r"&([A-Za-z0-9_-]+) (.+)")
_ALIAS = re.compile(r"\*([A-Za-z0-9_-]+)")


def _read_entry(lines: list[str], anchors: dict) -> tuple[CommentedMap, bool]:
    """An entry written as plain `key: value` lines, and whether it used an anchor or alias (`&id001`, `*id001`: earlier scans
    wrote one closing day so); raises ValueError for any other."""
    entry, aliased = CommentedMap(), False
    for i, line in enumerate(lines):
        found = _LINE.fullmatch(line)
        if not found or (found[1] == "- ") != (i == 0) or found[2].lower() in _NOT_A_STRING or found[2] in entry:
            raise ValueError(line)
        value = found[3]
        if anchor := _ANCHOR.fullmatch(value):
            entry[found[2]] = anchors[anchor[1]] = _read_value(anchor[2])
        elif alias := _ALIAS.fullmatch(value):
            if alias[1] not in anchors:
                raise ValueError(line)
            entry[found[2]] = anchors[alias[1]]
        else:
            entry[found[2]] = _read_value(value)
            continue
        aliased = True
    return entry, aliased


def _snapshot(entry):
    if not isinstance(entry, dict):
        return None
    return tuple((k, v if isinstance(v, (str, int, float, date, type(None))) else id(v)) for k, v in entry.items())


def has_comment(node) -> bool:
    """Whether ruamel holds a comment (not only blank lines) on the node or anything in it."""
    ca = getattr(node, "ca", None)
    if ca is not None and any("#" in t.value for t in _tokens([ca.comment, ca.end, list(ca.items.values())])):
        return True
    children = node.values() if isinstance(node, dict) else node if isinstance(node, list) else []
    return any(has_comment(child) for child in children)


@dataclass
class _Chunk:
    text: str  # as read: the blank and comment lines right above the entry included
    entry: object
    snapshot: object  # the entry as read, to tell whether it changed
    commented: bool  # a comment is in it, or right above it
    seq: CommentedSeq | None = None  # read through ruamel: the one-entry list that holds its comments
    unaliased: bool = False  # its text had an anchor or alias, written out (see unalias): the file is written again


class NotPlain(Exception):
    """The file isn't a list of entries one after another at the start of a line: read it through ruamel, whole."""


class Pipeline:
    """The pipeline's entries (`entries`, changed in place), written back with `text()`."""

    def __init__(self, entries: list, chunks: list[_Chunk], tail: str, newline: str, whole: CommentedSeq | None = None):
        self.entries = entries
        self._chunks = {id(c.entry): c for c in chunks}
        self._tail, self._newline, self._whole = tail, newline, whole
        # An entry read with an anchor or alias (`&id001`, `*id001`) is written out in full on the next write, which is due now.
        self.aliased = any((c.snapshot is None and c.seq is None and isinstance(c.entry, dict)) or c.unaliased for c in chunks)

    @classmethod
    def read(cls, text: str) -> "Pipeline":
        """The file's text read fast; raises NotPlain for a file not in the form it reads (ruamel says what is wrong)."""
        newline = "\r\n" if "\r\n" in text[:text.find("\n") + 1] else "\n" if "\n" in text else None
        groups, waiting = split_entries(text)
        anchors: dict = {}
        chunks = [_chunk(above, own, anchors) for above, own in groups]
        return cls([c.entry for c in chunks], chunks, "".join(waiting), newline or "")

    @classmethod
    def whole(cls, entries: CommentedSeq, newline: str = "") -> "Pipeline":
        """A pipeline read through ruamel's round trip, whole, and written the same way, with the file's `newline`."""
        return cls(entries, [], "", newline, whole=entries)

    def commented(self, entry) -> bool:
        """Whether the user wrote a comment in the entry, right above it, or after it on its line."""
        if self._whole is None:
            chunk = self._chunks.get(id(entry))
            return bool(chunk and chunk.entry is entry and chunk.commented)
        i = next((n for n, e in enumerate(self._whole) if e is entry), None)
        if i is None:
            return False
        # ruamel hangs a comment line above an entry on the one before it (its last key), or on the list for the first.
        before = self._whole[i - 1] if i else None
        above = _tokens(self._whole.ca.comment) if i == 0 else _tokens(before.ca.items.get(list(before)[-1])) \
            if isinstance(before, CommentedMap) and before else []
        lines = "".join(t.value for t in above).split("\n")[0 if i == 0 else 1:]
        return any(line.lstrip().startswith("#") for line in lines) or i in self._whole.ca.items or has_comment(entry)

    def text(self, newline: str) -> str:
        """The file's text now; `newline` for a file that had no line yet."""
        if self._whole is not None:
            return _dump(self._whole).replace("\n", self._newline or newline)
        newline = self._newline or newline
        out = []
        for entry in self.entries:
            chunk = self._chunks.get(id(entry))
            if chunk is None or chunk.entry is not entry:
                out.append(_write(entry, newline))
            elif _snapshot(entry) == chunk.snapshot:
                out.append(chunk.text)
            elif chunk.seq is not None:
                out.append(_dump(chunk.seq).replace("\n", newline))
            else:
                out.append(_write(entry, newline))
        out.append(self._tail)
        return "".join(piece if piece.endswith("\n") or i == len(out) - 1 else piece + newline for i, piece in enumerate(out))


def _tokens(item) -> list[CommentToken]:
    if isinstance(item, CommentToken):
        return [item]
    if isinstance(item, (list, tuple)):
        return [t for sub in item for t in _tokens(sub)]
    return []


def split_entries(text: str) -> tuple[list[tuple[list[str], list[str]]], list[str]]:
    """A YAML list's text, one entry after another at the start of a line: each entry as (the blank and comment lines right
    above it, its own lines, with the comment lines indented under it), and the lines after the last. Raises NotPlain for
    a file in another form."""
    lines = text.split("\n")
    lines = [line + "\n" for line in lines[:-1]] + ([lines[-1]] if lines[-1] else [])
    groups: list[tuple[list[str], list[str]]] = []
    waiting: list[str] = []
    for line in lines:
        bare = line.rstrip("\r\n")
        if not bare.strip() or bare.lstrip().startswith("#"):
            waiting.append(line)
        elif bare == "-" or bare.startswith("- "):
            waiting = _give_back(groups, waiting)
            groups.append((waiting, [line]))
            waiting = []
        elif not groups or not bare.startswith(" "):
            raise NotPlain(bare)
        else:
            groups[-1][1].extend(waiting + [line])
            waiting = []
    return groups, _give_back(groups, waiting)


def _give_back(groups: list, waiting: list[str]) -> list[str]:
    """Give the comment lines indented under an entry, right after it, to that entry; returns the rest of `waiting`, the
    lines above the next one."""
    if not groups:
        return waiting
    under = 0
    while under < len(waiting) and waiting[under][:1] in (" ", "\t") and waiting[under].lstrip().startswith("#"):
        under += 1
    groups[-1][1].extend(waiting[:under])
    return waiting[under:]


# An entry's own field: `- key:` or `  key:` at the start of a line, not a line of a user's block of text.
_ALIASED_LINE = re.compile(r"^((?:- |  )([\w-]+):[ \t]+)([&*])([A-Za-z0-9_-]+)(?:[ \t]+([^\r\n]*?))?([ \t]*\r?)$", re.M)
SCAN_KEYS = frozenset({"url", "company", "role", "location", "found", "filter", "reason", "via", "careers_page", "asked_in", "closed"})  # scan.SCAN_FIELDS


def unalias(text: str, anchors: dict | None = None) -> tuple[str, bool]:
    """The text with each `key: *id001` of a field a scan writes (SCAN_KEYS) written with the value its anchor gave, as
    plain lines hold it (earlier scans wrote one closing day so, and ruamel can't read an alias apart from its anchor),
    and each such field's `key: &id001 value` written `key: value` unless an alias anywhere else still names it; and
    whether any was. Every anchor's value is noted in `anchors`, which carries them from one entry's text to the next."""
    anchors = {} if anchors is None else anchors
    ours = {m.start(4) for m in _ALIASED_LINE.finditer(text) if m[2] in SCAN_KEYS and m[3] == "*"}
    still_named = {m[1] for m in re.finditer(r"\*([A-Za-z0-9_-]+)", text) if m.start(1) not in ours}
    changed = False

    def one(m: re.Match) -> str:
        nonlocal changed
        prefix, key, mark, name, value, end = m.groups()
        if mark == "&" and value:
            anchors[name] = value
            if key in SCAN_KEYS and name not in still_named:
                changed = True
                return f"{prefix}{value}{end}"
        elif mark == "*" and not value and key in SCAN_KEYS and name in anchors:
            changed = True
            return f"{prefix}{anchors[name]}{end}"
        return m[0]

    return _ALIASED_LINE.sub(one, text), changed


def _chunk(above: list[str], own: list[str], anchors: dict) -> _Chunk:
    text = "".join(above + own)
    if not any(line.lstrip().startswith("#") for line in above):
        try:
            entry, aliased = _read_entry([line.rstrip("\r\n") for line in own], anchors)
            # One with an anchor or alias is written again in full: the entry the alias names may be dropped.
            return _Chunk(text, entry, None if aliased else _snapshot(entry), False)
        except ValueError:
            pass
    text, aliased = unalias(text, {k: _write_value(v) for k, v in anchors.items() if _write_value(v) is not None})
    try:
        seq = YAML().load(text.replace("\r\n", "\n"))  # ruamel keeps a comment's line ending: it is written with the file's
    except (YAMLError, ValueError) as e:
        raise NotPlain(str(e)) from e
    if not isinstance(seq, list) or len(seq) != 1:
        raise NotPlain(text)
    return _Chunk(text, seq[0], _snapshot(seq[0]), has_comment(seq), seq, aliased)


def _write(entry, newline: str) -> str:
    """An entry the scan added or changed, as plain lines when it can be."""
    if isinstance(entry, dict) and entry and not has_comment(entry):
        values = [(k, _write_value(v)) for k, v in entry.items()]
        if all(isinstance(k, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) and k.lower() not in _NOT_A_STRING and v is not None
               for k, v in values):
            return "".join(f"{'- ' if i == 0 else '  '}{k}: {v}{newline}" for i, (k, v) in enumerate(values))
    seq = CommentedSeq([entry])
    return _dump(seq).replace("\n", newline)


def _dump(data) -> str:
    out, yaml = io.StringIO(), YAML()
    yaml.width = 1 << 30  # as write_yaml: never fold a long value onto the next line
    yaml.dump(data, out)
    return out.getvalue()
