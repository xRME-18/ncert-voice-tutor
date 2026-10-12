"""The chapters the tutor can teach.

Each chapter is one NCERT PDF. ``steps`` is the lesson path, in teaching order:
every step starts at a heading in the PDF (``anchor``), except the first, which
starts at the top of the chapter. Everything from ``wrapup_anchor`` onward
(summary and end-of-chapter questions) is kept for the final quiz but is not a
step of its own.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    title: str
    anchor: str | None


@dataclass(frozen=True)
class Chapter:
    id: str
    title: str
    subject: str
    book: str
    pdf_code: str
    steps: tuple[Step, ...]
    wrapup_anchor: str
    teaching_style: str
    # Paragraphs starting with these phrases recap several steps at once. They stay in the
    # text Tara reads, but are left out of the tracker's matching so they don't pull
    # questions about one step towards another.
    recap_markers: tuple[str, ...] = ()

    @property
    def pdf_url(self) -> str:
        return f"https://ncert.nic.in/textbook/pdf/{self.pdf_code}.pdf"


CHAPTERS: dict[str, Chapter] = {
    c.id: c
    for c in (
        Chapter(
            id="science-heat",
            title="Heat Transfer in Nature",
            subject="Science",
            book="NCERT Class 7 Science, Curiosity, Chapter 7",
            pdf_code="gecu107",
            steps=(
                Step("Why some places are hot and others cold", None),
                Step("Conduction", "7.1 Conduction of Heat"),
                Step("Convection, and land and sea breezes", "7.2 Convection"),
                Step("Radiation", "7.3 Radiation"),
                Step("The water cycle", "7.4 Water Cycle"),
            ),
            wrapup_anchor="In a Nutshell",
            teaching_style=(
                "This is science. Teach cause and effect. Before explaining, often ask the "
                "student to predict what will happen, then explain why."
            ),
            recap_markers=("Let us wrap up",),
        ),
        Chapter(
            id="history-empires",
            title="Empires and Kingdoms: 6th to 10th Centuries",
            subject="History",
            book="NCERT Class 7 Social Science, Exploring Society: India and Beyond, Part 2, Chapter 3",
            pdf_code="gees203",
            steps=(
                Step("The big questions about this period", None),
                Step("Harshavardhana, the 'Great King of Kings'", "The ‘Great King of Kings’"),
                Step("The three-way struggle for Kannauj", "A Tripartite Struggle for Kannauj"),
                Step("Kashmir", "Kashmir"),
                Step("The Deccan and the far south", "The Deccan and Beyond"),
                Step("Life, trade and culture in this period", "Other Developments"),
                Step("Foreign invasions", "Foreign Invasions"),
            ),
            wrapup_anchor="Taking Stock",
            teaching_style=(
                "This is history. Tell it like a story about real people and places. Help the "
                "student connect causes and effects, and remember key names by linking each to a "
                "vivid detail from the chapter. Use names and dates exactly as the chapter gives them."
            ),
        ),
    )
}
