"""Filing text normalisation.

SEC filings in the 2000-2015 window come in two shapes:

* raw ASCII submissions (pre-2002, ``.txt``) with hard-wrapped lines,
  ``<PAGE>`` markers and dashed page rules;
* HTML documents (``.htm``) of wildly varying quality, often produced by
  financial printers with deeply nested tables.

Both are converted to a common representation: a list of paragraphs with
character offsets into a single normalised text, which downstream section
location and scoring operate on.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import List


BLOCK_TAGS = {
    "p", "div", "tr", "table", "br", "li", "ul", "ol", "h1", "h2", "h3",
    "h4", "h5", "h6", "blockquote", "center", "pre", "hr", "section",
}
SKIP_TAGS = {"script", "style", "head", "title"}
CELL_TAGS = {"td", "th"}


class _FilingHTMLParser(HTMLParser):
    """Convert filing HTML to text, keeping paragraph boundaries."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: List[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in SKIP_TAGS:
            self._skip_depth += 1
        elif tag in CELL_TAGS:
            self.chunks.append("  ")
        elif tag in BLOCK_TAGS:
            self.chunks.append("\n\n")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag in BLOCK_TAGS:
            self.chunks.append("\n\n")

    def handle_data(self, data):
        if not self._skip_depth and data:
            self.chunks.append(data)

    def text(self) -> str:
        return "".join(self.chunks)


def html_to_text(raw: str) -> str:
    parser = _FilingHTMLParser()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:
        # Fall back to a crude tag strip on malformed printer HTML.
        return html.unescape(re.sub(r"<[^>]+>", " ", raw))
    return parser.text()


# --- plain-text (ASCII submission) clean-up --------------------------------

_PAGE_MARKER = re.compile(r"^\s*<PAGE>\s*\d*\s*$", re.IGNORECASE | re.MULTILINE)
_RULE_LINE = re.compile(r"^\s*[-=_*]{4,}\s*$", re.MULTILINE)
_PAGE_NUMBER_LINE = re.compile(r"^\s*(?:page\s+)?[sS]?-?\d{1,4}\s*$", re.MULTILINE)
_TAG_LINE = re.compile(r"^\s*</?(?:TYPE|SEQUENCE|FILENAME|DESCRIPTION|TEXT|DOCUMENT)[^>]*>\s*$",
                       re.IGNORECASE | re.MULTILINE)


PAGE_BREAK = "\f"


def clean_plaintext(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    # Keep page boundaries as form feeds so paragraphs can carry real
    # page numbers (ASCII filings mark every page with <PAGE>).
    text = _PAGE_MARKER.sub("\n\n" + PAGE_BREAK + "\n\n", text)
    text = _TAG_LINE.sub("\n", text)
    text = _RULE_LINE.sub("\n", text)
    text = _PAGE_NUMBER_LINE.sub("\n", text)
    return text


NBSP = " "


def _normalise_whitespace(text: str) -> str:
    text = text.replace(NBSP, " ").replace("​", "")
    # Normalise typographic quotes/dashes so one pattern set matches all eras.
    for src, dst in (("‘", "'"), ("’", "'"), ("“", '"'),
                     ("”", '"'), ("–", "-"), ("—", "-")):
        text = text.replace(src, dst)
    return text


@dataclass
class Paragraph:
    index: int
    start: int          # char offset in the normalised document text
    text: str
    page: int = 0       # 0 = unknown

    @property
    def end(self) -> int:
        return self.start + len(self.text)


@dataclass
class Document:
    """Normalised filing: full text plus paragraph index."""

    text: str
    paragraphs: List[Paragraph]
    source_format: str  # "html" | "text"
    pages_estimated: bool = True

    def slice(self, start_par: int, end_par: int) -> str:
        parts = [p.text for p in self.paragraphs[start_par:end_par]]
        return "\n\n".join(parts)

    def page_label(self, paragraph_index: int) -> str:
        """Human-readable page reference for a paragraph ("p. 28" / "~p. 28")."""
        if not (0 <= paragraph_index < len(self.paragraphs)):
            return ""
        page = self.paragraphs[paragraph_index].page
        if page <= 0:
            return ""
        return f"~p. {page}" if self.pages_estimated else f"p. {page}"


def _split_block(text: str, base_offset: int, page: int) -> List[Paragraph]:
    out: List[Paragraph] = []
    offset = 0
    for raw_block in re.split(r"\n\s*\n+", text):
        block = raw_block.strip()
        if block:
            # Re-flow hard-wrapped lines inside a paragraph.
            flowed = re.sub(r"\s*\n\s*", " ", block)
            flowed = re.sub(r"[ \t]{2,}", " ", flowed)
            out.append(Paragraph(index=0, start=base_offset + offset,
                                 text=flowed, page=page))
        offset += len(raw_block) + 1
    return out


def _split_paragraphs(text: str) -> List[Paragraph]:
    """Split into paragraphs; real page numbers assigned when the text
    carries form-feed page boundaries (ASCII filings)."""
    paragraphs: List[Paragraph] = []
    if PAGE_BREAK in text:
        offset = 0
        for page_no, segment in enumerate(text.split(PAGE_BREAK), start=1):
            paragraphs.extend(_split_block(segment, offset, page=page_no))
            offset += len(segment) + 1
    else:
        paragraphs = _split_block(text, 0, page=0)
    for i, p in enumerate(paragraphs):
        p.index = i
    return paragraphs


_STANDALONE_NUMBER = re.compile(r"^[SsAa]?-?(\d{1,3})$")
_CHARS_PER_PAGE = 3000  # conservative estimate for printed filing pages


def _assign_pages(paragraphs: List[Paragraph]) -> tuple[List[Paragraph], bool]:
    """Attach page numbers to paragraphs.

    Three strategies, best first:
    1. Form-feed markers (real ``<PAGE>`` breaks in ASCII filings).
    2. Standalone page-number paragraphs (financial printers leave the page
       number as its own block in HTML filings, e.g. a lone "28"); used when
       at least three appear in broadly increasing order.
    3. Character-count estimate (~3,000 chars per printed page).

    Returns (paragraphs, pages_estimated).
    """
    # 1 — real pages already assigned from form-feed boundaries
    if any(p.page for p in paragraphs):
        return paragraphs, False

    # 2 — standalone number paragraphs
    markers = []
    for p in paragraphs:
        m = _STANDALONE_NUMBER.match(p.text.strip())
        if m:
            markers.append((p.index, int(m.group(1))))
    increasing = sum(1 for (_, a), (_, b) in zip(markers, markers[1:]) if b > a)
    if len(markers) >= 3 and increasing >= (len(markers) - 1) * 0.7:
        marker_map = dict(markers)
        page = markers[0][1]  # pages before the first marker share its number
        for p in paragraphs:
            if p.index in marker_map:
                page = marker_map[p.index] + 1  # marker sits at page bottom
                p.page = marker_map[p.index]
            else:
                p.page = page
        return paragraphs, False

    # 3 — estimate from characters
    for p in paragraphs:
        p.page = 1 + p.start // _CHARS_PER_PAGE
    return paragraphs, True


def normalise(raw: str, content_hint: str = "") -> Document:
    """Turn a raw filing body into a :class:`Document`.

    ``content_hint`` may carry the URL or content type to help distinguish
    HTML from plain text; the content itself is inspected as well.
    """
    looks_html = ("<html" in raw[:4000].lower() or "<!doctype" in raw[:200].lower()
                  or raw.lstrip()[:1] == "<" or ".htm" in content_hint.lower()
                  or re.search(r"<(p|div|table|font|body)\b", raw[:6000], re.IGNORECASE))
    if looks_html:
        text = html_to_text(raw)
        fmt = "html"
    else:
        text = clean_plaintext(raw)
        fmt = "text"
    text = _normalise_whitespace(text)
    paragraphs, estimated = _assign_pages(_split_paragraphs(text))
    return Document(text=text, paragraphs=paragraphs, source_format=fmt,
                    pages_estimated=estimated)


# --- sentence utilities -----------------------------------------------------

_SENT_BOUNDARY = re.compile(
    r"(?<=[.!?])[\"')\]]*\s+"        # sentence-final punctuation (+ closers)
    r"(?=[\"'(\[]?[A-Z0-9])"         # next sentence starts with capital/digit
)
_ABBREV_END = re.compile(
    r"\b(?:Inc|Corp|Co|Ltd|L\.P|LLC|LLP|N\.A|U\.S|No|St|Mr|Ms|Dr|Jr|Sr|vs|etc|approx)\.$")
# A single capital letter before the full stop is an initial, not the end of
# a sentence: "J.P. Morgan", "Robert W. Baird & Co.", "A.G. Edwards".
_INITIAL_END = re.compile(r"(?:^|[\s(\"'.])[A-Z]\.$")
# ... unless the letter is a label that can end a sentence
# ("as set forth in Annex B. The opinion ...").
_LETTER_LABEL_END = re.compile(
    r"\b(?:Annex(?:es)?|Appendix|Exhibit|Schedule|Section|Article|Item|Part"
    r"|Class|Series|Tranche|Proposal|Note|Clause|Paragraph|Plan|Form)\s+[A-Z]\.$",
    re.IGNORECASE)


def _ends_mid_sentence(fragment: str) -> bool:
    if _ABBREV_END.search(fragment):
        return True
    return bool(_INITIAL_END.search(fragment)
                and not _LETTER_LABEL_END.search(fragment))


def split_sentences(paragraph: str) -> List[str]:
    """Pragmatic sentence splitter tuned for filing prose.

    Splits on sentence-final punctuation followed by a capitalised start,
    then re-joins fragments that ended with a known abbreviation
    ("Genesys Software Systems, Inc. (\"Genesys\")" stays together) or with
    an initial ("has agreed to pay J.P. Morgan a fee" is one sentence).
    """
    parts = _SENT_BOUNDARY.split(paragraph)
    merged: List[str] = []
    for part in parts:
        if merged and _ends_mid_sentence(merged[-1].rstrip()):
            merged[-1] = merged[-1].rstrip() + " " + part
        else:
            merged.append(part)
    return [p.strip() for p in merged if p.strip()]


def snippet(text: str, max_len: int = 420) -> str:
    text = text.strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rsplit(" ", 1)[0] + "…"
