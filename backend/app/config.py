from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    app_name: str = "InterviewOS"
    environment: str = os.getenv("INTERVIEW_OS_ENV", "development")
    hermes_base_url: str = os.getenv("HERMES_BASE_URL", "http://127.0.0.1:8642")
    hermes_api_key: str = os.getenv("HERMES_API_KEY", "")
    max_resume_bytes: int = int(os.getenv("MAX_RESUME_BYTES", "307200"))
    hermes_poll_interval: float = float(os.getenv("HERMES_POLL_INTERVAL", "1"))
    hermes_run_timeout: float = float(os.getenv("HERMES_RUN_TIMEOUT", "300"))
    demo_username: str = os.getenv("DEMO_USERNAME", "")
    demo_password: str = os.getenv("DEMO_PASSWORD", "")


settings = Settings()
