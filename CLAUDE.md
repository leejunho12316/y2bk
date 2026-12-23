# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

y2bk is a Windows desktop app (PySide6) that turns Korean YouTube lectures into an EPUB: fetch the transcript, have Claude write and check a draft per video, then build the book in plain code. UI text, comments, docstrings and prompts are all in Korean.

## Commands

```
run.bat                                        # first run: creates .venv, installs packages, checks Claude Code login; then starts the app
.venv\Scripts\python.exe main.py               # run with a console (run.bat uses pythonw, which hides tracebacks)
.venv\Scripts\python.exe -m pytest -q          # all tests (a few seconds)
.venv\Scripts\python.exe -m pytest tests/test_epub.py::test_same_input_same_bytes_and_date_kept
```

`run.bat` repeats setup whenever `requirements.txt` differs from `.venv\setup_done.txt`. No linter or build step is configured.

Tests never call Claude or the network; both are replaced with fakes by monkeypatching. Window tests set `QT_QPA_PLATFORM=offscreen` before importing PySide6. Real Claude output (drafts, cover search) can only be checked from the running app, which uses the logged-in account's quota.

## Architecture

`core/` holds all logic and does not import Qt. `app/` holds the windows plus the workers that run `core/` off the main thread and report back through Qt signals.

### Book data

Each book is a folder under `library/` (gitignored user data) with a `book.json`, handled by `core/book.py`. The `toc` list is both the video list and the reading order. It mixes chapters and loose videos; a chapter becomes a book chapter and each video becomes one section. Files are named by video ID, so reordering never renames anything. `Book.load` upgrades older `book.json` shapes, so keep that working when the format changes. Deleted books move to `library/.trash`.

- Only the main thread writes `book.json`. Workers emit signals, and the window updates the book and saves.
- An open `BookWindow` holds the latest `Book`. `MainWindow` must get a book through `working_book()` before changing it, or it can overwrite that window's state with a stale copy.
- Paths stored in `book.json` are relative to the book folder, so the folder can be moved.

### Draft pipeline (`core/pipeline.py`)

`process_video` takes one video through transcript, Writer, backup, Checker and automatic verification. **The files on disk are the state**: each step is skipped if its output exists, which is how a stopped or failed video resumes. The status in `book.json` is mainly for display and for choosing what to run. Failures become status `보류` with a reason in `note`.

- `drafts/ID.md` containing a `<!-- 이어 쓰기 N -->` marker is unfinished, and is set aside and rewritten from the start. The same marker drives the progress display.
- If the review's verdict is `Writer 반환`, the next run sets the draft aside and writes a new one.
- `core/verify.py` parses the review file by its `판정:` line and the `> ` quotes under `수정 후 문장`. The section after `## 작성 메모` is cut from the EPUB. These formats, and the marker above, are defined in `prompts/*.md`, so change prompt and parser together.
- `core/transcript.py` spaces transcript requests 15 seconds apart across all threads because YouTube blocks bursts.

`BookWindow` starts one `PipelineRunner` per video and does its own queueing up to the book's concurrency setting.

### Running Claude (`core/claude_runner.py`)

Claude runs as `claude -p --safe-mode` with an explicit `--model` and tool list, in the book folder. `--safe-mode` keeps personal CLAUDE.md files, skills, hooks and MCP servers out, so output does not depend on whose computer it is. For the same reason prompts must be self-contained: `fill_prompt` replaces `@KEY@` placeholders and inlines `prompts/book_style.md`. `tests/test_portable.py` guards this.

Model, concurrency and section length are per-book settings, read with `book_settings(book)` in `core/settings.py`. `load_settings`/`save_settings` and the root `settings.json` are leftovers that the app no longer uses.

### EPUB (`core/epub_builder.py`)

Built without AI, and deterministic: the same drafts, table of contents, metadata and cover give a byte-identical file. The build date only changes when the content fingerprint saved in `book.json` changes. Avoid adding timestamps, random IDs or unordered iteration; any new input that affects the output must also go into `content_fingerprint`.

`build_epub` changes `book.meta["epub"]`, so the caller must save the book. Checking runs afterwards in `EpubCheckWorker`, which downloads epubcheck, and Java if none is found, into `tools/` on first use.

### Covers

`core/web_cover.py` has Claude search the web and write candidate images plus a text design to `cover_work/candidates.json`; the program then downloads, crops and draws the title. Every generated cover is kept in `covers/`, and the chosen one is copied to `cover.jpg`. If a book has no cover, building the EPUB draws one in code (`core/cover.py`) and marks it `cover_source: "generated"`; covers marked that way are redrawn on every build, all others are left alone.
