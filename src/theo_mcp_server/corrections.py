"""The journal of corrections of correctable vertices (theo-research, `docs/correctable-entities.md`).

A correction is a change its caller declares to be a fix, by passing `correction: {by, description}`.
The server only does the mechanical part: a `Journal` collects what one call actually changed on
each correctable vertex (fields, edges as seen from that vertex) and `write` appends one entry per
changed vertex, keeping `correctedAt`, `correctedBy`, `correctionCount` and `correctedFields` in step.
Whether a change is a correction is never decided here.
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any

from .schema import (
    CORRECTABLE_LABELS, CORRECTION_PROPS, CORRECTION_SERVICE_ENDS, CORRECTION_SERVICE_FIELDS,
)

SEP = " · "
ACTOR_KINDS = ("user", "script", "claude")
FIELD_SEP = ", "


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_actor(actor: Any, name: str = "by") -> str:
    """`user:<login>`, `script:<script>@<run caption>` or `claude:<model>`, on one line."""
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError(f"{name} must be a non-empty string")
    actor = actor.strip()
    kind, _, rest = actor.partition(":")
    if kind not in ACTOR_KINDS or not rest.strip():
        raise ValueError(f"{name} must be <kind>:<who>, kind one of {list(ACTOR_KINDS)}; got {actor!r}")
    if "\n" in actor or "\r" in actor or SEP.strip() in actor:
        raise ValueError(f"{name} must be one line without '{SEP.strip()}'; got {actor!r}")
    return actor


def check_description(text: Any) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("correction.description must be a non-empty string")
    lines = [line.rstrip() for line in text.strip().splitlines()]
    if any(line.startswith("## ") for line in lines):
        raise ValueError("No line of correction.description may start with '## '")
    if any(not line for line in lines):
        raise ValueError("correction.description may not hold blank lines: they separate entries")
    return "\n".join(lines)


@dataclass(frozen=True)
class Correction:
    by: str
    description: str


def parse_correction(correction: Any) -> Correction | None:
    """The `correction` argument of a tool -> Correction, or None when there is none."""
    if correction is None:
        return None
    if not isinstance(correction, dict):
        raise ValueError("correction must be an object {by, description}")
    unknown = set(correction) - {"by", "description"}
    if unknown:
        raise ValueError(f"Unknown keys in correction: {sorted(unknown)}; expected by, description")
    return Correction(check_actor(correction.get("by"), "correction.by"),
                      check_description(correction.get("description")))


def refuse_correction_props(props: dict[str, Any]) -> None:
    """The journal's fields are the server's: never accepted from a caller."""
    given = sorted(set(props) & set(CORRECTION_PROPS))
    if given:
        raise ValueError(f"{given} are set by the server, not through properties "
                         "(createdBy is an argument of the create tools, corrections go in `correction`)")


def created_props(label: str, created_by: str | None, created_at: str | None = None) -> dict[str, Any]:
    """What a newly created vertex of `label` gets: nothing unless it is correctable."""
    if label not in CORRECTABLE_LABELS:
        if created_by is not None:
            raise ValueError(f"{label} is not correctable: it takes no createdBy")
        return {}
    props: dict[str, Any] = {"createdAt": created_at or now(), "correctionCount": 0}
    if created_by is not None:
        props["createdBy"] = check_actor(created_by, "createdBy")
    return props


def _quote(text: Any) -> str:
    return '"' + str(text).replace("\n", " ") + '"'


def edge_line(sign: str, name: str, other_caption: str, reason: Any = None, old_reason: Any = None) -> str:
    """`+`/`-`/`~` <edge type as seen from the vertex> "<other end>" [· reason …]."""
    line = f"{sign} {name} {_quote(other_caption)}"
    if sign == "~":
        old = _quote(old_reason) if old_reason not in (None, "") else "—"
        line += f"{SEP}reason: {old} → {_quote(reason)}"
    elif reason not in (None, ""):
        line += f"{SEP}reason: {_quote(reason)}"
    return line


def quote_journal(caption: str, log: str | None) -> list[str]:
    """An absorbed vertex's journal, carried into the entry of the one it merged into."""
    if not log:
        return [f"Merged {_quote(caption)}, which had no corrections."]
    return [f"Merged {_quote(caption)}, whose journal was:"] + [
        ("> " + line) if line else ">" for line in log.splitlines()
    ]


@dataclass
class _Change:
    label: str
    fields: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)

    def add_field(self, name: str) -> None:
        if name not in self.fields:
            self.fields.append(name)


class Journal:
    """What one call changed on correctable vertices, written as one entry per vertex by `write`."""

    def __init__(self, correction: Correction):
        self.correction = correction
        self.changes: dict[Any, _Change] = {}

    def _change(self, vertex_id: Any, label: str) -> _Change | None:
        if label not in CORRECTABLE_LABELS:
            return None
        return self.changes.setdefault(vertex_id, _Change(label))

    def field(self, vertex_id: Any, label: str, name: str, note: str | None = None) -> None:
        if name in CORRECTION_PROPS or name in CORRECTION_SERVICE_FIELDS.get(label, ()):
            return
        change = self._change(vertex_id, label)
        if change is not None:
            change.add_field(name)
            if note:
                change.lines.append(note)

    def edge(self, vertex_id: Any, label: str, other_label: str, sign: str, name: str,
             other_caption: str, reason: Any = None, old_reason: Any = None) -> None:
        """An edge of `vertex_id` named `name` from its side, `sign` + added, - removed, ~ reason."""
        if other_label in CORRECTION_SERVICE_ENDS:
            return
        change = self._change(vertex_id, label)
        if change is not None:
            change.add_field(f"edges:{name}")
            change.lines.append(edge_line(sign, name, other_caption, reason, old_reason))

    def note(self, vertex_id: Any, label: str, lines: list[str]) -> None:
        change = self.changes.get(vertex_id) if label in CORRECTABLE_LABELS else None
        if change is not None:
            change.lines.extend(lines)

    def write(self, g: Any) -> list[dict[str, Any]]:
        """Append the entries; returns {caption, fields, correctionCount} of each vertex written."""
        moment = now()
        written = []
        for vertex_id, change in self.changes.items():
            if not change.fields:
                continue
            rows = (g.V(vertex_id).project("caption", "correctionLog", "correctionCount", "correctedFields")
                    .by(_value("caption")).by(_value("correctionLog")).by(_value("correctionCount"))
                    .by(_value("correctedFields")).toList())
            if not rows:  # deleted in the course of the call (merged away)
                continue
            props = append_entry(rows[0], change.fields, change.lines, self.correction, moment)
            t = g.V(vertex_id)
            for key, value in props.items():
                t = t.property(key, value)
            t.iterate()
            written.append({"caption": rows[0]["caption"], "fields": change.fields,
                            "correctionCount": props["correctionCount"]})
        return written


def append_entry(
    current: dict[str, Any], fields: list[str], lines: list[str], correction: Correction, moment: str,
) -> dict[str, Any]:
    """The journal properties of a vertex after one more entry; `current` holds the stored ones."""
    entry = "\n".join([
        f"## {moment}{SEP}{correction.by}{SEP}{FIELD_SEP.join(fields)}",
        *lines,
        correction.description,
    ])
    log = current.get("correctionLog") or ""
    known = [f for f in str(current.get("correctedFields") or "").split(FIELD_SEP) if f]
    return {
        "correctionLog": f"{log}\n\n{entry}" if log else entry,
        "correctionCount": int(current.get("correctionCount") or 0) + 1,
        "correctedFields": FIELD_SEP.join(known + [f for f in fields if f not in known]),
        "correctedAt": moment,
        "correctedBy": correction.by,
    }


def _value(key: str) -> Any:
    from gremlin_python.process.graph_traversal import __
    return __.coalesce(__.values(key), __.constant(""))


def journal_for(correction: Any) -> Journal | None:
    parsed = parse_correction(correction)
    return Journal(parsed) if parsed else None


def parse_log(log: str | None) -> list[dict[str, Any]]:
    """The entries of a journal: {at, by, fields, lines}; for checks and readers."""
    entries: list[dict[str, Any]] = []
    for block in (log or "").split("\n\n## "):
        if not block.strip():
            continue
        head, *body = block.removeprefix("## ").split("\n")
        parts = head.split(SEP)
        if len(parts) != 3:
            raise ValueError(f"Malformed journal entry header: {head!r}")
        entries.append({"at": parts[0], "by": parts[1],
                        "fields": [f for f in parts[2].split(FIELD_SEP) if f], "lines": body})
    return entries
