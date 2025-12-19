from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv
import yaml

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

# Nadeo API credentials
NADEO_EMAIL = os.getenv("NADEO_EMAIL", "")
NADEO_PASSWORD = os.getenv("NADEO_PASSWORD", "")

# Database
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite+aiosqlite:///{BASE_DIR}/trackmania.db")

# Scheduler
FETCH_INTERVAL_HOURS = int(os.getenv("FETCH_INTERVAL_HOURS", "6"))

# Club ID for filtering leaderboards (much faster than searching global)
CLUB_ID = int(os.getenv("CLUB_ID", "115307"))

# User agent for API requests
USER_AGENT = os.getenv("USER_AGENT", "TrackmaniaStatsTracker/1.0 (contact@example.com)")


def load_players() -> list[dict]:
    """Load player configuration from players.yaml"""
    players_file = BASE_DIR / "players.yaml"
    if not players_file.exists():
        return []

    with open(players_file, "r") as f:
        data = yaml.safe_load(f)

    return data.get("players", []) if data else []
