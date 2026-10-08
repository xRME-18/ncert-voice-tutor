"""Lesson tracker: knows where the student is on the lesson path.

The tutor follows the path, but the student can ask about any step at any time.
The ledger watches each finished turn, works out which step it is about (by
embedding similarity to the chapter text), and produces private notes for the
tutor: which step is current, what was answered early, what was skipped, and
when to offer going back to the path.
"""

import numpy as np

ON_TOPIC = 0.35  # below this, a turn is chit-chat or off-topic (off-topic questions score about 0.2)
DETOUR_MARGIN = 0.04  # a question must be clearly more about another step than the current one
ADVANCE_MIN = 0.40  # a tutor turn must be clearly about the next step to count as moving on
ADVANCE_MARGIN = 0.02


class Ledger:
    def __init__(self, lesson: dict, student_name: str):
        self.name = student_name or "the student"
        self.titles = [s["title"] for s in lesson["steps"]]
        self.status = ["current"] + ["todo"] * (len(self.titles) - 1)
        self.cursor = 0
        self.detour: int | None = None
        self.chunk_vectors = np.array([c["embedding"] for c in lesson["chunks"]], dtype=np.float32)
        self.chunk_steps = np.array([c["step"] for c in lesson["chunks"]])
        self.chapter_title = lesson["title"]

    # --- classification ---

    def step_scores(self, vector: np.ndarray) -> np.ndarray:
        sims = self.chunk_vectors @ vector
        return np.array([sims[self.chunk_steps == i].max() for i in range(len(self.titles))])

    # --- notes for the tutor ---

    def _step(self, i: int) -> str:
        return f"Step {i + 1}, {self.titles[i]}"

    def skipped(self) -> list[int]:
        reached = max(i for i, s in enumerate(self.status) if s != "todo")
        return [i for i in range(reached) if self.status[i] == "todo"]

    def state_text(self) -> str:
        def names(kind: str) -> str:
            items = [self._step(i) for i, s in enumerate(self.status) if s == kind]
            return "; ".join(items) or "none"

        skipped = "; ".join(self._step(i) for i in self.skipped()) or "none"
        return (
            f"LESSON STATE (private, never read aloud). Student: {self.name}. "
            f"You are on {self._step(self.cursor)}. Done: {names('done')}. "
            f"Answered early: {names('early')}. Skipped so far: {skipped}. Still to come: {names('todo')}."
        )

    def _note(self, event: str) -> dict:
        return {"channel": "commentary", "text": f"{self.state_text()} {event}"}

    def start_notes(self) -> list[dict]:
        greet = f"Greet {self.name} warmly by name" if self.name != "the student" else "Greet the student warmly and ask their name"
        return [
            self._note("The lesson is starting."),
            {
                "channel": "speakable",
                "text": (
                    f"Start the lesson now. {greet}, say in one short sentence that today's chapter is "
                    f"'{self.chapter_title}', and begin Step 1 with a curious question."
                ),
            },
        ]

    # --- updates ---

    def on_turn(self, role: str, vector: np.ndarray) -> list[dict]:
        scores = self.step_scores(vector)
        best = int(scores.argmax())
        if scores[best] < ON_TOPIC:
            return []
        return self._on_student(best, scores) if role == "user" else self._on_tutor(best, scores)

    def _on_student(self, s: int, scores: np.ndarray) -> list[dict]:
        if s in (self.cursor, self.detour) or scores[s] - scores[self.cursor] < DETOUR_MARGIN:
            return []
        if self.status[s] in ("done", "early"):
            return [self._note(
                f"{self.name} asked about {self._step(s)} again, which was already covered. "
                f"Answer it briefly, then carry on with {self._step(self.cursor)}."
            )]
        self.status[s] = "early"
        self.detour = s
        return [self._note(
            f"{self.name} just asked about {self._step(s)}, which comes at a different point in the lesson. "
            f"Answer it well now: explain simply with an example from the chapter, then ask one quick question "
            f"to check. Do not offer to go back yet. After {self.name} answers your check question, warmly offer "
            f"to go back to {self._step(self.cursor)}, where you left off."
        )]

    def _on_tutor(self, s: int, scores: np.ndarray) -> list[dict]:
        if self.detour is not None:
            if s == self.detour:
                return []
            if s == self.cursor:
                self.detour = None
                return []
        nxt = self.cursor + 1
        if s != nxt or scores[s] < ADVANCE_MIN or scores[s] - scores[self.cursor] < ADVANCE_MARGIN:
            return []
        self.status[self.cursor] = "done"
        heard_early = self.status[nxt] == "early"
        self.status[nxt] = "current"
        self.cursor, self.detour = nxt, None
        event = f"You have moved on to {self._step(nxt)}."
        if heard_early:
            event += f" {self.name} already heard part of this early, so recap it briefly and check understanding instead of teaching it all again."
        if nxt == len(self.titles) - 1:
            event += " This is the last step; after it, do the wrap-up quiz."
        return [self._note(event)]

    def snapshot(self) -> dict:
        return {
            "steps": [{"title": t, "status": s} for t, s in zip(self.titles, self.status)],
            "cursor": self.cursor,
            "skipped": self.skipped(),
        }
