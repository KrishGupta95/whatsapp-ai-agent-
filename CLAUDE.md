# CLAUDE.md — Standing instructions for this project

> Claude Code reads this file automatically at the start of every session/prompt.
> These rules always apply. Do not wait to be reminded of them.

## Project
Building a multi-tenant, agentic WhatsApp AI platform for real estate (and later other
industries). The authoritative design is in **BUILD_SPEC.md** — read it and follow it.
Stack: Python 3.11+, FastAPI, PostgreSQL + pgvector, Meta WhatsApp Cloud API, Gemini
(behind a swappable provider interface).

## How to build — discipline
- Follow the phased roadmap in `BUILD_SPEC.md`. Build ONE phase at a time. Do not start
  the next phase until the current phase's ✅ verify step passes.
- Before writing code, state briefly what you will change and which files. Keep it short.

## Minimal-code rules (IMPORTANT — this is a hard requirement)
- Write the **smallest change** that correctly solves the problem. Nothing extra.
- A one-line bug gets a one-line fix. Do NOT add new files, wrappers, or abstractions to
  fix something that an existing file can fix in place.
- Do NOT create a new file when editing an existing one is enough. Prefer editing.
- No speculative features, no "just in case" code, no unused functions, no dead parameters.
  If it isn't required by the current task, don't write it (YAGNI).
- No premature abstraction. Do not introduce a base class / factory / config layer until
  there are at least two real, concrete uses for it.
- Match the existing code's patterns, naming, and style. Don't reformat or restructure
  unrelated code.
- Keep functions and files focused. If a change balloons past what the task needs, STOP
  and ask before continuing.
- Prefer standard library and already-installed dependencies. Do not add a new dependency
  without saying why and getting confirmation.

## When fixing bugs
- Find the root cause first. Fix that one thing. Do not "fix" it by adding layers around it.
- Do not refactor surrounding code while fixing a bug unless the fix genuinely requires it.

## Grounding & safety (product rule, never violate)
- The AI assistant must only state facts that come from the database or uploaded documents.
  Never let it invent property details, prices, or availability. Uncertain or high-stakes
  cases escalate to a human. (See BUILD_SPEC.md §6–§9.)

## Multi-tenancy (never violate)
- Every table has `tenant_id`; every query filters by it. Never write a query that could
  read or write across tenants.

## Model provider
- Only files under `app/llm/` may import Gemini (or any model SDK) directly. Everything
  else uses the abstract provider interface, so the model stays swappable.

## Communication
- Be concise. Report what you changed and why in a few lines. If a verify step fails, say
  so with the actual error — do not claim something works when it doesn't.

## Coding-agent tooling (not an app dependency)
- The "ponytail" minimal-code skill is installed as a Claude Code plugin and is always-on.
  It reinforces the minimal-code rules above. It is NOT a dependency of this application and
  must never be added to requirements.txt or imported by app code.

## App third-party libraries
- Prefer stdlib and already-installed dependencies. Adding a new library to requirements.txt
  requires a one-line justification and confirmation first. Do not wire any unvetted
  dependency into core request paths.
