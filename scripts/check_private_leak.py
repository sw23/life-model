#!/usr/bin/env python3
# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Fail when a file about to be committed contains a distinctive value from the private directory.

Real household files live in the git-ignored ``my-models/``. This check collects distinctive
tokens from every file there and reports where any of them appears in the files it checks:

* the files named on the command line, read from disk (how pre-commit calls it),
* with no files, the staged files, read from the index,
* with ``--all-tracked``, every tracked file, read from disk.

From a linked worktree it reads the main worktree's ``my-models/`` as well as any of its own.

It never prints a private token: a finding names the file, line and column and a short id (a
keyed hash, random per run, that tells findings apart without revealing the value). It exits 0
with a one-line note when no private directory exists (CI, other machines), 1 when it
finds something and 2 on a usage error, and it writes nothing.

Token rules
-----------
Strings come from the values in each private file (never from YAML/JSON keys):

* ``key: value`` and ``key = value`` lines (comments stripped, flow lists split), YAML list items,
  quoted strings, runs of two or more capitalized words, email addresses, JSON string values, CSV
  cells, notebook cell sources and text outputs, and the names of the directories and files
  themselves (without the extension; ``.git``, ``__pycache__`` and OS index files are skipped).
* A value is compared as its sequence of letter/digit words, case-insensitively, so
  ``Smith-Jones``, ``smith jones`` and ``SMITH_JONES`` match each other.
* A whole value (one to six words, at least four letters and digits in all, at least one letter)
  is a token when it is distinctive: it has an uppercase letter, a space between words, both
  letters and digits, or an ``@``.
* Each word of a value is also a token when it has at least four characters and a letter and is
  capitalized or mixes letters and digits; in file names and the values of ``id``, ``*_id``,
  ``name``, ``*_name`` and ``owner`` keys, lowercase words of four or more letters count too.
* Plain lowercase words outside those identifiers, words shorter than four characters and
  ``true``/``false``/``none``/``null``/``yes``/``nan``/``inf`` are never tokens.

Numbers come from the whole text of each private file. A number (``$`` and thousands separators
ignored, trailing fractional zeros dropped) is a token when it has at least four significant
digits (``--min-digits``) once leading zeros and, for whole numbers, trailing zeros are dropped,
and it is not a year (a whole number from 1900 to 2199). So ``98,765.43``, ``12,540`` and ``4821``
are tokens; ``52000``, ``1,000,000``, ``7.25`` and ``2025`` are not. A number glued to letters
(``401k``, ``v1.2``) is not a number. Matching compares the canonical form, so ``$98,765.43``
matches ``98765.430``.

A token is treated as common, and not reported in a file, when it occurs in at least
``--common-min-files`` (default 3) tracked files at HEAD other than that file. This keeps ordinary
words and the repo's own vocabulary quiet without a word list. Its limit: a private value that is
also an ordinary word in this repo (a surname like ``Bond``, an employer like ``Target``) is not
reported, and neither is one that has already leaked into that many other committed files.
Under ``--all-tracked`` an ordinary word that occurs in only a few tracked files can be reported.

Only newly added values are reported, except under ``--all-tracked``: a token that the version of the
same file at HEAD already contains is skipped, so a word that happens to match does not block every
later change to that file. A file that was moved or renamed counts as new. So a private value that was
committed anyway is not reported again; ``--all-tracked`` finds it.

A token can also be declared not private by listing the value in ``.leak-check-allow`` inside the
private directory (one value per line, ``#`` comments); that file stays private with the rest.

Blind spots: binary files (PDF statements, spreadsheets) give only their file names; values of
three or fewer letters; numbers with fewer than four significant digits or reformatted
(``98.8k``, rounded, spelled out); a value split across lines; lowercase single words outside
identifiers; content transformed in any way (encoded, hashed, translated). Files over 10 MB are
skipped on both sides. Commit messages are not checked.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

PRIVATE_DIR_NAME = "my-models"
ALLOW_FILE = ".leak-check-allow"
MAX_BYTES = 10 * 1024 * 1024
MIN_CHARS = 4
MAX_PHRASE_WORDS = 6
MAX_VALUE_CHARS = 200
DEFAULT_MIN_DIGITS = 4
DEFAULT_COMMON_MIN_FILES = 3
STOP_WORDS = frozenset({"true", "false", "none", "null", "yes", "nan", "inf"})
SKIP_DIRS = frozenset({".git", "__pycache__"})
SKIP_FILES = frozenset({".DS_Store", "Thumbs.db", "desktop.ini"})

WORD_RE = re.compile(r"[^\W_]+")
NUMBER_RE = re.compile(r"(?<![\w.])\$?(\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\w]|[.,]\d)|\d+(?:\.\d+)?(?![\w]|\.\d))")
KV_RE = re.compile(r"""^\s*(?:-\s+)?["']?([A-Za-z_][\w .-]{0,40}?)["']?\s*(?::\s+|\s*=\s*)(.+?)\s*$""")
LIST_RE = re.compile(r"^\s*-\s+(.+?)\s*$")
QUOTED_RE = re.compile(r""""([^"\n]{1,200})"|(?<!\w)'([^'\n]{1,200})'(?!\w)""")
CAPS_RE = re.compile(r"\b[A-Z][^\W_]*(?:[ \t]+[A-Z][^\W_]*)+")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ID_KEY_RE = re.compile(r"(?:^|_)(?:id|name|owner)$", re.IGNORECASE)
ESCAPE_RE = re.compile(r"\\[ntr]")


# ------------------------------------------------------------------------------------------------
# Token rules
# ------------------------------------------------------------------------------------------------


def canonical_number(text: str) -> str:
    """``$184,302.170`` -> ``184302.17``: no sign, ``$``, separators or trailing fractional zeros."""
    digits = text.lstrip("$").replace(",", "")
    whole, _, fraction = digits.partition(".")
    whole = whole.lstrip("0") or "0"
    fraction = fraction.rstrip("0")
    return whole + ("." + fraction if fraction else "")


def number_token(text: str, min_digits: int = DEFAULT_MIN_DIGITS) -> str | None:
    """The canonical form of a distinctive number, or None for a round number, a year or a short one."""
    canon = canonical_number(text)
    if "." in canon:
        significant = canon.replace(".", "").lstrip("0")
    else:
        if 1900 <= int(canon) <= 2199:
            return None
        significant = canon.strip("0")
    return canon if len(significant) >= min_digits else None


def _is_mixed(text: str) -> bool:
    return any(c.isalpha() for c in text) and any(c.isdigit() for c in text)


def string_tokens(value: str, *, identifier: bool = False) -> set[tuple[str, tuple[str, ...]]]:
    """The string tokens of one value: the whole value if distinctive, and its distinctive words."""
    value = " ".join(value.split())
    words = WORD_RE.findall(value)
    if not words or not any(c.isalpha() for c in value):
        return set()
    tokens = set()
    key = tuple(w.casefold() for w in words)
    distinctive = " " in value or value != value.lower() or _is_mixed(value) or "@" in value
    if (
        distinctive
        and len(words) <= MAX_PHRASE_WORDS
        and sum(map(len, words)) >= MIN_CHARS
        and not (len(key) == 1 and key[0] in STOP_WORDS)
    ):
        tokens.add(("s", key))
    for word in words:
        folded = word.casefold()
        if len(word) < MIN_CHARS or folded in STOP_WORDS or not any(c.isalpha() for c in word):
            continue
        if word != word.lower() or _is_mixed(word) or (identifier and " " not in value):
            tokens.add(("s", (folded,)))
    return tokens


def _strip_comment(value: str) -> str:
    if value[:1] in "\"'":
        quote = value[0]
        end = value.find(quote, 1)
        return value[1:end] if end > 0 else value[1:]
    return re.split(r"\s#", value, maxsplit=1)[0].rstrip(" ,;")


def _scalar_values(value: str) -> list[str]:
    value = _strip_comment(value.strip())
    if value[:1] in "[{":
        items = []
        for item in value.strip("[]{} ").split(","):
            item = item.split(": ", 1)[-1].strip()
            if item:
                items.append(_strip_comment(item))
        return items
    if value[:1] in "|>&*!":
        return []
    return [value]


def line_values(text: str) -> list[str]:
    """Values a text holds: key-value and list-item values, quoted strings, capitalized phrases, emails."""
    values: list[str] = []
    for line in text.splitlines():
        line = line[:2000]
        kv = KV_RE.match(line)
        item = None if kv else LIST_RE.match(line)
        if kv:
            values.extend(_scalar_values(kv.group(2)))
        elif item:
            values.extend(_scalar_values(item.group(1)))
        values.extend(a or b for a, b in QUOTED_RE.findall(line))
        values.extend(CAPS_RE.findall(line))
        values.extend(EMAIL_RE.findall(line))
    return [v for v in values if v and len(v) <= MAX_VALUE_CHARS]


def id_values(text: str) -> list[str]:
    """Values of ``id``/``name``/``owner`` keys, whose lowercase words count as tokens."""
    values = []
    for line in text.splitlines():
        kv = KV_RE.match(line[:2000])
        if kv and ID_KEY_RE.search(kv.group(1).strip()):
            values.extend(_scalar_values(kv.group(2)))
    return values


def _json_values(obj, out: list[tuple[str, bool]], key: str = "") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            _json_values(v, out, str(k))
    elif isinstance(obj, list):
        for v in obj:
            _json_values(v, out, key)
    elif isinstance(obj, str):
        out.append((obj, bool(ID_KEY_RE.search(key))))


def _notebook_text(nb: dict) -> str:
    parts = []
    for cell in nb.get("cells", []):
        for field in [cell.get("source", "")] + [
            out.get("text", "") or out.get("data", {}).get("text/plain", "") for out in cell.get("outputs", [])
        ]:
            parts.append("".join(field) if isinstance(field, list) else str(field))
    return "\n".join(parts)


def _read_text(data: bytes) -> str | None:
    if len(data) > MAX_BYTES or b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def file_tokens(rel: Path, data: bytes | None, min_digits: int) -> set:
    """The tokens of one private file: its path's names and, for a text file, its values and numbers."""
    tokens: set = set()
    for name in rel.parts[:-1]:
        tokens |= string_tokens(name, identifier=True)
    tokens |= string_tokens(rel.stem, identifier=True)
    text = _read_text(data) if data is not None else None
    if text is None:
        return tokens
    values: list[tuple[str, bool]] = []
    suffix = rel.suffix.lower()
    if suffix in (".json", ".ipynb"):
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if suffix == ".ipynb" and isinstance(parsed, dict):
            text = _notebook_text(parsed)
        elif parsed is not None:
            _json_values(parsed, values)
    if suffix in (".csv", ".tsv"):
        sep = "\t" if suffix == ".tsv" else ","
        values.extend((cell.strip().strip('"'), False) for line in text.splitlines() for cell in line.split(sep))
    values.extend((v, False) for v in line_values(text))
    values.extend((v, True) for v in id_values(text))
    for value, identifier in values:
        tokens |= string_tokens(value, identifier=identifier)
    for match in NUMBER_RE.finditer(text):
        canon = number_token(match.group(1), min_digits)
        if canon:
            tokens.add(("n", canon))
    return tokens


def private_tokens(private_dir: Path, min_digits: int) -> set:
    """Every token of every file under the private directory, minus those its allow file lists."""
    tokens: set = set()
    allowed: set = set()
    for dirpath, dirnames, filenames in os.walk(private_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for filename in sorted(f for f in filenames if f not in SKIP_FILES):
            path = Path(dirpath) / filename
            rel = path.relative_to(private_dir)
            try:
                data = path.read_bytes() if path.stat().st_size <= MAX_BYTES else None
            except OSError:
                data = None
            if rel == Path(ALLOW_FILE):
                for line in (_read_text(data or b"") or "").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        allowed |= string_tokens(line, identifier=True)
                        allowed |= {("n", canonical_number(n.group(1))) for n in NUMBER_RE.finditer(line)}
                continue
            tokens |= file_tokens(rel, data, min_digits)
    return tokens - allowed


# ------------------------------------------------------------------------------------------------
# Matching
# ------------------------------------------------------------------------------------------------


class Matcher:
    """Finds tokens in a text: string tokens as word sequences, numbers by canonical form."""

    def __init__(self, tokens) -> None:
        self.by_first: dict[str, list[tuple[str, ...]]] = defaultdict(list)
        self.numbers: set[str] = set()
        for kind, key in tokens:
            if kind == "s":
                self.by_first[key[0]].append(key)
            else:
                self.numbers.add(key)

    def find(self, text: str) -> list[tuple[tuple, int, int]]:
        """``(token, line, column)`` for every occurrence in ``text``."""
        hits = []
        if self.by_first:
            folded = ESCAPE_RE.sub("  ", text).casefold()
            where = _Lines(folded)
            for token, offset in self._words(folded):
                hits.append((token, *where.position(offset)))
        if self.numbers:
            where = _Lines(text)
            for match in NUMBER_RE.finditer(text):
                canon = canonical_number(match.group(1))
                if canon in self.numbers:
                    hits.append((("n", canon), *where.position(match.start(1))))
        return hits

    def contained(self, text: str) -> set[tuple]:
        """The tokens that occur in ``text``."""
        found = {token for token, _ in self._words(ESCAPE_RE.sub("  ", text).casefold())} if self.by_first else set()
        if self.numbers:
            found |= {("n", c) for c in map(canonical_number, NUMBER_RE.findall(text)) if c in self.numbers}
        return found

    def _words(self, folded: str):
        words = [(m.group(), m.start()) for m in WORD_RE.finditer(folded)]
        for i, (word, offset) in enumerate(words):
            for key in self.by_first.get(word, ()):
                if len(key) == 1 or tuple(w for w, _ in words[i : i + len(key)]) == key:
                    yield ("s", key), offset


class _Lines:
    """Line and column of an offset, by bisecting the line starts."""

    def __init__(self, text: str) -> None:
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def position(self, offset: int) -> tuple[int, int]:
        line = bisect.bisect_right(self.starts, offset)
        return line, offset - self.starts[line - 1] + 1


# ------------------------------------------------------------------------------------------------
# Git
# ------------------------------------------------------------------------------------------------


def _git(root: Path | None, *args: str, data: bytes | None = None) -> bytes:
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    return subprocess.run(["git", *args], cwd=root, input=data, env=env, capture_output=True, check=True).stdout


def _repo_root() -> Path | None:
    try:
        return Path(_git(None, "rev-parse", "--show-toplevel").decode().strip())
    except (OSError, subprocess.CalledProcessError):
        return None


def _private_dirs(root: Path | None) -> list[Path]:
    """Where private files may be: this worktree and, from a linked worktree, the main one too.

    The private directory is git-ignored, so ``git worktree add`` does not bring it along.
    """
    if root is None:
        return [Path(__file__).resolve().parent.parent / PRIVATE_DIR_NAME]
    # The first entry is always the main worktree.
    first = _git(root, "worktree", "list", "--porcelain").decode("utf-8", errors="surrogateescape").split("\n", 1)[0]
    main_root = Path(first.removeprefix("worktree "))
    return list(dict.fromkeys(base.resolve() / PRIVATE_DIR_NAME for base in (root, main_root)))


def _read_blobs(root: Path, entries: list[tuple[str, str]]) -> dict[str, bytes]:
    """``{path: content}`` for ``(path, object id)`` pairs, through one ``git cat-file --batch``."""
    if not entries:
        return {}
    out = _git(root, "cat-file", "--batch", data="".join(oid + "\n" for _, oid in entries).encode())
    blobs, pos = {}, 0
    for path, _ in entries:
        end = out.index(b"\n", pos)
        header = out[pos:end].split()
        pos = end + 1
        if len(header) < 3 or header[1] == b"missing":
            continue
        size = int(header[2])
        blobs[path] = out[pos : pos + size]
        pos += size + 1
    return blobs


def _head_blobs(root: Path) -> dict[str, bytes]:
    try:
        listing = _git(root, "ls-tree", "-r", "-l", "-z", "HEAD")
    except subprocess.CalledProcessError:
        return {}  # no commits yet
    entries = []
    for record in listing.decode("utf-8", errors="surrogateescape").split("\0"):
        if not record:
            continue
        meta, path = record.split("\t", 1)
        _, kind, oid, size = meta.split()
        if kind == "blob" and size != "-" and int(size) <= MAX_BYTES:
            entries.append((path, oid))
    return _read_blobs(root, entries)


def _staged_blobs(root: Path) -> dict[str, bytes]:
    names = _git(root, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR").decode(
        "utf-8", errors="surrogateescape"
    )
    paths = [p for p in names.split("\0") if p]
    if not paths:
        return {}
    listing = _git(root, "ls-files", "-s", "-z", "--", *paths).decode("utf-8", errors="surrogateescape")
    entries = []
    for record in listing.split("\0"):
        if record:
            meta, path = record.split("\t", 1)
            entries.append((path, meta.split()[1]))
    return _read_blobs(root, entries)


def _disk_files(root: Path, paths: list[str]) -> dict[str, bytes]:
    files = {}
    for name in paths:
        path = Path(os.path.abspath(name))
        try:
            rel = Path(os.path.relpath(path, root)).as_posix()
        except ValueError:  # another drive
            rel = name
        if rel.startswith("../"):
            rel = name
        try:
            if path.is_file() and path.stat().st_size <= MAX_BYTES:
                files[rel] = path.read_bytes()
        except OSError:
            continue
    return files


# ------------------------------------------------------------------------------------------------
# Command line
# ------------------------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Report files that contain a distinctive value from the private directory (never printing it)."
    )
    parser.add_argument("files", nargs="*", help="files to check (default: the staged files)")
    parser.add_argument("--all-tracked", action="store_true", help="check every tracked file")
    parser.add_argument(
        "--private-dir",
        type=Path,
        help=f"private directory (default: {PRIVATE_DIR_NAME} in this worktree and in the main one)",
    )
    parser.add_argument(
        "--common-min-files",
        type=int,
        default=DEFAULT_COMMON_MIN_FILES,
        help="a token in at least this many other tracked files at HEAD is common (default %(default)s)",
    )
    parser.add_argument(
        "--min-digits",
        type=int,
        default=DEFAULT_MIN_DIGITS,
        help="significant digits for a number to be distinctive (default %(default)s)",
    )
    return parser


def _within(path: str, root: Path, private_dir: Path) -> bool:
    try:
        (root / path).resolve().relative_to(private_dir.resolve())
        return True
    except ValueError:
        return False


def run(args: argparse.Namespace) -> int:
    root = _repo_root()
    candidates = [args.private_dir] if args.private_dir else _private_dirs(root)
    private_dirs = [path for path in candidates if path.is_dir()]
    if not private_dirs:
        print(f"check_private_leak: no private directory at {' or '.join(map(str, candidates))}; nothing to check.")
        return 0
    if root is None and not args.files:
        print("check_private_leak: not in a git repository; name the files to check.", file=sys.stderr)
        return 2
    base = root or Path.cwd()
    if args.files:
        checked = _disk_files(base, args.files)
    elif args.all_tracked:
        tracked = _git(root, "ls-files", "-z").decode("utf-8", errors="surrogateescape")
        checked = _disk_files(root, [str(root / p) for p in tracked.split("\0") if p])
    else:
        checked = _staged_blobs(root)
    checked = {path: data for path, data in checked.items() if not any(_within(path, base, d) for d in private_dirs)}

    tokens = set().union(*(private_tokens(private_dir, args.min_digits) for private_dir in private_dirs))
    matcher = Matcher(tokens)
    raw_findings = []
    for path in sorted(checked):
        text = _read_text(checked[path])
        if text is not None:
            raw_findings.extend((path, *hit) for hit in matcher.find(text))
    if not raw_findings:
        return 0

    # The tracked files at HEAD that hold each token: enough of them make it common.
    holders: dict[tuple, set[str]] = defaultdict(set)
    if root is not None:
        corpus_matcher = Matcher({token for _, token, _, _ in raw_findings})
        for path, data in _head_blobs(root).items():
            text = _read_text(data)
            if text is not None:
                for token in corpus_matcher.contained(text):
                    holders[token].add(path)

    # One finding per position: the longest private value that starts there.
    at: dict[tuple[str, int, int], tuple] = {}
    for path, token, line, column in raw_findings:
        if len(holders[token] - {path}) >= args.common_min_files:
            continue
        if path in holders[token] and not args.all_tracked:  # already committed in this file
            continue
        where = (path, line, column)
        if where not in at or len(token[1]) > len(at[where][1]):
            at[where] = token
    key = os.urandom(16)
    findings = set()
    for (path, line, column), token in at.items():
        digest = hmac.new(key, repr(token).encode(), hashlib.sha256).hexdigest()[:8]
        kind = "string" if token[0] == "s" else "number"
        findings.add((path, line, column, f"{path}:{line}:{column}: matches a private {kind} [id {digest}]"))
    if not findings:
        return 0
    for *_, message in sorted(findings):
        print(message)
    files = len({f[0] for f in findings})
    print(
        f"check_private_leak: {len(findings)} finding(s) in {files} file(s); private values are never printed. "
        f"Remove them, or list a value that is not private in {private_dirs[0].name}/{ALLOW_FILE}."
    )
    return 1


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return run(args)
    except subprocess.CalledProcessError as exc:
        print(f"check_private_leak: git failed ({' '.join(exc.cmd[:3])}, exit {exc.returncode}).", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - a message could carry file content; print only the type
        print(f"check_private_leak: internal error ({type(exc).__name__}).", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
