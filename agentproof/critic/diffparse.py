"""Small, dependency-free parser for unified diffs (git format)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


@dataclass
class Line:
    kind: str          # '+', '-', ' '
    text: str
    old_no: int | None
    new_no: int | None


@dataclass
class Hunk:
    index: int         # 1-based within the file
    old_start: int
    new_start: int
    header: str
    lines: list[Line] = field(default_factory=list)

    @property
    def added(self) -> list[Line]:
        return [l for l in self.lines if l.kind == "+"]

    @property
    def removed(self) -> list[Line]:
        return [l for l in self.lines if l.kind == "-"]


@dataclass
class FileDiff:
    old_path: str | None
    new_path: str | None
    hunks: list[Hunk] = field(default_factory=list)
    is_new: bool = False
    is_deleted: bool = False

    @property
    def path(self) -> str:
        return self.new_path or self.old_path or ""


def _strip(p: str) -> str | None:
    p = p.strip().split("\t")[0]
    if p == "/dev/null":
        return None
    return p[2:] if p.startswith(("a/", "b/")) else p


def parse(diff_text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    cur: FileDiff | None = None
    hunk: Hunk | None = None
    in_header = False
    old_no = new_no = 0
    for raw in (diff_text or "").splitlines():
        if raw.startswith("diff --git "):
            parts = raw.split()
            cur = FileDiff(old_path=_strip(parts[2]) if len(parts) > 2 else None,
                           new_path=_strip(parts[3]) if len(parts) > 3 else None)
            files.append(cur)
            hunk, in_header = None, True
            continue
        if raw.startswith("--- ") and (in_header or hunk is None):
            if cur is None or not in_header:
                cur = FileDiff(None, None)
                files.append(cur)
                hunk, in_header = None, True
            cur.old_path = _strip(raw[4:])
            if cur.old_path is None:
                cur.is_new = True
            continue
        if raw.startswith("+++ ") and in_header and cur is not None:
            cur.new_path = _strip(raw[4:])
            if cur.new_path is None:
                cur.is_deleted = True
            continue
        if in_header and cur is not None:
            if raw.startswith("new file mode"):
                cur.is_new = True
                continue
            if raw.startswith("deleted file mode"):
                cur.is_deleted = True
                continue
        m = _HUNK_RE.match(raw)
        if m and cur is not None:
            in_header = False
            hunk = Hunk(index=len(cur.hunks) + 1, old_start=int(m.group(1)),
                        new_start=int(m.group(3)), header=m.group(5).strip())
            cur.hunks.append(hunk)
            old_no, new_no = hunk.old_start, hunk.new_start
            continue
        if hunk is None or not raw or raw.startswith("\\"):
            continue
        kind = raw[0]
        if kind == "+":
            hunk.lines.append(Line("+", raw[1:], None, new_no)); new_no += 1
        elif kind == "-":
            hunk.lines.append(Line("-", raw[1:], old_no, None)); old_no += 1
        elif kind == " ":
            hunk.lines.append(Line(" ", raw[1:], old_no, new_no)); old_no += 1; new_no += 1
    for f in files:
        if f.is_deleted:
            f.new_path = None
    return files
