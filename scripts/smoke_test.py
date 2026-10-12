"""End-to-end test without a human: real page, real voice call, fake microphone.

A pretend student (macOS text-to-speech) is played into headless Chrome as the
microphone. It waits for Tara's greeting, then:
  1. asks about a later part of the chapter (a detour),
  2. says it understood,
  3. asks something the chapter does not cover.
The test checks that Tara answered both questions (the second from general
knowledge, not "the chapter doesn't cover that"), and that the lesson tracker
marked only the detour step as answered early.

macOS only (uses `say` and `afconvert`) and needs Google Chrome installed.
Start the server first, then:   uv run python scripts/smoke_test.py
"""

import argparse
import subprocess
import sys
import tempfile
import time
import wave
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import sync_playwright


@dataclass
class Scenario:
    detour_question: str
    detour_step: str  # step title the detour question belongs to
    outside_question: str  # not covered by the chapter
    outside_match: str  # words that identify the outside question in the transcript
    outside_keywords: tuple[str, ...]  # any of these in Tara's reply shows she really answered it


SCENARIOS = {
    "science-heat": Scenario(
        "How does the heat from the Sun reach us on Earth?", "Radiation",
        "Tara, I have another question. How hot is the Sun?", "hot is the", ("degree", "thousand", "million"),
    ),
    "history-empires": Scenario(
        "Why did the Arabs come to India?", "Foreign invasions",
        "Tara, I have another question. Who built the Taj Mahal?", "Taj Mahal", ("Shah Jahan",),
    ),
}

# (seconds of silence before the line, the line). Silence first lets Tara finish speaking.
def student_lines(sc: Scenario) -> list[tuple[float, str]]:
    return [(22, sc.detour_question), (28, "Okay, yes, I understood that."), (26, sc.outside_question)]


def make_student_audio(path: Path, lines: list[tuple[float, str]], tail_secs: float = 32) -> None:
    tmp = Path(tempfile.mkdtemp())
    rate = 48000
    frames = b""
    for i, (pause, line) in enumerate(lines):
        subprocess.run(["say", "-v", "Samantha", "-o", str(tmp / f"{i}.aiff"), line], check=True)
        subprocess.run(["afconvert", "-f", "WAVE", "-d", f"LEI16@{rate}", "-c", "1", str(tmp / f"{i}.aiff"), str(tmp / f"{i}.wav")], check=True)
        with wave.open(str(tmp / f"{i}.wav")) as w:
            params = w.getparams()
            frames += b"\x00\x00" * int(rate * pause) + w.readframes(w.getnframes())
    frames += b"\x00\x00" * int(rate * tail_secs)
    with wave.open(str(path), "wb") as out:
        out.setparams(params)
        out.writeframes(frames)


def reply_after(bubbles: list[tuple[str, str]], words: str) -> str:
    """Tara's first reply after the student turn that contains `words`."""
    for i, (who, text) in enumerate(bubbles):
        if who == "YOU " and words.lower() in text.lower():
            return next((t for w, t in bubbles[i + 1:] if w == "TARA"), "")
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chapter", default="science-heat", choices=list(SCENARIOS))
    ap.add_argument("--url", default="http://localhost:8765")
    ap.add_argument("--seconds", type=int, default=125, help="how long to let the lesson run")
    args = ap.parse_args()
    sc = SCENARIOS[args.chapter]

    wav = Path(tempfile.mkdtemp()) / "student.wav"
    make_student_audio(wav, student_lines(sc))
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, args=[
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={wav}%noloop",
            "--autoplay-policy=no-user-gesture-required",
            "--disable-audio-output",  # play Tara into a fake speaker: silent, and independent of the Mac's audio
        ])
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.url)
        page.select_option("#chapter", args.chapter)
        page.fill("#name", "Aarav")
        page.click("#start")
        t0 = time.time()
        while time.time() - t0 < args.seconds:
            if "error" in (page.get_attribute("#status", "class") or ""):
                break
            time.sleep(2)
        status = page.text_content("#status") or ""
        bubbles = page.eval_on_selector_all(".bubble", "els => els.map(e => [e.classList.contains('user') ? 'YOU ' : 'TARA', e.querySelector('.text').textContent])")
        path = page.eval_on_selector_all("#path li", "els => els.map(e => e.textContent)")
        notes = page.eval_on_selector_all("#notes li", "els => els.map(e => e.textContent)")
        page.click("#stop")
        browser.close()

    print(f"status: {status}\n\n--- conversation ---")
    for who, text in bubbles:
        print(f"{who}: {text}")
    print("\n--- lesson path ---")
    for line in path:
        print(f"  {line}")
    print("\n--- notes sent to the tutor ---")
    for n in notes:
        print(f"  {n[:220]}")

    outside_reply = reply_after(bubbles, sc.outside_match)
    early = [l for l in path if "answered early" in l]
    checks = {
        "no page errors": not errors,
        "student questions were heard": sum(w == "YOU " and len(t) > 10 for w, t in bubbles) >= 2,
        "Tara answered the detour question": bool(reply_after(bubbles, " ".join(sc.detour_question.split()[1:4]))),
        f"tracker marked only '{sc.detour_step}' as answered early": len(early) == 1 and early[0].startswith(sc.detour_step),
        "tracker flagged a skipped step": any("skipped" in l for l in path),
        "Tara answered the off-chapter question from general knowledge": any(k.lower() in outside_reply.lower() for k in sc.outside_keywords),
    }
    print("\n--- checks ---")
    for name, ok in checks.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    if errors:
        print("page errors:", errors)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
