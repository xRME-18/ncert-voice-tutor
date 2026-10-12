"""Download the chapter PDFs and turn them into lesson files.

Run once before starting the server:  uv run python -m tutor.build

For each chapter this writes data/<chapter id>.json with the cleaned chapter text
split into lesson steps, plus embedded text chunks the lesson tracker uses to tell
which step a question or answer is about.
"""

import json
import re
import unicodedata
from pathlib import Path

import httpx
import pymupdf

from tutor.chapters import CHAPTERS, Chapter
from tutor.embed import EMBED_MODEL, embed_many

DATA = Path(__file__).resolve().parent.parent / "data"
PDF_DIR = DATA / "pdf"
HEADING_MIN_SIZE = 14.5  # section headings are 15-17pt; body text is 12pt
CHUNK_CHARS = 700
BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def download(chapter: Chapter) -> Path:
    path = PDF_DIR / f"{chapter.pdf_code}.pdf"
    if path.exists():
        return path
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    print(f"  downloading {chapter.pdf_url}")
    r = httpx.get(chapter.pdf_url, headers={"User-Agent": BROWSER_UA}, follow_redirects=True, timeout=300)
    r.raise_for_status()
    if not r.content.startswith(b"%PDF"):
        raise RuntimeError(f"{chapter.pdf_url} did not return a PDF (content-type {r.headers.get('content-type')})")
    path.write_bytes(r.content)
    return path


def _keep_span(span: dict) -> bool:
    """Drop map labels, running headers, page footers and bullet glyphs; keep body text and captions."""
    font, size = span["font"], span["size"]
    if "Wingdings" in font or font == "Arial":
        return False
    if size >= 9.95:
        return True
    # Small text: figure captions (serif) and the timeline (regular sans) are real content.
    return font.startswith("NotoSerif") or (font == "NotoSans-Regular" and size >= 8.9)


def _norm(text: str) -> str:
    # Ligature glyphs (fi, fl, ff...) often come out followed by a stray space ("ﬂ ame");
    # rejoin them before NFKC turns the glyph into plain letters.
    text = re.sub(r"([\ufb00-\ufb06])\s+(?=[a-z])", r"\1", text)
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def extract_blocks(pdf_path: Path) -> list[tuple[str, bool]]:
    """Paragraph-level blocks of cleaned text, flagged True when the block is a section heading."""
    blocks = []
    for page in pymupdf.open(pdf_path):
        for block in page.get_text("dict")["blocks"]:
            lines, is_heading = [], False
            for line in block.get("lines", []):
                spans = [s for s in line["spans"] if s["text"].strip() and _keep_span(s)]
                if not spans:
                    continue
                lines.append("".join(s["text"] for s in spans))
                if max(s["size"] for s in spans) >= HEADING_MIN_SIZE:
                    is_heading = True
            if not lines:
                continue
            text = ""
            for ln in lines:
                ln = ln.strip()
                text = text + ln if text.endswith("-") else f"{text} {ln}"
            text = _norm(text)
            if not text or re.fullmatch(r"[\d\s–-]+", text) or text.startswith("Reprint 20"):
                continue
            blocks.append((text, is_heading))
    return blocks


def split_steps(chapter: Chapter, blocks: list[tuple[str, bool]]) -> tuple[list[list[tuple[str, bool]]], list[str]]:
    """Group blocks into the chapter's lesson steps and the wrap-up section.

    Each step is a list of (paragraph, use_for_matching). Recap paragraphs are kept for
    Tara but not used for matching; a recap runs from its marker to the next heading or
    all-capitals box title (such as "FASCINATING FACTS").
    """
    anchors = [_norm(s.anchor).casefold() for s in chapter.steps[1:]]
    wrapup = _norm(chapter.wrapup_anchor).casefold()
    recap_markers = tuple(m.casefold() for m in chapter.recap_markers)
    steps: list[list[tuple[str, bool]]] = [[]]
    tail: list[str] = []
    in_wrapup = in_recap = False
    for text, is_heading in _split_at_markers(blocks, recap_markers):
        key = text.casefold()
        if is_heading and not in_wrapup:
            if key.startswith(wrapup):
                in_wrapup = True
            elif len(steps) <= len(anchors) and key.startswith(anchors[len(steps) - 1]):
                steps.append([])
        if is_heading or (text.isupper() and len(text) < 40):
            in_recap = False
        if recap_markers and key.startswith(recap_markers):
            in_recap = True
        if in_wrapup:
            tail.append(text)
        else:
            steps[-1].append((text, not in_recap))
    if len(steps) != len(chapter.steps):
        found = len(steps) - 1
        raise RuntimeError(
            f"{chapter.id}: matched only {found} of {len(anchors)} step headings; "
            f"next missing heading: {chapter.steps[found + 1].anchor!r}. Has the PDF changed?"
        )
    if not tail:
        raise RuntimeError(f"{chapter.id}: wrap-up heading {chapter.wrapup_anchor!r} not found")
    return steps, tail


def _split_at_markers(blocks: list[tuple[str, bool]], markers: tuple[str, ...]) -> list[tuple[str, bool]]:
    """A recap can start mid-paragraph; split such blocks so the recap begins its own block."""
    out = []
    for text, is_heading in blocks:
        cut = min((i for m in markers if (i := text.casefold().find(m)) > 0), default=-1)
        if cut > 0:
            out += [(text[:cut].strip(), is_heading), (text[cut:], False)]
        else:
            out.append((text, is_heading))
    return out


def chunk(paragraphs: list[str]) -> list[str]:
    out, cur = [], ""
    for p in paragraphs:
        if cur and len(cur) + len(p) > CHUNK_CHARS:
            out.append(cur)
            cur = ""
        cur = f"{cur} {p}".strip()
    if cur:
        out.append(cur)
    return [c for c in out if len(c) > 80]


def build(chapter: Chapter) -> dict:
    blocks = extract_blocks(download(chapter))
    steps, wrapup = split_steps(chapter, blocks)
    chunks = [(i, c) for i, paras in enumerate(steps) for c in chunk([p for p, match in paras if match])]
    vectors = embed_many([c for _, c in chunks])
    return {
        "id": chapter.id,
        "title": chapter.title,
        "subject": chapter.subject,
        "book": chapter.book,
        "source_pdf": chapter.pdf_url,
        "embed_model": EMBED_MODEL,
        "steps": [{"title": s.title, "text": "\n\n".join(p for p, _ in paras)} for s, paras in zip(chapter.steps, steps)],
        "wrapup_text": "\n\n".join(wrapup),
        "chunks": [
            {"step": i, "text": c, "embedding": [round(float(x), 5) for x in v]}
            for (i, c), v in zip(chunks, vectors)
        ],
    }


def main() -> None:
    DATA.mkdir(exist_ok=True)
    for chapter in CHAPTERS.values():
        print(f"{chapter.id}: {chapter.title}")
        lesson = build(chapter)
        out = DATA / f"{chapter.id}.json"
        out.write_text(json.dumps(lesson, ensure_ascii=False))
        for i, s in enumerate(lesson["steps"], 1):
            print(f"  step {i}: {s['title']:<45} {len(s['text']):>6,} chars")
        print(f"  wrap-up: {len(lesson['wrapup_text']):,} chars | {len(lesson['chunks'])} embedded chunks -> {out.name}")


if __name__ == "__main__":
    main()
