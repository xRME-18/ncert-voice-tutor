# Tara: an NCERT voice tutor for Class 7

Tara is a voice tutor for a Class 7 student. You pick a chapter and talk to her
out loud. She teaches the chapter step by step, checks understanding with a
question after each idea, and answers questions about **any part of the
chapter at any time**. When the student jumps ahead, a lesson tracker notes
which steps were answered early and which were skipped, and Tara offers to go
back to where the lesson left off. Questions the chapter doesn't cover, she
answers briefly from general knowledge, like a teacher would, then brings the
student back to the lesson.

Chapters included:

| Chapter | Book |
|---|---|
| Heat Transfer in Nature (5 steps) | NCERT Class 7 Science, *Curiosity*, Ch 7 |
| Empires and Kingdoms: 6th to 10th Centuries (7 steps) | NCERT Class 7 Social Science, *Exploring Society: India and Beyond* Part 2, Ch 3 |

The voice runs on your **ChatGPT subscription** through the Codex CLI login, so
there is no per-minute voice bill. OpenRouter is used only for small
embedding calls that power the lesson tracker, costing a fraction of a cent per
lesson.

## What you need

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python for you
- The [Codex CLI](https://developers.openai.com/codex/cli), logged in with a ChatGPT plan that includes Codex: run `codex login` and choose **Sign in with ChatGPT**
- An [OpenRouter API key](https://openrouter.ai/keys)
- Google Chrome (this is what has been tested)
- Headphones, so Tara doesn't hear herself

## Run it

```bash
git clone https://github.com/xRME-18/ncert-voice-tutor.git
cd ncert-voice-tutor
cp .env.example .env                 # then put your OpenRouter key in .env
uv sync
uv run python -m tutor.build         # one-time: downloads the two chapter PDFs from ncert.nic.in and prepares them
uv run python -m tutor.server        # then open http://localhost:8765
```

On the page, pick a chapter, type the student's name, press **Start lesson**,
and allow the microphone. Tara greets the student and starts teaching. You can
talk at any time, including while she is speaking. To use a different port, run
`PORT=9000 uv run python -m tutor.server`.

## How to test it

Things to try, and what should happen:

1. **Normal lesson.** Answer Tara's questions. She should explain one idea at a time and ask a real question after each, not just "does that make sense?".
2. **Ask about a later part.** For Science, try *"How does the heat from the Sun reach us?"* For History, try *"Why did the Arabs come to India?"* She should answer properly with an example and a check question, then, after you reply, offer to go back. In the **Lesson path** panel that step shows *answered early* and the steps in between show *skipped*.
3. **Say no to going back.** Say *"no, tell me more about this"*. She should follow your interest.
4. **Ask something the chapter doesn't cover.** Try *"How hot is the Sun?"* or *"Who built the Taj Mahal?"* She should answer correctly in a sentence or two, perhaps mention it's beyond the chapter, then link back and return to the lesson with a question. The lesson path should not change. For recent news or sports she should say her knowledge may be out of date.
5. **Get stuck.** Say *"I don't know"*. You should get a hint or a simpler example.
6. **Interrupt her** mid-sentence. She should stop and listen.
7. **Check facts.** For History, try *"Which dynasty built the Shore Temple?"* (the Pallavas). Every name and date should come from the chapter.

Open **Tutor notes (for testing)** under the lesson path to see the private
notes the tracker sends Tara: the current step, what was answered early, and
what was skipped.

### Automated test

`scripts/smoke_test.py` runs the real page in headless Chrome with a pretend
student speaking into a fake microphone. The student waits for the greeting,
asks a question from later in the chapter, says it understood, then asks
something the chapter doesn't cover. The script prints the conversation and
checks that Tara answered both questions and that the tracker marked only the
real detour. Tara's voice goes to a silent fake speaker, so test runs don't play
through your speakers. It needs
macOS, because it uses the built-in `say` voice. With the server running:

```bash
uv run python scripts/smoke_test.py                           # Science
uv run python scripts/smoke_test.py --chapter history-empires # History
```

## How it works

```
Browser (static/)  --WebRTC audio + events-->  ChatGPT realtime voice (gpt-live-1-codex)
      |                                                   ^
      | 1. offer SDP          2. creates the call with    |
      v                          your Codex login         |
Local server (tutor/server.py) ----------------------------
      ^
      | 3. each finished turn -> lesson tracker -> private notes back to Tara
```

- `tutor/build.py` downloads the PDFs, extracts clean text (dropping map labels and page furniture), splits it into lesson steps at the chapter's headings, and embeds it. The output is `data/<chapter>.json`.
- `tutor/prompts.py` holds Tara's persona and teaching method, plus the whole chapter text, which is her source of truth for anything it covers.
- `tutor/ledger.py` is the lesson tracker. It maps each turn to a step, tracks done, answered-early and skipped steps, and writes the notes. A question only counts as a detour once Tara's answer also matches that part of the chapter, so general-knowledge questions near a topic (like "Who was Ashoka?") don't move the path.
- `tutor/codex.py` starts the voice call using `~/.codex/auth.json`. Your login stays on the server and never reaches the page.
- `static/app.js` runs the call in the browser. The voice model sometimes hands a question off to the app (you'll hear "let me check that"), the way Codex's voice mode hands work to its coding agent. The page answers each hand-off by telling Tara to answer it herself, from the chapter if it covers it and from general knowledge if not.
- Tracker notes reach Tara when the student starts speaking, not the moment they're ready, because a note arriving while she waits makes her talk over the student's turn.
- `tutor/chapters.py` lists the chapters. To add one, give the PDF code from ncert.nic.in and the section headings, then rerun the build.

## Known limits

- The voice endpoint is the one the Codex CLI uses. It's private and marked alpha, so a Codex update could break it. Lessons count against your plan's Codex usage limits.
- If you see *"Codex login has expired"*, run `codex login` again.
- Tara's instructions, including the whole chapter, must stay under about 16,000 tokens. Both chapters fit; much longer chapters would need splitting.
- English by default. She switches to simple Hinglish only if the student speaks Hindi.
- This is a prototype for testing by adults. Before real children use it, it needs parental consent and privacy work (India's DPDP Act), and any commercial use of NCERT content needs NCERT's permission. The PDFs are downloaded at setup and are not stored in this repo.
