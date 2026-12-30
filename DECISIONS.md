# Decisions

Why the project is built this way. Newest first within each section.

## Cloud
- **2026-12-31: Cloud test stopped before step 1.** The read-only checks found that the project has
  no billing account linked. Cloud Run needs that link, and linking one was not on the approved list.
  Nothing was enabled or created.
- **Job for the work, service for the web page.** One Docker image, two commands. The job can run
  for minutes without a web request waiting for it.
- **No key file in the cloud.** The job will run as the `lh2-sheets` service account.

## Judging
- **The model scores, code decides.** The model gives each criterion 0-3 with exact quotes. Code
  checks the quotes, does the arithmetic and sets the verdict, route, cap and confidence.
- **Every score has a written meaning.** The same evidence used to give different scores because
  "weak" and "strong" were vague. The meanings live in `app/rubric.py` and are part of the prompt.
- **Small page changes do not trigger a new judgment.** If every quoted snippet is still there and
  at least 85% of the evidence matches, the saved scores are kept. This stops scores drifting for no
  reason, and saves quota.
- **An exact quote with the wrong ID still counts.** It is credited to the snippet that really
  contains it. Paraphrased or joined quotes are still rejected.
- **Confidence is arithmetic, not the model's opinion.** 35% rubric coverage, 25% signals that
  worked, 20% quotes and numbers that were real, 20% distance from a verdict boundary. Hard limits:
  0.50 if the website could not be read, 0.70 if we found the website ourselves, 0.75 if all proof
  comes from one kind of source, 0.30 for insufficient evidence.
- **Licensability of 0 or 1 caps a data partner at `partial_fit`.** Data LH2 cannot license is not a
  strong lead. The buyer side is not affected.
- **Silence only counts against a company if we could read its website.** Otherwise the verdict is
  `insufficient_evidence`, not `not_fit`.
- **Stopped tuning after 14 Groq calls.** A company close to a boundary can still change verdict when
  its evidence changes a lot. Confidence is lower near a boundary, which makes that visible.

## Data sources
- **No Google News or Bing News feeds.** Both say they are for personal, non-commercial use. GDELT
  and Hacker News are used instead, although they find less.
- **No Wikidata for website lookup.** It asks automated clients for contact details, and we did not
  want to send personal details to it.
- **Bot walls are recorded, not bypassed.** The other three signals still run.
- **Unsure about a website? Ask.** Judging the wrong company is worse than waiting for a person.

## Limits
- **Groq first, Gemini second.** Groq allows 8,000 tokens a minute and counts the maximum possible
  output, so prompt plus maximum output is kept under 7,000. Its 200,000 daily tokens cover about 35
  to 40 companies.
- **GitHub allows 60 lookups an hour without a token.** `GITHUB_TOKEN` is optional and needs no
  permissions.

## Web app and tests
- **The "Run now" button is public, but limited.** Reviewers can try it without a password. Only one
  run can be active, and there is a one-minute wait between runs. The GitHub schedule uses a token.
- **The web app queues a run and a worker picks it up.** Only `app/runner.py` knows where it is
  hosted, so moving to another host does not change the pipeline.
- **An open dashboard does not poll the database.** It asks for updates only during a run, because
  Neon's free tier has a monthly limit on active hours.
- **GitHub Actions only starts the pipeline.** Scraping on GitHub's machines would go against its
  terms on serverless use.
- **Database tests use a throwaway Postgres**, never the real one.
- **Commits use a GitHub noreply address**, including the first commit, which was rewritten before
  any push.
