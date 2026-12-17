# The Prompt Ladder: "write backend code for a form", in 6 runs

FlyRank AI Fluency, Week 2. Track: **Backend AI Engineering**.
Model: Gemini `gemini-flash-lite-latest` via its OpenAI-compatible endpoint, `temperature=0`, one call per version,
all run on 2026-12-17 with [`run_ladder.py`](run_ladder.py). Every full output is in [`outputs/`](outputs/).

**How I judged outputs.** I didn't judge by eye. I extracted the code from each version and hit it with the same requests
([`measure/probe.py`](measure/probe.py)): one valid submit, a bad email, truncated JSON, a 20 KB body, a preflight from
`https://evil.example`, a POST from that origin, and a burst of 8. For the versions that wrote tests, I ran their tests.

> Honesty note: I ran this with an AI coding assistant (Claude Code) driving the script and the measurements. The
> choice of task and layers, and the conclusions, are mine to defend. Every number below comes from a real run.

## Scoreboard

| Run | Layer added (exactly one) | Out tokens | Language / stack | 20 KB body | Malformed JSON | Evil-origin preflight echoed? | Burst of 8 |
|---|---|---|---|---|---|---|---|
| baseline | none | 1133 | Node + Express + MongoDB | n/a (not runnable here) | n/a | `cors()`: any origin | n/a |
| v1 | clearer goal | 1598 | Node + Express + Prisma/Postgres | n/a | n/a | `origin: '*'` | n/a |
| v2 | real context | 1863 | **Python + FastAPI + sqlite3** | 200 (stored, no limit) | 422 (FastAPI default) | **yes** | 8 × 201 |
| v3 | output format | 1066 | same | 201 (no limit) | 422 | **yes** | 8 × 201 |
| v4 | constraints | 2278 | same | **413** | 422 ✗ (asked 400) | no | 4 × 201, 4 × **429** |
| v5 | verification requirements | 2861 | same | 413 | **400** | no | 4 × 200, 4 × 429 |
| (v6) | audience, tried and **removed** | 3716 | same | 413 | 422 ✗ | no | its own tests: **4 of 5 fail** |

## Baseline: `Write backend code for a form.`
**Output (excerpt):** *"I have chosen **Node.js with Express**… I will also use **MongoDB (with Mongoose)**…"*, followed by a
generic "Contact Us" form handler with `app.use(cors())`.
* **What changed in the prompt:** nothing; this is the lazy prompt.
* **What the output did:** it picked a whole stack for me (Node, Mongo, Joi), a different kind of form (contact, not
  signup), and opened CORS to every website on earth with one line, described as "enables CORS so your frontend can talk
  to this backend." None of it fits what I actually build.
* **What failed:** wrong language, wrong database, wrong form, unsafe CORS. Zero lines I could use.
* **Next:** say what the form is *for*, because it guessed "contact us."

## v1 + clearer goal: "…receives submissions from a newsletter signup form that is embedded on other people's websites"
**Output (excerpt):** *"you face two specific challenges: 1. CORS… 2. Spam/Bot Protection"*, then Express + Prisma with
`origin: '*'` and a note that whitelisting is "Optional."
* **What changed in the prompt:** one sentence of goal: what the form does and that it lives on *other people's* sites.
* **What improved in the output:** it suddenly understood the real problem. It named cross-origin and spam as the two
  challenges, stored *which site* each signup came from, and included the embed snippet. The goal sentence alone turned
  "a form handler" into "a widget backend."
* **What failed:** still Node/Postgres, and it called per-site origin checks "optional." For a multi-customer widget,
  that's the whole security model.
* **Next:** give it my real stack and the data model, so it stops inventing both.

## v2 + real context: Python 3.12, FastAPI, sqlite3, the exact JSON shape, tenants, allowed origins per widget
**Output (excerpt):** *"Dynamic CORS handling by querying the database to ensure the request's `Origin` header matches the
allowed domains for the target `widget_id`."*
* **What changed in the prompt:** one paragraph of context: stack, payload shape, the fact that each widget has its own
  allowed origins.
* **What improved in the output:** the first runnable answer. It used my stack, my payload, and a `widget_origins` table,
  and **a POST from `evil.example` really is rejected (403)**. The context layer did more than any other single layer.
* **What failed:** the summary claims origin checking, but CORS middleware is still `allow_origins=["*"]`, so the
  **preflight from `evil.example` is answered "allowed."** No size limit: the 20 KB body was accepted. No rate limit: 8/8
  burst submissions went through. Errors are FastAPI's 422.
* **Next:** the answer is long and wandering (1863 tokens of explanation around the code). Pin the format before
  adding more requirements, or I won't be able to compare versions.

## v3 + output format: "(1) 3-line summary, (2) ONE complete runnable file `main.py`, (3) the curl command. No other prose."
**Output:** exactly that: 3 lines, one file, one curl. 1066 tokens, down from 1863.
* **What changed in the prompt:** only the format instruction.
* **What improved in the output:** much easier to review and diff. Prose dropped by ~43%, and every version from here
  on is comparable.
* **What didn't help, or made it worse:** the format squeeze **cost behaviour**. The code shrank from 5.8 KB to 3.5 KB, and
  what fell out was the safety work. The comments went from 20 to 4, and a request with no `Origin` header now gets a 400
  instead of v2's 403. The bugs from v2 are all still there (wildcard preflight, no size limit, no rate limit). Asking for
  "less prose" was read as "less code." **This is the step that made things worse.**
* **Next:** state the safety requirements explicitly instead of hoping they appear.

## v4 + constraints: 413 over 16 KB; 400 JSON errors, never 500/HTML; preflight only for allowed origins; 5 per IP per 10 s → 429 + Retry-After; never store the raw IP
* **What changed in the prompt:** one paragraph of hard constraints, each with a number or a status code.
* **What improved in the output:** most constraints went from absent to working. **20 KB → 413**, **the evil-origin
  preflight is no longer echoed**, the burst got **429 + Retry-After** after the 4th request (the 5th counting the
  earlier valid one), and the IP is hashed with SHA-256 (no `ip` column in the database).
* **What failed:** "malformed JSON → **400**" was ignored: it still returns FastAPI's **422**. It *wrote* that it handles
  this, so a constraint stated is not a constraint met. It has no tests, so I only found this by probing.
* **Next:** make it prove each constraint, so ignored ones show up as failing tests instead of hiding.

## v5 + verification requirements: "pytest tests, one per constraint… list any constraint you could not satisfy… do not claim something works unless a test checks it"
* **What changed in the prompt:** one paragraph asking for tests and an honest "couldn't do" list.
* **What improved in the output:** the 400-not-422 constraint, missed in v4, is now met: malformed JSON → `400
  {"detail":"Malformed JSON"}`, bad email → 400. It wrote 6 tests. Running them: **5 pass, 1 fails**
  (`test_1_payload_size_limit: assert 400 == 413`), so the tests caught a real disagreement inside its own code. Its
  413 path works for a big JSON body in my probe, but its test builds the oversized body differently and hits the
  JSON check first.
* **What failed:** that failing test; and **a POST with no `Origin` header is now accepted (200)**, where v4 refused it.
  You could argue curl and server-to-server callers have no Origin, but it's a silent policy change nobody asked for.
* **Next:** I tried "audience" (below), and it is the change I reverted.

## Tried and reverted: + audience ("a junior intern who has never handled cross-origin requests; comment each non-obvious line")
* **What changed in the prompt:** only the audience paragraph.
* **What happened to the output:** it got 30% longer (3716 tokens) and *worse*. It moved `widget_id` into the URL path and
  then demanded the body match it, and **4 of its own 5 tests fail** (422 instead of 413 and 400, rate limit never hit,
  the privacy test can't find the row it just wrote). Writing for a beginner pulled attention from correctness. For
  code, the audience belongs in a separate "now explain this" prompt, not the build prompt. **Not kept.**

## The final prompt (reusable by anyone on the Backend track)

```text
Write backend code.

GOAL: <one sentence: what the endpoint does, who calls it, from where>
  e.g. "An endpoint that receives submissions from a newsletter signup form embedded on other people's websites, and stores them."

CONTEXT: <language + version, framework, database/driver, the exact request payload, the data model that matters>
  e.g. "Python 3.12, FastAPI, SQLite via sqlite3 (no ORM). Body: {"widget_id": str, "fields": {"email": str, "name": str?}}
  from a different origin than the API. Each widget belongs to one tenant and has a list of allowed origins in a widgets table."

CONSTRAINTS (each with a number or status code):
  - bodies over 16 KB → 413
  - malformed JSON and invalid fields → 400 with a JSON error body; never a 500 or an HTML page
  - CORS preflight answered only for the widget's allowed origins
  - 5 submissions per IP per 10 s → 429 + Retry-After
  - never store the raw IP
  - requests with no Origin header: <accept | reject>   ← decide it, or the model decides for you

OUTPUT FORMAT: (1) a 3-line summary of the design, (2) ONE complete runnable file main.py,
  (3) the exact curl command to test it. No other prose.

VERIFICATION: after the code, write pytest tests using FastAPI's TestClient, one per constraint,
  and list any constraint you could not satisfy and why. Do not claim something works unless a test checks it.

Then, before trusting it: RUN the tests yourself. (On this ladder the model's own tests caught 1 bug in v5.)
```

## What I'll do differently from now on
1. **Context beats everything else.** The stack + data model paragraph turned an unusable answer into a runnable one.
2. **A stated constraint is not a met constraint.** v4 described handling malformed JSON as 400 and returned 422. Only a
   probe caught it.
3. **Format and audience instructions are not free.** Each one changed *behaviour*, not only presentation, and both did
   damage. Put them last, and re-test after adding them.
4. **Ask for tests, then run them.** "Don't claim it works unless a test checks it" was the cheapest way to surface
   problems, but the model's tests can be wrong too.
