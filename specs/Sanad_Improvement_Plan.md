# Sanad improvement plan (December 2026)

Status: `PROPOSED`. Drafted 2026-12-02, extended 2026-12-08, from the end-to-end review of `main` at f9019c3 (20 Nov 2026; no newer commit on 8 Dec).
Nothing here is approved. Each item follows the repository's rule (AGENTS.md): spec first, then a failing test named with its `TC-*` ID, then code.

## 0. Overview

### Why

The safety core works: the emergency gate, consent, the referral gate and the audit log are solid and tested (488 of 489 backend tests pass). The patient journey does not: in a browser walkthrough as a new user, the summary gave **no next step**. Only a case that a Mock Reviewer approves ever reaches guidance. The deployment on Vercel also adds avoidable latency, and there is no continuous deployment.

### Contents

| Section | What it fixes | New IDs | Approval needed |
|---|---|---|---|
| [1. Patient journey](#1-patient-journey-no-dead-ends) | Dead ends, missing guidance, long and technical screens | RF-31, RF-32, RF-33, CC-023, CC-024, T6.1 to T6.6 | Product; Clinical for RF-32 wording and limits |
| [2. Security hardening](#2-security-hardening) | Open CORS, missing headers, public API docs, default passwords, rate limits | RF-34, CC-025, T6.7 to T6.10 | Security |
| [3. PII masking](#3-pii-masking-before-any-model-call) | Names, dates of birth and family names that reach the model | Amends RF-27 (AC-27.9 to AC-27.16), CC-026, T6.11, T6.12 | Security, Product |
| [4. Tests and CI](#4-tests-and-ci) | Web tests not in CI, 5 failing web tests, no browser E2E, undeclared dependency | T6.13 to T6.17 | Tech Lead |
| [5. Latency on Vercel with Azure services](#5-latency-on-vercel-with-azure-services) | Functions far from the database and Azure, cold-start work, a new database connection per request | RF-35, CC-027, T6.18 to T6.24 | Tech Lead |
| [6. Continuous deployment on Vercel](#6-continuous-deployment-on-vercel) | No CD: deploys are manual and not gated on CI | T6.25 to T6.29 | Tech Lead |

The IDs continue from the current maximum in `specs/referal-flows/` (RF-30, CC-022, T5.12). Renumber on merge if another branch takes them first.

### Order of work

1. **Week 1 (no clinical input needed):** section 4 (CI first, so every later change is tested), section 6 (CD gated on that CI), section 2, the RF-33 UX fixes and the wellbeing display bug.
2. **Week 1, decision meeting:** Product and the clinical advisor settle BRD TBD-07 (which actions are pre-approved and skip review) to unblock RF-31. Without a clinical advisor, Product can approve a narrow version: generic education only, as PRD §11 allows.
3. **Week 2:** section 5 (measure first, then the region move and cold-start fixes), RF-31, section 3.
4. **When a clinical advisor is available:** RF-32 guidance copy and lab reference limits. Until then RF-32 ships with generic education copy only, marked `CLINICAL_TBD`.

### Rules this plan keeps

- No clinical rule, threshold, triage level or consent scope changes without a clinician sign-off. RF-32 only adds routing to education, never a conclusion.
- Unknown stays unknown (invariant 5). A missing test is never "normal".
- The backend decides (invariant 1). Every new release path is checked on the server.
- Emergency guidance stays first and reachable (invariants 3 and 4). No latency change may put the emergency check behind a network call.
- Nothing simulated looks real (invariant 6).
- Synthetic data only, in every environment, including preview deployments (invariant 9).

### Suggested owners

| Area | Owner | Support |
|---|---|---|
| Journey and UX (RF-31, RF-33) | Vinh | Đạt (copy), Trung (state machine) |
| No-test and lab guidance (RF-32) | Đạt | Clinical advisor, Hoàng (rules tests) |
| Security hardening (RF-34) | Trung | Dan |
| PII masking (RF-27 amendment) | Dan | Hoàng (evaluation set) |
| Tests and CI (T6.13 to T6.17) | Hoàng | Vinh (Playwright) |
| Latency (RF-35) | Trung | Dan (model calls) |
| Continuous deployment (T6.25 to T6.29) | Trung | Hoàng |

## 1. Patient journey: no dead ends

Status: `PROPOSED`. Requirements RF-31, RF-32, RF-33. Change control CC-023 (RF-31, RF-33), CC-024 (RF-32, `CLINICAL_TBD`). Tasks T6.1 to T6.6.

### Problem

Walkthrough on `main` (f9019c3), blank start, all answers "No", model disabled:

| # | What the user saw | Cause |
|---|---|---|
| 1 | Summary: "A next step is withheld until the required review is complete. Current status: PENDING_REVIEW." The API returns `next_step: null` with no risk signal fired. | Every draft goes through `SEND_FOR_REVIEW`. The `ASSESSING → REPORT_RELEASED` edge for approved education-only content exists in `cases/state_machine.py` but no endpoint uses it (API design gap G9, TBD-07 undecided). |
| 2 | A user who answered "No" to "Have you had a semen test before?" gets no advice on what to do next. | `semen_analysis_done` is collected but no rule reads it. The default action `NEEDS_MORE_INFORMATION` shows no guidance. |
| 3 | Lab values are stored but never judged. | `DRAFT-LAB-BELOW-REF-01` in `rules/triage.draft-0.1.json` has `reference_lower_limits: {}`. Only concentration = 0 fires a rule. |
| 4 | A user with one or two tests is not told what is missing. | No completeness check for the semen panel. |
| 5 | `/tracking` shows "STATE: PENDING_CLINICIAN_REVIEW" and Refresh, with no time estimate and nothing to do. | Copy and screen design. |
| 6 | "Not now" on review consent ends with a printable summary only. | No education fallback on this branch. |
| 7 | Submit is disabled with no reason; the enabling checkbox is at the bottom of a page about 5,000 px tall. | `ReviewProfileScreen.tsx`. |
| 8 | Review page shows `false`, `NONE`, `PATIENT_REPORTED`; BMI under "Reproductive concern"; smoking under health history while "Lifestyle" says none. | Raw concept values and section mapping in `reviewFlowModel.ts`. |
| 9 | The user must know his BMI and body fat percentage. | `Q-BMI` asks for the number. |
| 10 | Wellbeing answers given as "No" in chat show "Not answered" on the review page; the API stores `NO`. | Review page reads a different source. **Bug.** |
| 11 | Two progress bars disagree ("3 / 9" and "2 of 7"); patient screens show `sudden_severe_scrotal_pain`, `emergency-draft-0.1`, `CLINICAL_TBD`, `J2 · RF-16`, `CLAIM-DRAFT-BMI-CONTEXT-01`. | Developer labels in patient views. |
| 12 | "Nothing has been sent anywhere. This runs locally on your device." and "Lab values cross-referenced" with no labs. | Static copy on the submit screen. Both statements are false. |
| 13 | No "why we ask", no glossary, no help page. | Not built. |

### RF-31 Release education-only guidance without review

Parent: PRD §4.7 (`ASSESSING → REPORT_RELEASED`, approved education-only content), BRD TO-BE flow ("Approved generic education only → Permitted guidance"), API design G9, TBD-07.

A draft whose rule-floor action is `EDUCATION` or `NEEDS_MORE_INFORMATION`, and that has no emergency, priority-review or specialist signal, is released to the patient without clinician review. The release shows only pre-approved generic education. Any SPECIALIST or PRIORITY_REVIEW action still requires review.

| ID | Acceptance criterion |
|---|---|
| AC-31.1 | `POST /cases/{id}/assess` on a draft whose rule floor is `EDUCATION` or `NEEDS_MORE_INFORMATION` moves the case `ASSESSING → REPORT_RELEASED` through the existing edge. The transition is checked on the server. |
| AC-31.2 | A draft with any rule action at or above `SPECIALIST`, or any emergency signal, never takes this path, whatever the model proposed. |
| AC-31.3 | The released summary shows a `next_step` from an allow-listed set of education keys only (`EDU-*`, defined in RF-32). No free model text appears in `next_step`. |
| AC-31.4 | The summary says "General guidance, not reviewed by a clinician" and keeps "Screening, not diagnosis". |
| AC-31.5 | The user can still ask for a review from the released summary (`clinician_review` consent), which follows the existing review path. |
| AC-31.6 | Unknown, declined and not-asked items stay listed as limits; they never make the case lower risk (invariant 5). |
| AC-31.7 | Audit records `REPORT_RELEASED_EDUCATION_ONLY` with rule versions, no text. |

Decision needed before code: BRD TBD-07 ("which actions need clinician approval, which are pre-approved") is owned by Product and the clinical advisor. They close it with this rule or a narrower one.

### RF-32 Guidance for men without tests or with partial tests

Parent: PRD-FR-04, PRD-FR-12, BR-15. All copy and every number here is `CLINICAL_TBD` until a clinician signs it.

| ID | Acceptance criterion |
|---|---|
| AC-32.1 | `semen_analysis_done = NO`, with no specialist or emergency signal, gives education key `EDU-NO-TEST`: what a semen analysis is, how to prepare, where to ask (primary care or a mock directory entry labelled Mock), and when to see a doctor sooner. |
| AC-32.2 | `semen_analysis_done = UNKNOWN` or `DECLINED` gives the same key, phrased as "if you have not had one". |
| AC-32.3 | A case with some but not all panel tests (catalogue `lab-tests.draft-0.1.json`) lists each missing test as a limit with code `LAB_TEST_NOT_PROVIDED` and gives `EDU-PARTIAL-LABS`. It never treats a missing test as normal. |
| AC-32.4 | Reference lower limits for `DRAFT-LAB-BELOW-REF-01` are filled only from a signed source (for example the WHO 2021 manual) with a change-log entry and a clinician approver. Until then the rule stays empty and the start page stops advertising WHO thresholds. |
| AC-32.5 | Once limits are signed, a value below a limit gives `PRIORITY_REVIEW` or `SPECIALIST` as the clinician decides, and always goes to review (RF-31 never releases it). |
| AC-32.6 | Every `EDU-*` text lives in a versioned copy catalogue, not in components, so a clinician can review one file. |

### RF-33 Shorter, plainer intake and review screens

No clinical change. Product approval only.

| ID | Acceptance criterion |
|---|---|
| AC-33.1 | BMI: ask height (cm) and weight (kg); the server computes BMI. Typing BMI directly stays available behind "I know my BMI". "Not sure" is offered first. |
| AC-33.2 | Body fat percentage is optional and offers "Not sure" first. |
| AC-33.3 | Every question has a one-line "Why we ask" from the copy catalogue. |
| AC-33.4 | Review page: items answered in chat are collapsed and marked "Answered in chat"; values show human labels ("No", "None"), never `false` or `NONE`; source shows "You told us", never `PATIENT_REPORTED`. |
| AC-33.5 | Review page sections follow the catalogue sections: BMI and body fat under Lifestyle, smoking under Lifestyle. |
| AC-33.6 | The acknowledgement checkbox sits directly above Submit. While Submit is disabled, a line says why. |
| AC-33.7 | Wellbeing answers saved in chat show their saved value on the review page (bug fix, test first). |
| AC-33.8 | One step list across the app. Patient screens show no rule IDs, catalogue versions, `RF-*`, `J*` or `CLINICAL_TBD`; those move to a "For testers" panel shown only in demo mode. |
| AC-33.9 | The submit screen says "Your answers are checked by the Sanad service for this session" and shows only the checks that ran (no lab line without labs). |
| AC-33.10 | `/tracking` while pending review says what is happening, the expected review time from config, what the user can do meanwhile (education, emergency link), and in demo mode a link "Open the Mock Reviewer". |
| AC-33.11 | "Not now" on review consent offers `EDU-*` guidance and "Save my summary". |
| AC-33.12 | A "How Sanad works" page, linked from every step: what happens to answers, what the user gets, what Sanad never does. |

### Tasks

| Task | Work | Depends on |
|---|---|---|
| T6.1 | Close BRD TBD-07 (Product, clinical advisor); update PRD mapping, product spec §5, API design G9, change log (CC-023) | Decision meeting |
| T6.2 | RF-31 server path and tests TC-31.1 to TC-31.7 | T6.1 |
| T6.3 | RF-32 education keys and copy catalogue, tests TC-32.1 to TC-32.3, TC-32.6; AC-32.4/32.5 wait for clinician | Clinical advisor for final copy |
| T6.4 | RF-33 intake changes (AC-33.1 to AC-33.3) | — |
| T6.5 | RF-33 review page and wellbeing bug (AC-33.4 to AC-33.7) | — |
| T6.6 | RF-33 copy, progress, tracking, help page (AC-33.8 to AC-33.12) | T6.3 for `EDU-*` keys |

### Done when

A Playwright run (T6.15) passes for four users: no test, partial labs, "Not now" on review, and a reviewed specialist case. Each ends on a screen with a next step the user can act on.


## 2. Security hardening

Status: `PROPOSED`. Requirement RF-34. Change control CC-025 (Security approver). Tasks T6.7 to T6.10.

### What is already good

Keep these; add tests if any is missing.

- Patient tokens: 256-bit, stored as SHA-256, 24-hour TTL, every route checks the token owns the case and answers 404 otherwise.
- Staff login: passwords from env or Key Vault, `hmac.compare_digest`, 8-hour tokens.
- Consent, approval and the referral gate are checked on the server at action time; `evaluate_gate` is the only path that creates a referral.
- Input: Pydantic models with `extra="forbid"`, 256 KB profile limit, 5 MiB streamed OCR limit, file type from magic bytes.
- Logs: audit holds type codes and counts only; Langfuse off by default and content-free; nginx access log off.
- Model: off by default, called only after the safety gate and guardrail, output validated, 20 calls per case.

### Gaps found (29 Nov 2026)

| # | Gap | Evidence | Severity |
|---|---|---|---|
| 1 | CORS accepts any origin with credentials | `main.py`: `allow_origins=["*"]`, `allow_credentials=True`. A request with `Origin: https://evil.example` got that origin echoed with `access-control-allow-credentials: true`. | High |
| 2 | No security headers | API responses carry only `cache-control`. `vercel.json` sets only `Cache-Control`. nginx template has none. | High |
| 3 | Default demo passwords | `run.sh` defaults reviewer and facility passwords to `123456`, Langfuse to `12345678`, and prints them. | High |
| 4 | Public API docs | `/api/docs` and `/api/openapi.json` answer 200. The nginx block that hides them is commented out. | Medium |
| 5 | Rate limit not shared | `auth/rate_limit.py` keeps counters in process memory; each Vercel instance has its own. Only `POST /cases` and `/auth/login` are limited. | Medium |
| 6 | Session token in `sessionStorage` | Readable by any injected script. No CSP to reduce that risk. | Medium |
| 7 | Trust of forwarded IP | nginx `set_real_ip_from 0.0.0.0/0`. | Low |
| 8 | Two shared staff accounts, no MFA | Acceptable for a mock; not for a pilot. | Low (prototype) |
| 9 | Model data location | Azure OpenAI Global deployments may process text outside the UAE. | Medium for a pilot |

### RF-34 Deployment hardening

| ID | Acceptance criterion |
|---|---|
| AC-34.1 | CORS allows only origins listed in `SANAD_ALLOWED_ORIGINS` (comma-separated). Empty means same-origin only. A foreign `Origin` gets no `access-control-allow-origin` header. |
| AC-34.2 | Every API and web response carries: `Content-Security-Policy` (`default-src 'self'`, no inline script, `frame-ancestors 'none'`), `Strict-Transport-Security` (HTTPS deployments), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy` denying camera, microphone and geolocation (invariant 13). Set in `vercel.json`, the nginx template and an API middleware. |
| AC-34.3 | With `SANAD_ENV` other than `local`, the API refuses to start if a staff password is empty, shorter than 16 characters, or one of a deny list (`123456`, `12345678`, `password`, `changeme`). `run.sh` generates random passwords locally and never prints secrets. |
| AC-34.4 | With `SANAD_ENV` other than `local`, `/api/docs`, `/api/redoc` and `/api/openapi.json` return 404. |
| AC-34.5 | Rate limits use a shared store when `SANAD_RATE_LIMIT_URL` is set (for example Redis); the in-memory limiter stays for local use. Limits also cover `POST /chat/interpret`, `POST /profile/document`, `POST /review-requests` and `POST /mock-referral`. |
| AC-34.6 | nginx trusts `X-Forwarded-For` only from the ingress range given in `TRUSTED_PROXY_CIDR`. |
| AC-34.7 | A test fails if any route returns a stack trace, file path or SQL text in an error body. |
| AC-34.8 | Pilot gate (not demo): staff sign in with individual accounts (Entra ID or equivalent) and MFA; the model runs on a UAE-region deployment or locally. Recorded as an exit criterion, not built now. |

Option for AC-2 and gap 6: move the patient token to an `HttpOnly; Secure; SameSite=Strict` cookie. This changes the API contract and the session restore flow, so it is a separate decision (OD to open), not part of RF-34.

### Tasks

| Task | Work |
|---|---|
| T6.7 | AC-34.1, AC-34.4, AC-34.7 in `main.py` and settings; TC-34.1, TC-34.4, TC-34.7 |
| T6.8 | AC-34.2 headers in `vercel.json`, `apps/web/nginx/default.conf.template`, API middleware; TC-34.2 checks each header on the API and on `index.html` |
| T6.9 | AC-34.3 startup check and `run.sh` change; TC-34.3 |
| T6.10 | AC-34.5 shared limiter and extra limits, AC-34.6 nginx; TC-34.5, TC-34.6 |

### Done when

A security smoke script (T6.16, section 4) run against the deployed URL shows: foreign origin refused, all headers present, docs hidden, login rate limited across two parallel clients.


## 3. PII masking before any model call

Status: `PROPOSED`. Amends RF-27 with AC-27.9 to AC-27.16. Change control CC-026 (Security, Product). Tasks T6.11 and T6.12.

### Current behaviour

`apps/api/sanad_api/chat/guardrail.py`:

- `check()` **blocks** emails, phone and long ID numbers, "ID/MRN/Emirates ID" plus a number, street addresses, and any non-English text.
- `redact()` replaces numeric full dates with `[DATE]` and capitalised names after cue phrases ("my name is", "Dr", "Mr") with `[NAME]`.
- 32 redaction tests pass.

Other paths are safer by design: OCR returns only catalogued lab fields and stores no file; the JSON profile is schema-bound (free text only in short fields such as `reference_source`, 64 characters).

### Probe results (synthetic, 29 Nov 2026)

| Input | Sent to the model as | Leak |
|---|---|---|
| My name is Ahmed Al Mansoori and I am 34 | My name is [NAME] and I am 34 | No |
| my name is ahmed al mansoori | my name is [NAME] al mansoori | Family name |
| I'm Ahmed, 34 years old | unchanged | Name |
| This is Khalid Hassan from Al Ain | unchanged | Name |
| I was born on 12 March 1990 | unchanged | Date of birth |
| My wife Fatima and I have tried for 2 years | unchanged | Spouse name |
| I work at ADNOC as a pilot | unchanged | Employer and job |
| Dr Khan at Cleveland Clinic Abu Dhabi said my count was low | Dr [NAME] at Cleveland Clinic Abu Dhabi … | Facility |
| email ahmed.m at gmail dot com | unchanged | Obfuscated email |
| Call me at 050 123 4567 | blocked; `redact` also turns "at" into `[NAME]` | False positive |
| اسمي أحمد | blocked (language) | None, but Arabic users cannot type |

8 of 20 probes leaked something to the model.

### Amendments to RF-27

| ID | Acceptance criterion |
|---|---|
| AC-27.9 | Names after "I'm", "I am", "this is", "call me" (one or more words, any case) are redacted. Lowercase multi-word names after a cue are redacted whole. |
| AC-27.10 | Names after relation words (wife, husband, son, daughter, brother, sister, father, mother, friend) are redacted. |
| AC-27.11 | Written-out dates ("12 March 1990", "March 12, 1990", "born in 1990") are redacted to `[DATE]`; ages and durations ("34", "2 years") are kept, because the questions need them. |
| AC-27.12 | Obfuscated emails ("name at gmail dot com") and handles ("@name") are blocked like emails. |
| AC-27.13 | Employer, job title and named facilities are redacted to `[ORG]` and `[FACILITY]`. The chat prompt asks users not to share them. |
| AC-27.14 | After the patterns, a local named-entity recognizer (for example Microsoft Presidio with a small spaCy model, offline, no network) runs on the text. A detected person name blocks the message with `TEXT_CONTAINS_IDENTIFIER` rather than being guessed at. If the recognizer is not installed, the model call is refused, never sent unscanned. |
| AC-27.15 | The "at" false positive is fixed: a cue word followed by a lowercase function word is not a name. |
| AC-27.16 | An evaluation set of at least 200 synthetic messages (names, dates, relations, workplaces, addresses, IDs, emails, and clean clinical text) runs in CI. `pii_leaks` must be 0 and `false_block_rate` is reported. Audit and logs record redaction type codes only. |

Arabic: keep blocking Arabic free text until an Arabic recognizer and Arabic emergency words exist. The structured questions and buttons stay usable in Arabic once translated (section 1, AC-33.8 and the Arabic task).

### Tasks

| Task | Work |
|---|---|
| T6.11 | Write the probe table as failing tests first (TC-27.9 to TC-27.15), then the pattern changes |
| T6.12 | Local recognizer behind an interface, the 200-message set and the CI gate (TC-27.16) |

### Done when

All probes in the table above pass with no leak, the CI gate shows `pii_leaks = 0`, and the clean-text false block rate is reported in the scorecard.


## 4. Tests and CI

Status: `PROPOSED`. Tasks T6.13 to T6.17. Tech Lead approval. Do this first: every other section of this plan depends on it.

### Current results (29 Nov 2026)

| Suite | Result | Problem |
|---|---|---|
| Backend `pytest` | 489 collected: 488 pass, 1 skipped | `numpy` is imported by the OCR straightening code but not declared in `apps/api/pyproject.toml`; one test fails when Tesseract is installed without it. |
| Web `npm test` | 26: 21 pass, 5 fail | TC-08.2, TC-08.3 (reviewer banner and evidence status), TC-13.1 (facility banner), TC-13.5 (mock appointment wording), TC-14.6 (same delayed-flag text on both screens). `web.yml` runs build and lint only, so CI does not see these. |
| Browser E2E | None | The dead ends in section 1 were found by hand; no test walks the journey. |
| Dependency audit | None | No `pip-audit`, `npm audit` or Dependabot. |

### Tasks

| Task | Work | Done when |
|---|---|---|
| T6.13 | Declare `numpy` in `apps/api/pyproject.toml` (OCR extra or core, whichever the OCR import path needs). | Fresh `pip install -e ".[dev]"` then `pytest` passes with Tesseract installed. |
| T6.14 | Add `npm test` to `.github/workflows/web.yml`. Fix the 5 failing tests by restoring the spec wording in `ClinicianPortal.tsx`, the Mock Facility screen and the tracking screen, or change the spec first if the wording should change. | Web CI runs tests; 26 of 26 pass. |
| T6.15 | Playwright E2E in `apps/web/e2e/`, against the API with the model disabled, for: (1) emergency "Yes" reaches the emergency page; (2) new user with no semen test; (3) partial labs; (4) "Not now" on review; (5) specialist case reviewed and approved, through referral gate and Mock Facility; (6) Quick Exit leaves no answers in browser storage. Tests 2 to 4 are expected to fail until section 1 is done; mark them `fixme` with the RF ID. | Runs in CI on every PR; screenshots kept as artifacts. |
| T6.16 | Security smoke script `scripts/security-smoke.sh` for section 2: foreign origin, headers, hidden docs, login rate limit. Runs in CI against the local server and by hand against the deployed URL. | Script exits non-zero on any failed check. |
| T6.17 | `pip-audit` and `npm audit --audit-level=high` in CI; Dependabot for `pip`, `npm` and GitHub Actions. | CI fails on a known high-severity vulnerability. |

### Rules

- Each new test is named with its `TC-*` ID so the traceability check finds it.
- E2E tests use synthetic fixtures only and never call a hosted model.
- Never weaken or delete a safety test to make a change pass (AGENTS.md).

## 5. Latency on Vercel with Azure services

Status: `PROPOSED`. Requirement RF-35. Change control CC-027. Tasks T6.18 to T6.24. Owner: Tech Lead.

### Current request path

Read from `vercel.json`, `api/index.py`, `apps/api/sanad_api/db.py`, `main.py`, `DEPLOYMENT.md` and `specs/vercel-guide.md`:

1. The browser loads the static app from Vercel's CDN. This part is fast.
2. Every `/api/*` call is rewritten to one Python function, `api/index.py`. `vercel.json` sets no `regions`, so the function runs in Vercel's default region, `iad1` (Washington, D.C.).
3. On a cold start the function:
   - imports FastAPI and SQLAlchemy (about 1.0 s measured locally with a warm disk, 6.0 s with a cold one);
   - reads 4 secrets from Azure Key Vault **one after another**, each after `DefaultAzureCredential` gets a token;
   - runs `create_app()`, which loads the catalogues and calls `Base.metadata.create_all(engine)`, so it checks 19 tables in Postgres (0.6 s locally on SQLite; more on a remote database).
4. Each request opens a **new** Postgres connection: on Vercel, `db.py` uses `NullPool` against the Supabase transaction pooler (port 6543). A new TLS connection costs several round trips before the first query.
5. Typed chat answers may call Azure OpenAI (12 s timeout), authenticated with the key from Key Vault or with Entra ID.

The Supabase, Key Vault and Azure OpenAI regions are not in the repository. **The biggest cost is distance:** a function in Washington talking to Azure in the UAE, or to a database in another region, pays that distance on every round trip, and steps 3 and 4 make many round trips.

What is already good: `openai`, `langfuse` and `rapidocr` are imported lazily, only when used; the web app loads screen data with `Promise.all` in most places.

### RF-35 Latency fixes

| ID | Acceptance criterion |
|---|---|
| AC-35.1 | **Measure first.** Every API response carries a `Server-Timing` header with `cold`, `kv`, `db` and `model` durations (milliseconds only, no content). A script (T6.18) runs the J1 flow 20 times against a deployment and reports p50 and p95 per endpoint, cold and warm. This is also T-47. |
| AC-35.2 | **Co-locate.** The function region, the Postgres database and the Azure OpenAI deployment are in the same region or the nearest pair. `vercel.json` sets `"regions": ["<code>"]`. Hobby allows one function region. |
| AC-35.3 | **No Key Vault on the request path.** Either the 4 secrets move to Vercel environment variables marked Sensitive (simplest), or `api/index.py` fetches them in parallel with an explicit `ClientSecretCredential`. Either way the fetch happens once per instance, and a failed fetch is logged by name only. |
| AC-35.4 | **No schema work at start-up in deployed environments.** With `SANAD_SCHEMA_INIT=skip`, `create_app()` does not call `create_all`. The schema is created by a migration step in the deploy pipeline (section 6, T6.27). Local runs keep today's behaviour. |
| AC-35.5 | **Reuse connections.** With Fluid compute on, the engine on Vercel uses a small pool (`pool_size=2`, `max_overflow=2`, `pool_pre_ping=True`, `pool_recycle=300`) instead of `NullPool`, still through the transaction pooler and still with `prepare_threshold=None`. If tests show stale connections, fall back to `NullPool`. |
| AC-35.6 | **Fluid compute on** for the project (`"fluid": true` in `vercel.json`, or the dashboard). It is the default for projects created after 23 April 2025, lets one Python instance serve several requests and pre-warms production deployments. Any in-process state (the rate limiter) is reviewed for concurrent use. |
| AC-35.7 | **Model calls stay off the critical path.** No model call happens before the emergency check (unchanged). A model call uses a small `max_tokens`, and the UI shows a typing indicator; a timeout falls back to the static form as today. |
| AC-35.8 | **Smaller first load.** The Mock Reviewer and Mock Facility screens load with `React.lazy`, so patients do not download them. The 494 KB main bundle (131 KB gzipped) is re-measured after the change. |
| AC-35.9 | **No sequential fetches on refresh.** `TrackingScreen.tsx` refresh calls `getTracking` and `getCaseState` with `Promise.all`, as its first load already does. |

Targets are `TECH_TBD` until AC-35.1 gives a baseline. Suggested starting targets: warm non-model API p95 under 300 ms, cold start under 3 s, measured from a browser in the UAE.

### Choosing the region

1. Find where each Azure service lives:

   ```bash
   az cognitiveservices account show -g backassist -n azure-foundry-test-health --query location -o tsv
   az keyvault show -n <vault-name> --query location -o tsv
   ```

2. Find the Supabase project region in its dashboard (Project Settings, General). A Supabase project cannot change region; moving means a new project and a data copy, which is easy here because all data is synthetic.
3. Pick the Vercel function region next to the database first, because a request makes many database round trips and at most one model call:
   - If Vercel offers **Dubai (`dxb1`)** to your account, use it. Vercel announced `dxb1` on 16 June 2025, but the region list updated in August 2026 does not show it, and a September 2026 community post reports it "under maintenance". Check the Functions settings page before relying on it.
   - Otherwise **Mumbai (`bom1`)** is the closest Vercel region to the UAE, with a Supabase project in Mumbai (`ap-south-1`) and the Azure OpenAI deployment in UAE North.
4. Set it in `vercel.json` and redeploy:

   ```json
   {
     "regions": ["bom1"],
     "fluid": true
   }
   ```

5. Run the AC-35.1 script again and record the before and after numbers in `specs/vercel-guide.md`.

Data location note for a pilot: synthetic data may sit anywhere, but real patient data in a pilot would need UAE hosting under DoH rules. A pilot should move the API back to Azure in UAE North (Azure Container Apps, as already documented in `specs/azure-container.md`), with Vercel serving only the static app and rewriting `/api` to it (vercel-guide Option A).

### Tasks

| Task | Work |
|---|---|
| T6.18 | `Server-Timing` middleware and the timing script (AC-35.1); record the baseline |
| T6.19 | Region choice and `vercel.json` `regions` (AC-35.2); Supabase move if needed |
| T6.20 | Secrets to Vercel Sensitive env vars, or parallel Key Vault fetch (AC-35.3) |
| T6.21 | `SANAD_SCHEMA_INIT=skip` and the migration command used by CD (AC-35.4) |
| T6.22 | Pooled engine under Fluid compute, with a concurrency test for the rate limiter (AC-35.5, AC-35.6) |
| T6.23 | Model call settings and typing indicator (AC-35.7) |
| T6.24 | `React.lazy` for staff screens and the tracking refresh (AC-35.8, AC-35.9) |

### Done when

The timing script shows the new p50 and p95 beside the baseline, cold and warm, for the J1 flow, and the emergency check still answers with the model and the database unavailable.

## 6. Continuous deployment on Vercel

Status: `PROPOSED`. Tasks T6.25 to T6.29. Owner: Tech Lead. Today the repository has CI (`backend.yml`, `web.yml`) but no deploy workflow; deploys are manual.

Goal: every pull request gets a preview URL; `main` deploys to production only after CI passes; a smoke test runs on every deployment; a bad deploy can be rolled back in one step.

### Choose one of two set-ups

| | A. Vercel Git integration (recommended) | B. GitHub Actions with the Vercel CLI |
|---|---|---|
| How it deploys | Vercel builds on every push; `main` is production, other branches are previews | A workflow runs `vercel build` and `vercel deploy --prebuilt` after the CI jobs pass |
| Gate on CI | GitHub branch protection: `main` only accepts merges with green checks | `needs:` in the same workflow |
| Works on Hobby with an org repo | Public org repos: yes, per Vercel staff (May 2025). Private org repos need Pro | Yes, any repo, because the CLI deploys with a personal token |
| Effort | Lowest | Medium |

`aetherhealth-sanad/sanad-front-door` is public today, so A works on Hobby. Use B if the repo becomes private, or if you want deploys to wait for CI inside one workflow. Vercel's Hobby plan is meant for personal, non-commercial use; check its terms before using it for company work.

### A. Vercel Git integration

1. **Import the project.** Vercel dashboard → Add New → Project → import the GitHub repo. Keep **Root Directory = `.`** (the repository root). `vercel.json` already sets the install, build and output commands; do not override them.
2. **Production branch.** Settings → Git → Production Branch = `main`. Every other branch and every pull request gets a preview deployment with its own URL, posted on the PR.
3. **Environment variables per environment.** Settings → Environment Variables. Mark secrets as Sensitive.

   | Variable | Production | Preview |
   |---|---|---|
   | `SANAD_DATABASE_URL` | production Postgres | a separate preview database (never production) |
   | `SANAD_DEMO_REVIEWER_PASSWORD`, `SANAD_DEMO_MOCK_FACILITY_PASSWORD` | strong random | different strong random |
   | `SANAD_MODEL_PROVIDER` | as decided | `disabled` (no model cost on previews) |
   | `SANAD_ENV` | `production` | `preview` |
   | `SANAD_SCHEMA_INIT` | `skip` (after T6.21) | `skip` |
   | `SANAD_ALLOWED_ORIGINS` (after RF-34) | the production domain | leave empty (same origin only) |

4. **Skip builds that change nothing deployable.** Settings → Git → Ignored Build Step → custom command. Exit code 0 skips the build:

   ```bash
   git diff --quiet HEAD^ HEAD -- apps api rules catalogue schemas data knowledge vercel.json requirements.txt
   ```

5. **Gate production on CI.** GitHub → Settings → Branches → add a rule for `main`: require a pull request, require the status checks "Backend checks" and "Web checks" (and the E2E job once T6.15 lands), and block force pushes. Production then only ever builds code that passed CI.
6. **Protect previews.** Settings → Deployment Protection → Vercel Authentication for previews, so only team members open them. The smoke test in step 7 then needs a bypass token (Protection Bypass for Automation); check that your plan offers it, or leave previews public since they hold synthetic data only.
7. **Smoke test every deployment** (T6.28). Vercel reports each deployment to GitHub, which fires a `deployment_status` event:

   ```yaml
   # .github/workflows/smoke.yml
   name: Smoke test deployment
   on: deployment_status
   jobs:
     smoke:
       if: github.event.deployment_status.state == 'success'
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@v4
         - name: Smoke test
           env:
             BASE_URL: ${{ github.event.deployment_status.environment_url }}
           run: |
             curl -fsS "$BASE_URL/version"
             curl -fsS "$BASE_URL/urgent.html" > /dev/null
             ./scripts/security-smoke.sh "$BASE_URL"   # from T6.16
   ```

8. **Roll back.** Vercel dashboard → Deployments → pick the last good production deployment → Instant Rollback (check your plan's rollback limits). Then revert the bad commit on `main` so the next deploy does not bring it back.

### B. GitHub Actions with the Vercel CLI

1. Run `vercel link` once on a laptop; copy `orgId` and `projectId` from `.vercel/project.json`.
2. Create a Vercel token (Account Settings → Tokens). Add three GitHub secrets: `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID`.
3. Stop Vercel's own Git builds so only the workflow deploys. Add to `vercel.json`:

   ```json
   { "git": { "deploymentEnabled": false } }
   ```

4. Add the workflow. It reuses the existing CI workflows and deploys only when they pass:

   ```yaml
   # .github/workflows/deploy.yml
   name: Deploy to Vercel
   on:
     push:
       branches: [main]
     pull_request:
   concurrency:
     group: deploy-${{ github.ref }}
     cancel-in-progress: true
   env:
     VERCEL_ORG_ID: ${{ secrets.VERCEL_ORG_ID }}
     VERCEL_PROJECT_ID: ${{ secrets.VERCEL_PROJECT_ID }}
   jobs:
     backend:
       uses: ./.github/workflows/backend.yml
     web:
       uses: ./.github/workflows/web.yml
     deploy:
       needs: [backend, web]
       runs-on: ubuntu-latest
       environment: ${{ github.ref == 'refs/heads/main' && 'production' || 'preview' }}
       steps:
         - uses: actions/checkout@v4
         - run: npm install --global vercel@latest
         - name: Pull settings and env vars
           run: vercel pull --yes --environment=${{ github.ref == 'refs/heads/main' && 'production' || 'preview' }} --token=${{ secrets.VERCEL_TOKEN }}
         - name: Run database migration (production only, after T6.21)
           if: github.ref == 'refs/heads/main'
           run: echo "python -m sanad_api.migrate goes here once T6.21 adds it"
         - name: Build
           run: vercel build ${{ github.ref == 'refs/heads/main' && '--prod' || '' }} --token=${{ secrets.VERCEL_TOKEN }}
         - name: Deploy prebuilt output
           id: deploy
           run: echo "url=$(vercel deploy --prebuilt ${{ github.ref == 'refs/heads/main' && '--prod' || '' }} --token=${{ secrets.VERCEL_TOKEN }})" >> "$GITHUB_OUTPUT"
         - name: Smoke test
           run: |
             curl -fsS "${{ steps.deploy.outputs.url }}/version"
             curl -fsS "${{ steps.deploy.outputs.url }}/urgent.html" > /dev/null
   ```

   For `uses: ./.github/workflows/backend.yml` to work, add `workflow_call:` to the `on:` list of `backend.yml` and `web.yml`. `--prebuilt` deploys what the workflow built instead of building again on Vercel.

5. Pull requests from forks do not get secrets, so they get CI but no preview. That is the safe default.

### Tasks

| Task | Work |
|---|---|
| T6.25 | Choose A or B; import or link the project; set the function region from section 5 |
| T6.26 | Environment variables per environment; a separate preview database |
| T6.27 | Migration command (`python -m sanad_api.migrate`, from T6.21) run once per production deploy, before traffic moves |
| T6.28 | Smoke-test workflow on every deployment, using the T6.16 script |
| T6.29 | Branch protection on `main`; a one-page runbook for rollback in `RUNBOOK.md` |

### Done when

A pull request shows a preview URL and green CI; merging it to `main` deploys to production without anyone running a command; the smoke test passes on that deployment; and a rollback has been rehearsed once.

## Sources

- Repository: [aetherhealth-sanad/sanad-front-door](https://github.com/aetherhealth-sanad/sanad-front-door), `main` at f9019c3: `vercel.json`, `api/index.py`, `requirements.txt`, `apps/api/sanad_api/db.py`, `main.py`, `DEPLOYMENT.md`, `specs/vercel-guide.md`.
- Vercel: [Global network and regions](https://vercel.com/docs/regions.md) (default `iad1`, region list, updated 11 Aug 2026); [Configuring regions for Vercel Functions](https://vercel.com/docs/functions/configuring-functions/region.md) (Hobby: single region); [Fluid compute](https://vercel.com/docs/fluid-compute.md) (default since 23 Apr 2025, Python supported); [Introducing the Dubai region dxb1](https://vercel.com/changelog/introducing-the-dubai-vercel-region-dxb1); [dxb1 under maintenance, community thread, Sep 2026](https://community.vercel.com/t/dxb1-dubai-region-unavailable-maintenance-eta-and-hobby-availability/48932); [How can I use GitHub Actions with Vercel](https://vercel.com/kb/guide/how-can-i-use-github-actions-with-vercel.md); [Hobby and organization repositories, community thread](https://community.vercel.com/t/why-cant-hobby-accounts-deploy-from-organizations/10015).
