"""Settings come only from environment variables, so any host can run the same image."""

import os
from dataclasses import dataclass, field

SECRET_NAMES = (
    "DATABASE_URL", "GROQ_API_KEY", "GEMINI_API_KEY", "BROWSER_CDP_TOKEN", "GITHUB_TOKEN",
    "TRIGGER_TOKEN",
)


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    # repr=False keeps secrets out of logs and tracebacks that print this object.
    database_url: str = field(repr=False)
    groq_api_key: str = field(repr=False)
    groq_model: str
    groq_url: str
    gemini_api_key: str = field(repr=False)
    gemini_models: tuple[str, ...]
    sheet_id: str = field(repr=False)
    sheet_tab: str
    runner: str
    cloud_run_job: str
    trigger_token: str = field(repr=False)
    daily_additions: int
    daily_runs: int
    public_sheet_url: str
    repo_url: str
    claim_minutes: int
    max_per_run: int
    browser_cdp_url: str = field(repr=False)
    browser_cdp_token: str = field(repr=False)


def load() -> Settings:
    missing = [n for n in ("DATABASE_URL", "GROQ_API_KEY") if not os.getenv(n, "").strip()]
    if missing:
        raise ConfigError(f"Missing environment variables: {', '.join(missing)}")
    return Settings(
        database_url=os.environ["DATABASE_URL"].strip(),
        groq_api_key=os.environ["GROQ_API_KEY"].strip(),
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        groq_url=os.getenv("GROQ_URL", "https://api.groq.com/openai/v1/chat/completions"),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        # Tried in order. The first is stronger, the second is less often overloaded.
        gemini_models=tuple(
            os.getenv("GEMINI_MODELS", "gemini-helium,gemini-3.5-flash-lite").split(",")
        ),
        sheet_id=os.getenv("SHEET_ID", "").strip(),
        sheet_tab=os.getenv("SHEET_TAB", "").strip(),  # empty = the first tab
        runner=os.getenv("RUNNER", "local"),  # local or cloud_run
        # projects/PROJECT/locations/REGION/jobs/NAME
        cloud_run_job=os.getenv("CLOUD_RUN_JOB", "").strip(),
        trigger_token=os.getenv("TRIGGER_TOKEN", "").strip(),
        # How many companies the public dashboard may add in 24 hours, in total.
        daily_additions=int(os.getenv("DAILY_ADDITIONS", "20")),
        # Runs that start a worker in 24 hours, however they are started. This caps the cost.
        daily_runs=int(os.getenv("DAILY_RUNS", "60")),
        # Links shown on the dashboard. Left out when empty.
        public_sheet_url=os.getenv("PUBLIC_SHEET_URL", "").strip(),
        repo_url=os.getenv("REPO_URL", "").strip(),
        claim_minutes=int(os.getenv("CLAIM_MINUTES", "10")),
        max_per_run=int(os.getenv("MAX_PER_RUN", "15")),
        browser_cdp_url=os.getenv("BROWSER_CDP_URL", "").strip(),
        browser_cdp_token=os.getenv("BROWSER_CDP_TOKEN", "").strip(),
    )


def redact(value: object, limit: int = 400) -> str:
    """Make an error safe to log or store: remove any secret value, then shorten."""
    text = str(value)
    for name in SECRET_NAMES:
        secret = os.getenv(name, "").strip()
        if len(secret) >= 8:
            text = text.replace(secret, f"[{name}]")
    return text[:limit]
