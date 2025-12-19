import logging
from datetime import datetime
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import (
    async_session,
    Player,
    MapRecord,
    TrophySnapshot,
    Campaign,
    CampaignMap,
    CampaignMapRecord,
)
from app.nadeo_api.client import nadeo_client
from app.config import load_players, CLUB_ID

logger = logging.getLogger(__name__)


async def sync_players_from_config():
    """Sync players from config file to database"""
    config_players = load_players()

    async with async_session() as session:
        for player_config in config_players:
            account_id = player_config.get("account_id")
            name = player_config.get("name", "")

            if not account_id:
                continue

            # Check if player exists
            result = await session.execute(
                select(Player).where(Player.account_id == account_id)
            )
            player = result.scalar_one_or_none()

            if not player:
                player = Player(
                    account_id=account_id,
                    display_name=name,
                )
                session.add(player)
                logger.info(f"Added player {name} ({account_id})")

        await session.commit()


async def fetch_trophy_rankings():
    """Fetch and store trophy rankings for all tracked players"""
    logger.info("Fetching trophy rankings...")

    async with async_session() as session:
        # Get all players
        result = await session.execute(select(Player))
        players = result.scalars().all()

        if not players:
            logger.info("No players to track")
            return

        account_ids = [p.account_id for p in players]
        player_map = {p.account_id: p for p in players}

        try:
            rankings = await nadeo_client.get_trophy_rankings(account_ids)

            for ranking in rankings:
                account_id = ranking.get("accountId")
                player = player_map.get(account_id)
                if not player:
                    continue

                trophy_count = ranking.get("countPoint", 0)

                # Get world ranking
                world_rank = None
                zones = ranking.get("zones", [])
                for zone in zones:
                    if zone.get("zoneName") == "World":
                        world_rank = zone.get("ranking", {}).get("position")
                        break

                snapshot = TrophySnapshot(
                    player_id=player.id,
                    trophy_count=trophy_count,
                    ranking=world_rank,
                )
                session.add(snapshot)

            await session.commit()
            logger.info(f"Stored trophy rankings for {len(rankings)} players")

        except Exception as e:
            logger.error(f"Error fetching trophy rankings: {e}")


async def sync_campaigns():
    """Sync official campaigns from API to database"""
    logger.info("Syncing campaigns...")

    try:
        campaigns = await nadeo_client.get_official_campaigns(length=20, offset=0)
    except Exception as e:
        logger.error(f"Error fetching campaign list: {e}")
        return

    synced_count = 0
    for campaign_data in campaigns:
        campaign_id = campaign_data.get("id")
        campaign_name = campaign_data.get("name", "")

        try:
            async with async_session() as session:
                # Check if campaign exists
                result = await session.execute(
                    select(Campaign).where(Campaign.campaign_id == campaign_id)
                )
                campaign = result.scalar_one_or_none()

                if campaign:
                    # Already exists, skip
                    continue

                # Parse timestamps
                start_ts = campaign_data.get("startTimestamp", 0)
                end_ts = campaign_data.get("endTimestamp", 0)

                campaign = Campaign(
                    campaign_id=campaign_id,
                    name=campaign_name,
                    season_uid=campaign_data.get("seasonUid"),
                    start_timestamp=datetime.fromtimestamp(start_ts) if start_ts else None,
                    end_timestamp=datetime.fromtimestamp(end_ts) if end_ts else None,
                )
                session.add(campaign)
                await session.flush()

                # Add maps for this campaign
                playlist = campaign_data.get("playlist", [])
                map_uids = [m.get("mapUid") for m in playlist]

                # Get map names and medal times
                map_info = await nadeo_client.get_map_info(map_uids)

                for map_data in playlist:
                    map_uid = map_data.get("mapUid")
                    info = map_info.get(map_uid, {})

                    campaign_map = CampaignMap(
                        campaign_id=campaign.id,
                        map_uid=map_uid,
                        map_name=info.get("name", f"Map {map_data.get('position', 0)}"),
                        position=map_data.get("position", 0),
                        author_time=info.get("authorTime"),
                        gold_time=info.get("goldTime"),
                        silver_time=info.get("silverTime"),
                        bronze_time=info.get("bronzeTime"),
                    )
                    session.add(campaign_map)

                await session.commit()
                logger.info(f"Added campaign: {campaign_name}")
                synced_count += 1

        except Exception as e:
            logger.error(f"Error syncing campaign {campaign_name}: {e}", exc_info=True)
            # Continue with next campaign

    logger.info(f"Synced {synced_count} new campaigns")


async def fetch_campaign_records_for_campaign(session, campaign, players, force_refresh=False):
    """Fetch player records for a single campaign's maps using club leaderboard.

    Uses club-filtered leaderboard endpoint for efficiency:
    - 1 API call per map (instead of searching through global leaderboard)
    - Returns only club members' records
    """
    # Get maps for this campaign
    result = await session.execute(
        select(CampaignMap).where(CampaignMap.campaign_id == campaign.id).order_by(CampaignMap.position)
    )
    campaign_maps = result.scalars().all()

    # Build player lookup by account_id
    player_map = {p.account_id: p for p in players}
    records_added = 0

    for campaign_map in campaign_maps:
        # Check if we need to fetch this map
        if not force_refresh:
            # Check if all players already have records for this map
            existing_count = 0
            for player in players:
                existing = await session.execute(
                    select(CampaignMapRecord)
                    .where(CampaignMapRecord.player_id == player.id)
                    .where(CampaignMapRecord.campaign_map_id == campaign_map.id)
                    .limit(1)
                )
                if existing.scalar_one_or_none():
                    existing_count += 1

            if existing_count == len(players):
                # All players already have records, skip this map
                continue

        try:
            # Get all club members' records in a single API call
            club_records = await nadeo_client.get_club_records_for_map(
                map_uid=campaign_map.map_uid,
                club_id=CLUB_ID,
            )

            # Match records to our tracked players
            for account_id, record in club_records.items():
                player = player_map.get(account_id)
                if not player:
                    continue

                time_ms = record.get("score", 0)

                # Get world ranking for this time (separate API call)
                world_position = await nadeo_client.get_world_position(
                    campaign_map.map_uid, time_ms
                )

                # Calculate medal based on actual medal times
                medal = campaign_map.get_medal_for_time(time_ms)

                campaign_record = CampaignMapRecord(
                    player_id=player.id,
                    campaign_map_id=campaign_map.id,
                    time_ms=time_ms,
                    rank=world_position,
                    medal=medal,
                )
                session.add(campaign_record)
                records_added += 1

        except Exception as e:
            logger.error(f"Error fetching club records for {campaign_map.map_name}: {e}")

    return records_added


async def fetch_campaign_records():
    """Fetch player records for campaign maps.

    Strategy:
    - Most recent campaign: always refresh (players may improve their times)
    - Older campaigns: only fetch if missing records (historical data)
    """
    logger.info("Fetching campaign records...")

    async with async_session() as session:
        # Get all players
        result = await session.execute(select(Player))
        players = result.scalars().all()

        if not players:
            return

        # Get all campaigns ordered by campaign_id (newest first)
        result = await session.execute(
            select(Campaign).order_by(Campaign.campaign_id.desc())
        )
        campaigns = result.scalars().all()

        if not campaigns:
            logger.info("No campaigns to fetch records for")
            return

        total_records = 0

        # Most recent campaign - always refresh
        most_recent = campaigns[0]
        logger.info(f"Refreshing records for current campaign: {most_recent.name}")
        records = await fetch_campaign_records_for_campaign(
            session, most_recent, players, force_refresh=True
        )
        total_records += records
        await session.commit()

        # Older campaigns - only fetch if missing
        for campaign in campaigns[1:]:
            logger.info(f"Checking old campaign: {campaign.name}")
            records = await fetch_campaign_records_for_campaign(
                session, campaign, players, force_refresh=False
            )
            if records > 0:
                logger.info(f"Added {records} missing records for {campaign.name}")
                total_records += records
                await session.commit()

        logger.info(f"Stored {total_records} campaign records total")


async def fetch_player_data():
    """Main job to fetch all player data"""
    logger.info(f"Starting data fetch at {datetime.utcnow()}")

    try:
        await sync_players_from_config()
        await fetch_trophy_rankings()
        await sync_campaigns()
        await fetch_campaign_records()
        logger.info("Data fetch completed successfully")
    except Exception as e:
        logger.error(f"Data fetch failed: {e}")
        raise


def run_fetch_job():
    """Wrapper to run async job in sync context for APScheduler"""
    import asyncio

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(fetch_player_data())
    finally:
        loop.close()
