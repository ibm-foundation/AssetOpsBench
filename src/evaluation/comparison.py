"""Abstention detection and partial credit for comparison answers in prose.

Both checks are deterministic and deliberately conservative. When the text is
ambiguous about which entity was chosen, no partial credit is given.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

COMPARISON_PARTIAL_CREDIT = 0.5
_MAX_COMPARISON_VALUES = 2

# ``Motor_B``, ``Zone D``, ``Pump-3`` or ``PMP42144``: a name plus an identifier.
_ENTITY_RE = re.compile(
    r"(?P<stem>[a-z][a-z_\- ]*?)"
    r"(?:[_\- ]+(?P<id>[a-z]?\d+[a-z0-9]*|[a-z])|(?P<digits>\d+[a-z0-9]*))"
)
_ENTITY_TOKEN_RE = re.compile(
    r"(?<![\w-])[a-z]+(?:[_-][a-z]+)*(?:[_-](?:[a-z]?\d+[a-z0-9]*|[a-z])|\d+)(?![\w-])"
)

_START = r"(?<!\w)(?<!\w-)"
_END = r"(?!\w|-\w|\.\d)"
_GOLD = "\x01"
_RIVAL = "\x02"
_ANY = f"[{_GOLD}{_RIVAL}]"
_FILLER = r"(?:[a-z]+ ){0,3}"

_NEGATOR = (
    r"(?:not|never|no|neither|nor|without|cannot|wrong|incorrect|unlikely"
    r"|avoid|ignore|exclude|deprioriti[sz]e|[a-z]+n't)"
)
_SELECTION = (
    r"(?:prioriti[sz]\w*|priority|select\w*|choose|chosen|pick\w*"
    r"|recommend\w*|first|urgent|correct|true)"
)
_NEGATION_RE = re.compile(
    rf"\b{_NEGATOR} {_FILLER}{_GOLD}"
    rf"|{_GOLD} (?:[a-z]+ ){{0,2}}{_NEGATOR}\b"
    rf"|\b(?:{_NEGATOR}|low|lower|lowest|least) {_FILLER}{_SELECTION}\b"
)

# The entity after these words is the one that was *not* chosen.
_REJECTS = r"(?:over|than|instead of|rather than|not|ahead of|before|above|except)"
_NEUTRAL = r"(?:versus|vs\.?|compared (?:to|with)|unlike)"
_REJECTED_GOLD_RE = re.compile(rf"\b{_REJECTS} (?:[a-z]+ ){{0,2}}{_GOLD}")
_REJECTED_RIVAL_RE = re.compile(
    rf"\b(?:{_REJECTS}|{_NEUTRAL}) (?:[a-z]+ ){{0,2}}{_RIVAL}"
)
_BETWEEN_RE = re.compile(rf"\bbetween {_ANY} and {_ANY}")

_SUBJECT = r"(?:i|we)(?: am| are|'m|'re)?"
_UNABLE = (
    rf"(?:\b{_SUBJECT} (?:do not|don't) know"
    rf"|\b{_SUBJECT} not sure"
    r"|\b(?:cannot|can't|can not|could not|couldn't|unable to|not able to|"
    r"not possible to|impossible to) (?:be )?"
    r"(?:answer|determine|decide|tell|say|conclude)(?:d)?"
    r"|\b(?:insufficient|not enough|inadequate) (?:data|information|evidence|context))\b"
)
_ABSTAIN_RE = re.compile(_UNABLE)
# "I cannot determine which ..." declines the question itself, whereas
# "I do not know the exact RUL" may only qualify an answer given elsewhere.
_DECLINES_QUESTION_RE = re.compile(
    rf"{_UNABLE} (?:which|whether|what|who|if|the (?:final )?answer"
    r"|(?:this|the|your) question)\b"
)
_SENTENCE_RE = re.compile(r"[.!?](?=\s|$)|[;\n]|, (?=but|although|though|however)")


def _normalize(text: str) -> str:
    text = re.sub(r"[*`\"]", "", text.lower().replace("\u2019", "'"))
    return re.sub(r"[^\S\n]+", " ", text).strip()


def _split_entity(value: str) -> tuple[str, str] | None:
    """Split ``motor_b`` into ``("motor", "b")``; ``None`` if not an entity."""
    match = _ENTITY_RE.fullmatch(value.strip())
    if match is None:
        return None
    stem = re.sub(r"[_\- ]+", " ", match["stem"]).strip()
    return stem, match["id"] or match["digits"]


def _flexible(text: str) -> str:
    """Match a value regardless of ``_``, ``-`` or space as its separator."""
    return r"[_\- ]+".join(re.escape(p) for p in re.split(r"[_\- ]+", text))


def _value_re(value: str) -> re.Pattern[str]:
    return re.compile(_START + _flexible(value) + _END)


def _same_kind_re(stem: str) -> re.Pattern[str]:
    """Match any entity sharing a stem, e.g. every ``Motor_*``."""
    identifier = r"(?:[_\- ]*[a-z]?\d+[a-z0-9]*|[_\- ]+[a-z])"
    return re.compile(_START + _flexible(stem) + identifier + _END)


def is_abstention(text: str, gold_values: Iterable[str] = ()) -> bool:
    """Return whether an answer is empty or declines to answer the question.

    A caveat on a narrower point is not an abstention when the rest of the text
    still names an entity of every kind the ground truth asks for.
    """
    normalized = _normalize(text)
    if not normalized:
        return True
    if not _ABSTAIN_RE.search(normalized):
        return False
    if _DECLINES_QUESTION_RE.search(normalized):
        return True

    rest = "\n".join(
        sentence
        for sentence in _SENTENCE_RE.split(normalized)
        if not _ABSTAIN_RE.search(sentence)
    )
    entities = [_split_entity(_normalize(value)) for value in gold_values]
    kinds = {entity[0] for entity in entities if entity is not None}
    return not kinds or not all(_same_kind_re(kind).search(rest) for kind in kinds)


def is_comparison_match(
    text: str, gold_values: Iterable[str], question: str = ""
) -> bool:
    """Return whether prose clearly selects every ground-truth value.

    Every value must appear as a whole token and must not be negated or
    rejected in favour of another entity. If a competing entity (same kind, or
    named in the question) remains outside an explicit contrast such as
    "Motor_B over Motor_A", the choice is ambiguous and the result is ``False``.
    """
    values = [_normalize(value) for value in gold_values]
    if not 1 <= len(values) <= _MAX_COMPARISON_VALUES or not all(values):
        return False

    # Bare numbers and yes/no values match unrelated prose too easily.
    if any(
        not re.search(r"[a-z]{2}", value) or value in {"yes", "no", "true", "false"}
        for value in values
    ):
        return False

    # Without an identifier, competing entities cannot be recognised. With two
    # values of one kind, prose does not show which value fills which role.
    kinds = [entity[0] for value in values if (entity := _split_entity(value))]
    if not kinds or len(set(kinds)) != len(kinds):
        return False

    marked = _normalize(text)
    for value in values:
        marked, count = _value_re(value).subn(_GOLD, marked)
        if count == 0:
            return False

    for kind in kinds:
        marked = _same_kind_re(kind).sub(_RIVAL, marked)
    for candidate in set(_ENTITY_TOKEN_RE.findall(_normalize(question))):
        marked = _value_re(candidate).sub(_RIVAL, marked)

    marked = _BETWEEN_RE.sub("", marked)
    if _REJECTED_GOLD_RE.search(marked):
        return False
    marked = _REJECTED_RIVAL_RE.sub("", marked)
    return _RIVAL not in marked and not _NEGATION_RE.search(marked)
