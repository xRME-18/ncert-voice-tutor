"""End-to-end test without a human: real page, real voice call, fake microphone.

A pretend student (macOS text-to-speech) is played into headless Chrome as the
microphone. It waits for Tara's greeting, asks a question from later in the
chapter (a detour), then says it understood. The test then checks that Tara
answered, that the lesson tracker marked the detour, and prints the conversation.

macOS only (uses `say` and `afconvert`) and needs Google Chrome installed.
Start the server first, then:   uv run python scripts/smoke_test.py
"""

import argparse
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright

SCENARIOS = {
    # chapter id: (detour question, step title that question belongs to)
    "science-heat": ("How does the heat from the Sun reach us on Earth?", "Radiation"),
    "history-empires": ("Why did the Arabs come to India?", "Foreign invasions"),
}


def make_student_audio(path: Path, question: str) -> None:
    """Silence for the greeting, the question, a pause for the answer, then 'I understood'."""
    tmp = Path(tempfile.mkdtemp())
    parts = []
    for i, line in enumerate([question, "Okay, yes, I understood that."]):
        subprocess.run(["say", "-v", "Samantha", "-o", str(tmp / f"{i}.aiff"), line], check=True)
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@48000", "-c", "1", str(tmp / f"{i}.aiff"), str(tmp / f"{i}.wav")], check=True)
        with wave.open(str(tmp / f"{i}.wav")) as w:
            params, frames = w.getparams(), w.readframes(w.getnframes())
        parts.append(frames)
    silence = lambda secs: b"\x00\x00" * int(48000 * secs)
    with wave.open(str(path), "wb") as out:
        out.setparams(params)
        out.writeframes(silence(22) + parts[0] + silence(28) + parts[1] + silence(40))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chapter", default="science-heat", choices=list(SCENARIOS))
    ap.add_argument("--url", default="http://localhost:8765")
    ap.add_argument("--seconds", type=int, default=85, help="how long to let the lesson run")
    args = ap.parse_args()
    question, detour_step = SCENARIOS[args.chapter]

    wav = Path(tempfile.mkdtemp()) / "student.wav"
    make_student_audio(wav, question)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, args=[
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={wav}%noloop",
            "--autoplay-policy=no-user-gesture-required",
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
            status = page.text_content("#status") or ""
            if "error" in (page.get_attribute("#status", "class") or ""):
                break
            time.sleep(2)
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

    checks = {
        "no page errors": not errors,
        "tutor spoke at least twice": sum(w == "TARA" for w, _ in bubbles) >= 2,
        "student question was heard": any(w == "YOU " and len(t) > 10 for w, t in bubbles),
        f"tracker marked '{detour_step}' as answered early": any(l.startswith(detour_step) and "answered early" in l for l in path),
        "tracker flagged a skipped step": any("skipped" in l for l in path),
    }
    print("\n--- checks ---")
    for name, ok in checks.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    if errors:
        print("page errors:", errors)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
