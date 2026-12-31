# Decisions

Why the project is built this way. Newest first within each section.

## Cloud
- **2026-12-31: Live on Cloud Run.** The billing account was linked, the private test passed on the
  first try (Innovaccer, 2 min 17 s), and the page went public after that.
- **Cost limits.** One small web instance at most, no idle instances, one worker at a time, no
  automatic retries, 30 minutes per run and 60 runs a day. A run with nothing to do starts no worker.
  A budget of 100 rupees a month sends alerts at 25, 50, 90 and 100%. An alert does not stop spending.
- **Cloud Scheduler asks every 2 minutes, but only the Sheet is read.** The database is used once
  there is a new row, so Neon can sleep. Rows that stay unfinished are tried again after 30 minutes.
- **`POST /check` has no password.** It can do nothing that the public "Run now" button cannot, it
  reads the Sheet at most every 20 seconds, and this way there is no extra secret to protect.
- **A fresh worker takes 50 to 85 seconds to start.** Keeping one ready all day would cost more than
  the budget, so the dashboard says what is happening instead.
- **Earlier the same day the cloud test had stopped before step 1.** The read-only checks found that the project has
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
- **GitHub is only checked when the company's website links to it.** It used to run for everyone.
  After the first 10 verdicts, not one had quoted anything from GitHub, and companies without it lost
  up to 6 points of confidence for no good reason. It stays for software companies, because code is
  one of LH2's data areas. The cost: a GitHub page that the website does not mention is missed.
- **No Google News or Bing News feeds.** Both say they are for personal, non-commercial use. GDELT
  and Hacker News are used instead, although they find less.
- **No Wikidata for website lookup.** It asks automated clients for contact details, and we did not
  want to send personal details to it.
- **The app asks for robots.txt under its own name.** It used to ask as a browser. Instagram answers a
  browser with a normal web page, so the app saw no rules and read a site that forbids automated
  visits. If the rules exist but cannot be read, that now counts as no.
- **Bot walls are recorded, not bypassed.** The other three signals still run.
- **Unsure about a website? Ask.** Judging the wrong company is worse than waiting for a person.

- **News gets 12 seconds in total.** It used to take 15 to 40. If GDELT does not answer in time, news
  is recorded as unavailable, which lowers confidence. The cost: slow but successful answers are lost.

## Limits
- **Groq first, Gemini second.** Groq allows 8,000 tokens a minute and counts the maximum possible
  output, so prompt plus maximum output is kept under 7,000. Its 200,000 daily tokens cover about 35
  to 40 companies.
- **GitHub allows 60 lookups an hour without a token.** `GITHUB_TOKEN` is optional and needs no
  permissions.

## Web app and tests
- **The page is built with HeroUI and Motion.** The first version was plain HTML and looked like a
  quick prototype. HeroUI gives accessible, ready-made parts under an open licence. The cost is a
  build step, which runs inside Docker, so nobody needs Node installed.
- **The live card only shows things that happened.** Each line is written by the worker when it does
  that step, and the picture is a screenshot from its own browser. There is no percentage or
  made-up countdown.
- **Visitors can add companies, 20 a day in total.** Reviewers can try the app without opening the
  Sheet. The limit is counted in Postgres and protects the free Groq quota. The risk: someone can
  use up the day's additions, or add a company we would not choose.
- **Screenshots are public and replaced.** Only the last picture of each company is kept, at low
  quality. A visitor can add any public website, so its picture can appear on the dashboard.
- **The browser now loads images and fonts.** Without them the screenshots looked broken. Video and
  audio are still skipped.
- **Inline styles are allowed, inline scripts are not.** HeroUI adds small styles while running.
  Scripts can still only come from our own files.
- **The "Run now" button is public, but limited.** Reviewers can try it without a password. Only one
  run can be active, and there is a one-minute wait between runs. The GitHub schedule uses a token.
- **The web app queues a run and a worker picks it up.** Only `app/runner.py` knows where it is
  hosted, so moving to another host does not change the pipeline.
- **Progress is stored in Postgres, not in memory.** The web app and the worker are separate programs
  in the cloud. A `queue` table holds every unfinished company with its real step.
- **The Sheet decides what the dashboard lists.** The database only adds progress and evidence.
  Removed companies disappear from the dashboard, but their research is kept: adding one again needs
  no new model call if its evidence is the same. `GET /companies` still returns the full history.
- **One exception: a verdict typed over by hand.** The dashboard keeps the app's own verdict, because
  its quotes and score belong to that one, and shows "Sheet says: ..." next to it. The app does not
  overwrite the person's edit unless they ask for a new run.
- **`DONE` is checked, not trusted.** A row counts as finished only if the database has a verdict for
  that company and the row's reasoning was not written for another one. This catches rows that were
  copied, typed over, or hit by a sort at the wrong moment.
- **Profile pages are refused as websites.** A LinkedIn link would otherwise get LinkedIn judged.
- **`QUEUED` in the Sheet is only a label.** Unfinished rows are recognised without it, so rows
  left by a crashed run are picked up without special recovery code.
- **The Sheet is read again after every company.** Someone who adds a row during a run does not have
  to start another one.
- **A run needs a sign of life every 5 minutes.** Otherwise the dashboard would show "in progress"
  for a worker that died.
- **The dashboard checks every 3 seconds during a run and every 20 seconds otherwise.** It stops in a
  hidden tab and after 10 idle minutes. Neon's free tier gives about 400 active hours a month, and it
  only sleeps after 5 minutes without queries.
- **GitHub Actions only starts the pipeline.** Scraping on GitHub's machines would go against its
  terms on serverless use.
- **Database tests use a throwaway Postgres**, never the real one.
- **Commits use a GitHub noreply address**, including the first commit, which was rewritten before
  any push.
