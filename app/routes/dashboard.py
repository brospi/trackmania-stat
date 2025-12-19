from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Request, Depends, Query
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import (
    get_session,
    Player,
    TrophySnapshot,
    Campaign,
    CampaignMap,
    CampaignMapRecord,
)

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/")
async def dashboard(request: Request, session: AsyncSession = Depends(get_session)):
    """Main dashboard showing all tracked players"""
    # Get all players with their latest trophy data
    result = await session.execute(
        select(Player).order_by(Player.display_name)
    )
    players = result.scalars().all()

    # Get latest trophy snapshot for each player
    player_data = []
    for player in players:
        # Get latest trophy snapshot
        trophy_result = await session.execute(
            select(TrophySnapshot)
            .where(TrophySnapshot.player_id == player.id)
            .order_by(desc(TrophySnapshot.fetched_at))
            .limit(1)
        )
        latest_trophy = trophy_result.scalar_one_or_none()

        player_data.append({
            "player": player,
            "trophy_count": latest_trophy.trophy_count if latest_trophy else 0,
            "trophy_rank": latest_trophy.ranking if latest_trophy else None,
            "last_updated": latest_trophy.fetched_at if latest_trophy else None,
        })

    # Sort by trophy count descending
    player_data.sort(key=lambda x: x["trophy_count"], reverse=True)

    return templates.TemplateResponse(
        "dashboard.html",
        {"request": request, "players": player_data}
    )


@router.get("/player/{account_id}")
async def player_detail(
    request: Request,
    account_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Individual player stats page"""
    result = await session.execute(
        select(Player).where(Player.account_id == account_id)
    )
    player = result.scalar_one_or_none()

    if not player:
        return templates.TemplateResponse(
            "player.html",
            {"request": request, "player": None, "error": "Player not found"}
        )

    # Get trophy history
    trophy_result = await session.execute(
        select(TrophySnapshot)
        .where(TrophySnapshot.player_id == player.id)
        .order_by(desc(TrophySnapshot.fetched_at))
        .limit(100)
    )
    trophy_history = trophy_result.scalars().all()

    # Format for chart
    trophy_chart_data = [
        {
            "date": t.fetched_at.isoformat(),
            "count": t.trophy_count,
            "rank": t.ranking,
        }
        for t in reversed(trophy_history)
    ]

    return templates.TemplateResponse(
        "player.html",
        {
            "request": request,
            "player": player,
            "trophy_history": trophy_history,
            "trophy_chart_data": trophy_chart_data,
        }
    )


@router.get("/campaigns")
async def campaigns_list(request: Request, session: AsyncSession = Depends(get_session)):
    """List all campaigns"""
    result = await session.execute(
        select(Campaign).order_by(desc(Campaign.campaign_id))
    )
    campaigns = result.scalars().all()

    return templates.TemplateResponse(
        "campaigns.html",
        {"request": request, "campaigns": campaigns}
    )


async def get_available_timestamps(session: AsyncSession, campaign_id: int) -> list:
    """Get distinct fetch timestamps for this campaign's records."""
    maps_result = await session.execute(
        select(CampaignMap.id).where(CampaignMap.campaign_id == campaign_id)
    )
    map_ids = [m for m in maps_result.scalars().all()]

    if not map_ids:
        return []

    result = await session.execute(
        select(CampaignMapRecord.fetched_at)
        .where(CampaignMapRecord.campaign_map_id.in_(map_ids))
        .distinct()
        .order_by(desc(CampaignMapRecord.fetched_at))
    )
    timestamps = result.scalars().all()

    return [
        {
            "value": ts.isoformat(),
            "label": ts.strftime("%b %d, %Y %H:%M UTC"),
        }
        for ts in timestamps
    ]


@router.get("/campaigns/{campaign_id}")
async def campaign_detail(
    request: Request,
    campaign_id: int,
    as_of: Optional[str] = Query(None, description="ISO timestamp to view historical state"),
    session: AsyncSession = Depends(get_session),
):
    """Show campaign with all maps and player records, optionally at a historical point"""
    # Parse as_of timestamp if provided
    as_of_datetime = None
    if as_of:
        try:
            as_of_datetime = datetime.fromisoformat(as_of)
        except ValueError:
            pass

    # Get campaign
    result = await session.execute(
        select(Campaign)
        .where(Campaign.campaign_id == campaign_id)
        .options(selectinload(Campaign.maps))
    )
    campaign = result.scalar_one_or_none()

    if not campaign:
        return templates.TemplateResponse(
            "campaign_detail.html",
            {"request": request, "campaign": None, "error": "Campaign not found"}
        )

    # Get all players
    result = await session.execute(select(Player).order_by(Player.display_name))
    players = result.scalars().all()

    # Sort maps by position
    maps = sorted(campaign.maps, key=lambda m: m.position)

    # Get available timestamps for the slider
    available_timestamps = await get_available_timestamps(session, campaign.id)

    # Build records matrix: {map_id: {player_id: record}}
    records_matrix = {}
    for campaign_map in maps:
        if as_of_datetime:
            # TIME TRAVEL: Get latest record per player AS OF the selected date
            result = await session.execute(
                select(CampaignMapRecord)
                .where(CampaignMapRecord.campaign_map_id == campaign_map.id)
                .where(CampaignMapRecord.fetched_at <= as_of_datetime)
                .order_by(desc(CampaignMapRecord.fetched_at))
            )
        else:
            # CURRENT: Get latest record per player
            result = await session.execute(
                select(CampaignMapRecord)
                .where(CampaignMapRecord.campaign_map_id == campaign_map.id)
                .order_by(desc(CampaignMapRecord.fetched_at))
            )
        records = result.scalars().all()

        # Get latest record per player
        player_records = {}
        for record in records:
            if record.player_id not in player_records:
                player_records[record.player_id] = record
        records_matrix[campaign_map.id] = player_records

    return templates.TemplateResponse(
        "campaign_detail.html",
        {
            "request": request,
            "campaign": campaign,
            "maps": maps,
            "players": players,
            "records_matrix": records_matrix,
            "available_timestamps": available_timestamps,
            "selected_timestamp": as_of,
        }
    )


def calculate_lead_changes(players: list, all_records: list) -> list:
    """Analyze records chronologically to find when leadership changed."""
    pierre_id = next((p.id for p in players if p.display_name == "Pierre"), None)
    thibault_id = next((p.id for p in players if p.display_name == "Thibault"), None)

    # Track best times as we go through records chronologically
    pierre_best = None
    thibault_best = None
    lead_changes = []
    prev_leader = None
    last_change_minute = None

    for record in sorted(all_records, key=lambda r: r.fetched_at):
        # Update best times
        if record.player_id == pierre_id:
            if pierre_best is None or record.time_ms < pierre_best:
                pierre_best = record.time_ms
        elif record.player_id == thibault_id:
            if thibault_best is None or record.time_ms < thibault_best:
                thibault_best = record.time_ms

        # Determine current leader
        if pierre_best and thibault_best:
            if pierre_best < thibault_best:
                current_leader = "Pierre"
            elif thibault_best < pierre_best:
                current_leader = "Thibault"
            else:
                current_leader = "Tie"
        elif pierre_best:
            current_leader = "Pierre"
        elif thibault_best:
            current_leader = "Thibault"
        else:
            current_leader = None

        # Only record if leader changed and not same minute as last change
        current_minute = record.fetched_at.replace(second=0, microsecond=0)
        if current_leader != prev_leader and current_leader:
            if last_change_minute != current_minute:
                lead_changes.append({
                    "timestamp": record.fetched_at,
                    "leader": current_leader,
                    "pierre_time": pierre_best,
                    "thibault_time": thibault_best,
                })
                last_change_minute = current_minute
            else:
                # Same minute - update the last entry instead
                lead_changes[-1] = {
                    "timestamp": record.fetched_at,
                    "leader": current_leader,
                    "pierre_time": pierre_best,
                    "thibault_time": thibault_best,
                }
            prev_leader = current_leader

    return lead_changes


def prepare_chart_data(players: list, player_history: dict) -> dict:
    """Format data for Chart.js time series visualization."""
    datasets = []

    for player in players:
        records = player_history.get(player.id, [])
        data_points = []
        for r in records:
            data_points.append({
                "x": r.fetched_at.isoformat(),
                "y": r.time_ms / 1000,
            })

        color = "#3b82f6" if player.display_name == "Pierre" else "#ef4444"
        datasets.append({
            "label": player.display_name,
            "data": data_points,
            "borderColor": color,
            "backgroundColor": color,
        })

    return {"datasets": datasets}


@router.get("/campaigns/{campaign_id}/maps/{map_id}")
async def map_history(
    request: Request,
    campaign_id: int,
    map_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Show detailed history for a single map"""
    campaign_result = await session.execute(
        select(Campaign).where(Campaign.campaign_id == campaign_id)
    )
    campaign = campaign_result.scalar_one_or_none()

    map_result = await session.execute(
        select(CampaignMap).where(CampaignMap.id == map_id)
    )
    campaign_map = map_result.scalar_one_or_none()

    if not campaign or not campaign_map:
        return templates.TemplateResponse(
            "map_history.html",
            {"request": request, "error": "Map or Campaign not found"}
        )

    players_result = await session.execute(select(Player).order_by(Player.display_name))
    players = players_result.scalars().all()

    records_result = await session.execute(
        select(CampaignMapRecord)
        .where(CampaignMapRecord.campaign_map_id == map_id)
        .order_by(CampaignMapRecord.fetched_at.asc())
    )
    all_records = records_result.scalars().all()

    # Group records by player, keeping only improvements (better times)
    player_history = {}
    for record in all_records:
        if record.player_id not in player_history:
            player_history[record.player_id] = []
            player_history[record.player_id].append(record)
        else:
            # Only add if time improved (lower is better)
            prev_best = player_history[record.player_id][-1].time_ms
            if record.time_ms < prev_best:
                player_history[record.player_id].append(record)

    # Flatten filtered records for lead changes calculation
    filtered_records = []
    for records in player_history.values():
        filtered_records.extend(records)
    filtered_records.sort(key=lambda r: r.fetched_at)

    lead_changes = calculate_lead_changes(players, filtered_records)
    chart_data = prepare_chart_data(players, player_history)

    return templates.TemplateResponse(
        "map_history.html",
        {
            "request": request,
            "campaign": campaign,
            "map": campaign_map,
            "players": players,
            "player_history": player_history,
            "lead_changes": lead_changes,
            "chart_data": chart_data,
        }
    )
