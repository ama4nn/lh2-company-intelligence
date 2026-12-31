# Company intelligence for LH2

Add a company to a Google Sheet, or on the dashboard. The pipeline reads public sources, stores what
it finds, and writes back a verdict: is this company worth LH2's outreach, how sure are we, what is
the proof, and what should we ask next?

| | |
|---|---|
| Live app | https://lh2-web-902432435556.us-central1.run.app |
| Google Sheet | https://docs.google.com/spreadsheets/d/1OaWDgtvI9w79-PPQDE7DxvzfjKDTXAtnPMyixXQjEJM/edit (anyone with the link can edit) |
| Demo video | _to be added_ |

> **Status:** live on Google Cloud Run. New rows in the Sheet start by themselves within 2 minutes and
> are usually finished within 5.

## What "fit" means

LH2 licenses private data from the institutions that own it, and sells datasets, agent environments
and evaluations to AI teams. So a company can fit in two ways, and each is scored out of 100:

| As a **data partner** | Weight | As a **buyer** | Weight |
|---|---|---|---|
| Has private data | 30 | Builds its own AI | 30 |
| Data is in LH2's areas¹ | 20 | Its AI works in LH2's areas¹ | 20 |
| Scale and history | 20 | Size of the AI effort | 20 |
| **Could license the data** | 20 | Buys outside data or experts | 20 |
| A reason to reach out now | 10 | A reason to reach out now | 10 |

¹ Code, company operations, medical, audio, finance and legal.

- **Verdict:** `strong_fit` from 70, `partial_fit` from 45, otherwise `not_fit`. If there is too
  little to go on, `insufficient_evidence`.
- **Route:** `data_partner`, `buyer`, `both` or `none`.
- **Licensability cap:** a data partner that scores 0 or 1 on licensing cannot be more than
  `partial_fit`. A hospital software company may hold millions of records that belong to its
  customers. The buyer side is not affected.

Each score from 0 to 3 has a written meaning in [`app/rubric.py`](app/rubric.py).

## How it works

```mermaid
flowchart LR
  S[Google Sheet] --> W[Worker]
  C2[Cloud Scheduler, every 2 minutes] --> A[API and dashboard]
  G[GitHub schedule] --> A
  B[Run now button] --> A
  A --> W
  W --> P[Website, with Playwright] & J[Job boards] & N[News] & H[GitHub, if the website links to it]
  P & J & N & H --> D[(Postgres)]
  D --> L[LLM scores each criterion]
  L --> C[Code checks quotes, sets verdict and confidence]
  C --> D
  C --> S
```

1. **Source.** Rows without a finished status are picked up on every run. If a row has only a name,
   the app looks for the website, and asks when it is not sure.
2. **Enrich.** Three independent signals for every company: website, job boards and news. GitHub
   is a fourth, only if the website links to it. The website is read with a real browser, because many sites
   build their text with JavaScript.
3. **Persist.** Signals, evidence and verdicts are saved in Postgres.
4. **Judge.** One LLM call per company. The model gives each criterion a score with exact quotes.
5. **Check.** Code looks for every quote, word for word, in the saved page text. A score without a
   real quote counts as 0. The verdict and confidence are then calculated, not generated.
6. **Sync back.** The result goes to the right row, even if someone sorted the Sheet meanwhile.

**Confidence** combines how much of the rubric has proof (35%), how many of the signals that apply worked (25%), how
many quotes and numbers were real (20%) and the distance from a verdict boundary (20%). It cannot go
above 0.50 when the company's own website could not be read.

## Following a run

While a run is active, the dashboard shows a live card with:

- the page our browser has open, as a real screenshot
- a line for each thing the worker does, such as "Read qure.ai/about-us" or "News: 5 findings"
- the stage it is at, the time so far, and which companies are next

There is no percentage, because nobody can know one. Every line is written by the worker at the
moment it happens and saved in Postgres, so this also works when the worker is a separate Cloud Run
job. Each result appears when that company is done.

| Sheet status | Meaning |
|---|---|
| _empty_ | New, not noticed yet |
| `QUEUED` | Noticed, waiting for its turn |
| `PROCESSING` | Being worked on now |
| `DONE` | Verdict written |
| `PENDING` | Not finished. The next run tries again, and Notes says why |
| `NEEDS_WEBSITE` | Please add or correct the website |
| `FAILED` | Stopped after 3 failed tries. Clear the Status to try again |

The dashboard lists what is in the Sheet, and checks it every few seconds. Rows added during a run
join that run, and deleted rows are dropped before they cost a model call. The Company and Website
columns are yours. The app fills in the rest, so to change a result, clear the Status instead of
typing over it.

## When something fails

| Problem | What happens |
|---|---|
| A site is down or blocks bots | It is recorded, never bypassed. The other signals continue and confidence drops |
| Groq's limit is reached | Wait as long as Groq asks, try once more, then use Gemini |
| No LLM is available | The row stays `PENDING`. The next run continues from the saved signals |
| Two runs overlap | One database update claims each company, so only one run can get it |
| A run crashes | After 5 minutes without a sign of life it counts as failed, and the next run picks up its rows |
| A news source is slow | After 12 seconds news is recorded as unavailable and the company moves on |
| The Sheet cannot be written | The verdict is already saved. Only the write is repeated |
| A finished row is changed to another company | The old result is cleared and the new company is judged |
| The Sheet is sorted, header included | Rows and header are found again by content, not by position |
| A column is missing | The dashboard says which one. Nothing saved is lost |
| The same company is added twice | One record and one LLM call. Both rows get the result |

## Why these tools

| Choice | Reason |
|---|---|
| Python, FastAPI, Playwright | One language for scraping, judging and the web app |
| Neon Postgres | Free, does not expire, and gives safe row claiming with plain SQL |
| Groq `gpt-oss-120b` | Free, fast, and guarantees that answers match our schema |
| Gemini as backup | A separate free quota. It is often overloaded, so it is not the first choice |
| Google Cloud Run | Room for a browser, and no key file needed to edit the Sheet |
| React, HeroUI, Motion | Ready-made accessible components with a clean look. Built once, served by FastAPI |
| No agent framework | The steps are fixed, so plain code is easier to test and explain |

[DECISIONS.md](DECISIONS.md) has the longer reasons, including what was tried and dropped.

## Run it yourself

You need Docker, a free Neon database, a free Groq key and a Google service account that can edit
your Sheet.

```bash
cp .env.example .env                       # then fill it in
# save the service account key as secrets/service-account.json
docker compose up web                      # dashboard on http://localhost:8080
docker compose run --rm pipeline run       # or one run from the command line
```

Docker builds the dashboard from [`frontend/`](frontend). Without Docker, run `npm ci` and
`npm run build` in that folder first. Two optional settings, `PUBLIC_SHEET_URL` and `REPO_URL`, add
links to the page.

An empty Sheet gets its header row on the first run. To process a row again, clear its Status.

| API | |
|---|---|
| `POST /runs` | Start a run. Public, at most once a minute |
| `POST /companies` | Add a company to the Sheet and start a run. Public, 20 a day for all visitors together |
| `POST /check` | Start a run only if the Sheet has a row that needs one. Called by Cloud Scheduler |
| `GET /runs/{id}` | Follow a run |
| `GET /status` | The current or last run, the live step of every company, and the live card |
| `GET /companies` | All verdicts ever saved, also for companies no longer in the Sheet |
| `GET /companies/{domain}` | One verdict with its evidence |
| `GET /screenshots/{domain}` | The last picture of the company's website |

Tests: `uv run pytest`. Set `TEST_DATABASE_URL` to a **throwaway** Postgres to include the database
tests, because they delete its tables.

## Deploy it

One image, two commands. On Cloud Run, `run` is a job and `serve` is the public service, which starts
that job when there is work. Any host with Docker works; with `RUNNER=local` the web app does the work
itself.

| Setting for the service | Value |
|---|---|
| `RUNNER` | `cloud_run` |
| `PIPELINE_JOB` | `projects/PROJECT/locations/REGION/jobs/JOB` |
| `TRIGGER_TOKEN` | A long random text, the same as in the GitHub secret |

The keys come from Secret Manager. Both run as a service account that can edit the Sheet, so there is
no key file in the cloud. Cloud Scheduler calls `POST /check` every 2 minutes.

## GitHub workflows

- [`ci.yml`](.github/workflows/ci.yml): lint, tests on a real Postgres, and a Docker build, on every
  push.
- [`pipeline.yml`](.github/workflows/pipeline.yml): starts a run every 6 hours and waits for the
  result. It needs the variable `APP_URL` and the secret `TRIGGER_TOKEN`.

## Known limits and what I would do next

- **Accuracy is not measured yet.** Next step: label 12 companies by hand before the AI sees them, and
  compare. The command for it exists: `python -m app.cli evaluate labels/my_labels.csv`.
- **About 35 to 40 companies a day** on Groq's free tier.
- **News is the weakest signal.** GDELT often refuses requests. A licensed news API would fix it.
- **Large sites often block bots**, so famous companies can end as `insufficient_evidence`. Official
  sources such as company filings would help.
- **The worker needs about a minute to start**, because Cloud Run starts a fresh one for every run.
- **Anyone with the link can add companies**, up to the daily limit. A real product would need a login.
- **Borderline scores can still move** when a company's pages change a lot.
