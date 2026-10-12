"""Lesson tracker: knows where the student is on the lesson path.

The tutor follows the path, but the student can ask about any step at any time,
or about things outside the chapter. The ledger watches each finished turn and
works out which step it is about by embedding similarity to the chapter text.

A student question that looks like another step is only counted as a detour
once Tara's answer confirms it: both the question and her answer must point to
the same step, strongly. Questions from outside the chapter often score close
to a step on their own ("Who was Ashoka?" sits near the chapter's history), but
Tara answers those from general knowledge, so her answer does not match the
chapter as strongly. The ledger then sends Tara private notes: which step is
current, what was answered early, what was skipped, and when to offer going
back to the path.
"""

import numpy as np

ON_TOPIC = 0.35  # a student turn below this is chit-chat or clearly outside the chapter
DETOUR_MARGIN = 0.04  # the question must lean clearly towards another step than the current one
DETOUR_MIN_COMBINED = 0.98  # question score + answer score on the same step (in-chapter >= 1.02, outside <= 0.92 when calibrated)
ADVANCE_MIN = 0.40  # a tutor turn must be clearly about the next step to count as moving on
ADVANCE_MARGIN = 0.02


class Ledger:
    def __init__(self, lesson: dict, student_name: str):
        self.name = student_name or "the student"
        self.titles = [s["title"] for s in lesson["steps"]]
        self.status = ["current"] + ["todo"] * (len(self.titles) - 1)
        self.cursor = 0
        self.detour: int | None = None
        self.pending: tuple[int, float] | None = None  # (step, question score) awaiting Tara's answer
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
        return self._on_student(scores) if role == "user" else self._on_tutor(scores)

    def _on_student(self, scores: np.ndarray) -> list[dict]:
        self.pending = None
        s = int(scores.argmax())
        if scores[s] < ON_TOPIC or s in (self.cursor, self.detour) or scores[s] - scores[self.cursor] < DETOUR_MARGIN:
            return []
        self.pending = (s, float(scores[s]))
        return []

    def _on_tutor(self, scores: np.ndarray) -> list[dict]:
        if self.pending is not None:
            step, question_score = self.pending
            self.pending = None
            if int(scores.argmax()) == step and question_score + scores[step] >= DETOUR_MIN_COMBINED:
                return self._confirm_detour(step)
            # Tara was answering a side question (often from general knowledge), not moving the lesson on.
            return []
        s = int(scores.argmax())
        if self.detour is not None:
            if s == self.detour:
                return []
            if s == self.cursor:
                self.detour = None
                return []
        nxt = self.cursor + 1
        if nxt >= len(self.titles) or s != nxt or scores[s] < ADVANCE_MIN or scores[s] - scores[self.cursor] < ADVANCE_MARGIN:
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

    def _confirm_detour(self, s: int) -> list[dict]:
        if self.status[s] in ("done", "early"):
            return [self._note(
                f"{self.name} asked again about {self._step(s)}, which was already covered, and you answered. "
                f"Carry on with {self._step(self.cursor)}."
            )]
        self.status[s] = "early"
        self.detour = s
        return [self._note(
            f"{self.name} asked about {self._step(s)}, which comes at a different point in the lesson, and you "
            f"have answered it. Do not offer to go back yet. After {self.name} answers your check question, "
            f"warmly offer to go back to {self._step(self.cursor)}, where you left off."
        )]

    def snapshot(self) -> dict:
        return {
            "steps": [{"title": t, "status": s} for t, s in zip(self.titles, self.status)],
            "cursor": self.cursor,
            "skipped": self.skipped(),
        }
