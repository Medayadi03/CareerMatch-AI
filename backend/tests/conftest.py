"""Tests never call a real model: the skill judge is off unless a test injects one."""

import os

os.environ.setdefault("SKILL_JUDGE_ENABLED", "false")
