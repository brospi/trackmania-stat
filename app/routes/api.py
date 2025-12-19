from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session, Player, TrophySnapshot
from app.scheduler import fetch_player_data

router = APIRouter(prefix="/api")


@router.get("/players")
async def list_players(session: AsyncSession = Depends(get_session)):
    """Get all tracked players"""
    result = await session.execute(select(Player).order_by(Player.display_name))
    players = result.scalars().all()

    return [
        {
            "account_id": p.account_id,
            "display_name": p.display_name,
            "zone": p.zone,
        }
        for p in players
    ]


@router.get("/players/{account_id}")
async def get_player(account_id: str, session: AsyncSession = Depends(get_session)):
    """Get a specific player"""
    result = await session.execute(
        select(Player).where(Player.account_id == account_id)
    )
    player = result.scalar_one_or_none()

    if not player:
        raise HTTPException(status_code=404, detail="Player not found")

    return {
        "account_id": player.account_id,
        "display_name": player.display_name,
        "zone": player.zone,
    }


@router.get("/players/{account_id}/trophies")
async def get_player_trophies(
    account_id: str,
    limit: int = 100,
    session: AsyncSession = Depends(get_session),
):
    """Get trophy history for a player"""
    result = await session.execute(
        select(Player).where(Player.account_id == account_id)
    )
    player = result.scalar_one_or_none()

    if not player:
        raise HTTPException(status_code=404, detail="Player not found")

    trophy_result = await session.execute(
        select(TrophySnapshot)
        .where(TrophySnapshot.player_id == player.id)
        .order_by(desc(TrophySnapshot.fetched_at))
        .limit(limit)
    )
    trophies = trophy_result.scalars().all()

    return [
        {
            "trophy_count": t.trophy_count,
            "ranking": t.ranking,
            "fetched_at": t.fetched_at.isoformat(),
        }
        for t in trophies
    ]


@router.post("/fetch")
async def trigger_fetch():
    """Manually trigger a data fetch"""
    try:
        await fetch_player_data()
        return {"status": "success", "message": "Data fetch completed"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
