import logging
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from apscheduler.schedulers.background import BackgroundScheduler

from app.database import init_db
from app.routes import dashboard, api
from app.scheduler import run_fetch_job, fetch_player_data
from app.config import FETCH_INTERVAL_HOURS

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Scheduler for periodic data fetching
scheduler = BackgroundScheduler()

# Track background fetch task
_fetch_task = None


async def background_fetch():
    """Run initial fetch in background"""
    global _fetch_task
    try:
        await fetch_player_data()
    except Exception as e:
        logger.error(f"Background fetch failed: {e}")
    finally:
        _fetch_task = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Handle startup and shutdown"""
    global _fetch_task

    # Startup
    logger.info("Starting Trackmania Stats Tracker...")

    # Initialize database
    await init_db()
    logger.info("Database initialized")

    # Run initial data fetch in background (non-blocking)
    _fetch_task = asyncio.create_task(background_fetch())
    logger.info("Initial fetch started in background")

    # Start scheduler for regular updates
    scheduler.add_job(
        run_fetch_job,
        "interval",
        hours=FETCH_INTERVAL_HOURS,
        id="fetch_player_data",
    )
    scheduler.start()
    logger.info(f"Scheduler started (fetching every {FETCH_INTERVAL_HOURS} hours)")

    yield

    # Shutdown
    if _fetch_task and not _fetch_task.done():
        _fetch_task.cancel()
    scheduler.shutdown()
    logger.info("Scheduler stopped")


app = FastAPI(
    title="Trackmania Stats Tracker",
    description="Track and display Trackmania player scores and rankings",
    version="1.0.0",
    lifespan=lifespan,
)

# Include routers
app.include_router(dashboard.router)
app.include_router(api.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
