# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Trackmania Stats Tracker - A FastAPI web application that tracks and displays Trackmania player statistics using the Nadeo API. It fetches trophy rankings and campaign records for configured players and displays them on a web dashboard.

## Commands

```bash
# Run the server (development)
cd trackmania-stats
source venv/bin/activate
python -m app.main
# Or: uvicorn app.main:app --reload

# Install dependencies
pip install -r requirements.txt

# Run with Docker
docker build -t trackmania-stats .
docker run -p 8000:8000 --env-file .env trackmania-stats
```

## Architecture

### Data Flow
1. **Scheduler** (`app/scheduler.py`) runs periodic fetches (default: every 6 hours)
2. **Nadeo API Client** (`app/nadeo_api/`) authenticates via Ubisoft and fetches data from Nadeo's Live Services API
3. **Database** stores player records, trophy snapshots, and campaign data in SQLite via async SQLAlchemy
4. **Web Routes** serve a Jinja2 dashboard and JSON API

### Key Components

- **`app/nadeo_api/auth.py`**: OAuth flow using Ubisoft credentials -> Nadeo token exchange with automatic refresh
- **`app/nadeo_api/client.py`**: Rate-limited API client (1 req/sec) with methods for trophies, leaderboards, campaigns
- **`app/scheduler.py`**: Main data fetch orchestration - syncs players from config, fetches trophies, syncs campaigns, fetches records
- **`app/database.py`**: SQLAlchemy models (Player, Campaign, CampaignMap, CampaignMapRecord, TrophySnapshot)

### API Strategy
The app uses club-filtered leaderboard endpoints (`/club/{club_id}/top`) for efficiency when fetching player records - this returns only club members' records in a single API call rather than searching through global leaderboards.

## Configuration

- **`.env`**: Nadeo credentials, database URL, fetch interval, club ID
- **`players.yaml`**: List of players to track (account_id + name)
- Club ID 115307 is used by default for filtering leaderboards

## Database

SQLite with async SQLAlchemy (aiosqlite). Tables auto-create on startup. The `CampaignMap.get_medal_for_time()` method calculates medal type (Author/Gold/Silver/Bronze) based on actual medal times.
