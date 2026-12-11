"""Text cleaning shared by training and the running app.

Federal Register documents state their own category in publishing metadata: section headings
("[Proposed Rules]"), running page headers ("Federal Register / Vol. 90, No. 247 / ... /
Notices"), section boilerplate, the "ACTION:" line and printer's marks whose file names encode
the section. A model that sees any of these learns to read the label rather than the document,
so every one of them is removed here, before training and before every prediction. The
training script audits the cleaned text for these markers and refuses to train if any remain.
"""
import html
import re

MAX_CHARS = 20_000

SECTIONS = r"(?:Rules and Regulations|Proposed Rules|Notices|Presidential Documents)"

_TAGS = re.compile(r"<[^>]+>")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_LINE_DROPS = re.compile(
    r"""^\s*(?:
        \[.*\]                              # [Proposed Rules], [Pages ...], [[Page 1]], [FR Doc ...]
      | From\ the\ Federal\ Register\ Online.*
      | .*\bVerDate\b.*                     # printer's marks, e.g. "... E:\FR\FM\31DEP1.SGM 31DEP1"
      | .*\b(?:Jkt|Frm|Fmt|Sfmt)\s+\d+.*
      | (?:BILLING|Billing)\ (?:CODE|code)\b.*
      | \[?FR\ Doc\.?\ .*
      | Filed\ \d+-\d+-\d+;.*
      | (?:Rules\ and\ Regulations|Proposed\ Rules|Notices|Presidential\ Documents|Federal\ Register)
      | =+ | -+ | _+
    )\s*$""",
    re.VERBOSE | re.MULTILINE,
)
_RUNNING_HEADER = re.compile(
    r"Federal Register\s*/\s*Vol\.\s*\d+\s*,?\s*No\.\s*\d+\s*/\s*\w+,\s*\w+\.?\s+\d+,\s*\d{4}\s*/(?:\s*" + SECTIONS + ")?"
)
_SECTION_BOILERPLATE = re.compile(
    r"This section of the FEDERAL REGISTER contains.{0,900}?"
    r"(?:in this section\.|final rules\.|Superintendent of Documents\.)",
    re.DOTALL,
)
_ACTION = re.compile(r"\bACTION:.{0,300}?(?=\b(?:SUMMARY|DATES|AGENCY|ADDRESSES):)|\bACTION:[^.]{0,200}\.?", re.DOTALL)
_SECTION_TITLES = re.compile(r"\b(?:Rules and Regulations|Proposed Rules|Presidential Documents)\b")
_SG_FILENAME = re.compile(r"\b\w*\.SGM\b|\b\d{2}[A-Z]{3}[RPN]\d\b")
_HYPHEN_BREAK = re.compile(r"(\w)-\s*\n\s*(\w)")
_SPACE = re.compile(r"\s+")


def clean_text(text: str, max_chars: int = MAX_CHARS) -> str:
    text = _CONTROL.sub(" ", _TAGS.sub(" ", html.unescape(text)))
    text = _LINE_DROPS.sub("", text)
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    text = _SPACE.sub(" ", text)
    text = _RUNNING_HEADER.sub(" ", text)
    text = _SECTION_BOILERPLATE.sub(" ", text)
    text = _ACTION.sub(" ", text)
    text = _SECTION_TITLES.sub(" ", text)
    text = _SG_FILENAME.sub(" ", text)
    return _SPACE.sub(" ", text).strip()[:max_chars]


# Used by the training audit: none of these may survive cleaning. "FR Doc" is matched only in
# the publisher's filing line ("FR Doc. 2025-24127 Filed 12-30-25"); documents also cite other
# documents as "FR Doc. 2024-12345" in their text, which is content, not a label.
LEAK_MARKERS = re.compile(
    r"Rules and Regulations|Proposed Rules|Presidential Documents|ACTION:|"
    r"This section of the FEDERAL REGISTER|VerDate|\.SGM\b|FR Doc\.?\s*\d{4}-\d+\s*Filed|Federal Register\s*/\s*Vol"
)
