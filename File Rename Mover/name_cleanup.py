"""Clean-up of a file's original name before it is used in a new one

Applies wherever a name is built from the file's own name: the Prefix pattern
and the {original} item of a Custom Pattern. Nothing here touches the counter,
the dates or the alt text, only the part that came from the old name.
"""

from dataclasses import dataclass, asdict
from typing import Any, Dict, List

CASE_CHOICES = ("as is", "lower case", "UPPER CASE", "Title Case")


@dataclass(frozen=True)
class NameCleanup:
    """What to do to the original name (all off = the name is used as it is)"""
    find: str = ""                # text to replace (plain text, not case sensitive)
    replace: str = ""             # what to put in its place
    case: str = "as is"           # one of CASE_CHOICES
    spaces_to_underscores: bool = False
    trim: bool = True             # drop spaces and underscores at both ends of the result

    @property
    def active(self) -> bool:
        """True when at least one clean-up step would change something."""
        return bool(self.find) or self.case != "as is" or self.spaces_to_underscores

    def apply(self, name: str) -> str:
        """The original name (no extension) after every clean-up step."""
        out = name
        if self.find:
            out = _replace_ignoring_case(out, self.find, self.replace)
        if self.case == "lower case":
            out = out.lower()
        elif self.case == "UPPER CASE":
            out = out.upper()
        elif self.case == "Title Case":
            out = _title_case(out)
        if self.spaces_to_underscores:
            out = "_".join(out.split())
        if self.trim:
            out = out.strip(" _")
        return out

    def describe(self) -> str:
        """One short line for the form, e.g. 'lower case, spaces → _'."""
        parts: List[str] = []
        if self.find:
            parts.append(f'"{self.find}" → "{self.replace}"')
        if self.case != "as is":
            parts.append(self.case)
        if self.spaces_to_underscores:
            parts.append("spaces → _")
        return ", ".join(parts) if parts else "none"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> "NameCleanup":
        """A NameCleanup from a saved dictionary; anything missing or odd falls back to the default."""
        if not isinstance(data, dict):
            return cls()
        case = data.get("case", "as is")
        if case not in CASE_CHOICES:
            case = "as is"
        return cls(
            find=str(data.get("find", "") or ""),
            replace=str(data.get("replace", "") or ""),
            case=case,
            spaces_to_underscores=bool(data.get("spaces_to_underscores", False)),
            trim=bool(data.get("trim", True)),
        )


def _replace_ignoring_case(text: str, find: str, replace: str) -> str:
    """Replace every occurrence of ``find`` whatever its capitals."""
    low_text, low_find = text.lower(), find.lower()
    out: List[str] = []
    pos = 0
    while True:
        hit = low_text.find(low_find, pos)
        if hit < 0:
            out.append(text[pos:])
            return "".join(out)
        out.append(text[pos:hit])
        out.append(replace)
        pos = hit + len(find)


def _title_case(text: str) -> str:
    """Capitalise the first letter of every word; letters after it are lower-cased."""
    out: List[str] = []
    start_of_word = True
    for ch in text:
        if ch.isalpha():
            out.append(ch.upper() if start_of_word else ch.lower())
            start_of_word = False
        else:
            out.append(ch)
            start_of_word = not ch.isdigit()
    return "".join(out)
