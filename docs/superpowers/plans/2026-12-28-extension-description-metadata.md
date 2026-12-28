# Extension Description Metadata Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Strip tachiyomix 1.7 fallback metadata from Suwayomi manga descriptions before card rendering and AI summaries while keeping raw descriptions untouched.

**Architecture:** Add a pure `suwayomi/description.py` parser for the known keiyoushi `MarkdownDescription` legacy format. Call it from `cards.clean_description` and `ai_service.manga_to_agent_dict`; it is idempotent and returns clean descriptions unchanged.

**Tech Stack:** Python 3.12, regex, pytest.

**Spec:** `docs/superpowers/specs/2026-12-28-extension-description-metadata-design.md`

## Global Constraints

- Do not mutate `Manga.description` at parse time.
- Parser must only strip the known generated metadata shapes; clean descriptions must pass through unchanged.
- Existing card HTML/whitespace/truncation behavior must remain intact.

## Review Focus

- A clean synopsis that happens to contain emoji or bold text should not be stripped unless it matches the exact fallback line/section shape.
- Metadata-only descriptions (no synopsis) should yield an empty synopsis, not raise or leak markers.
- Partial fallback sections (for example missing alt titles or links) must still parse independently.

---

### Task 1: Add description parser with unit tests

**Files:**
- Create: `suwayomi/description.py`
- Create: `tests/test_description.py`

**Interfaces:**
- Produces: `extract_synopsis(text: Any) -> str`

- [ ] **Step 1: Write failing tests** in `tests/test_description.py` for real sample, rating/stats headers, trailing extra info/alt titles/links, metadata-only, clean text unchanged, idempotence, CRLF, and non-leading emoji text preserved.
- [ ] **Step 2: Run tests and verify they fail because module/function is missing.**
- [ ] **Step 3: Implement `extract_synopsis` in `suwayomi/description.py`** using conservative line/paragraph matching of the fallback format.
- [ ] **Step 4: Run `tests/test_description.py` and verify all pass.**
- [ ] **Step 5: Commit parser and tests.**

### Task 2: Wire parser into cards and AI service

**Files:**
- Modify: `suwayomi/cards.py` — call `extract_synopsis` at the start of `clean_description`.
- Modify: `suwayomi/ai_service.py` — use `extract_synopsis` in `manga_to_agent_dict`.
- Test: `tests/test_cards.py`, `tests/test_ai_service.py`

**Interfaces:**
- Consumes: `extract_synopsis(text: Any) -> str` from Task 1.

- [ ] **Step 1: Add failing tests** for card synopsis and AI agent dict stripping extension metadata.
- [ ] **Step 2: Run targeted tests and verify failures.**
- [ ] **Step 3: Wire `extract_synopsis` into both call sites.**
- [ ] **Step 4: Run targeted tests and full unit suite; verify all pass.**
- [ ] **Step 5: Commit wiring and tests.**
