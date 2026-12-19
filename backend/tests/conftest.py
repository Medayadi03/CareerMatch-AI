"""Tests never call a real model: the skill judge is off unless a test injects one."""

import os

os.environ.setdefault("SKILL_JUDGE_ENABLED", "false")
# Existing API tests act as one fixed local candidate; tests/test_auth.py turns accounts on.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("AUTH_REQUIRED", "false")
# spaCy is loaded on first use in tests, not by a start-up thread in every app.
os.environ.setdefault("OFFER_NLP_WARM_UP", "false")
