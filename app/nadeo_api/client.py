from __future__ import annotations

import asyncio
import time
import httpx
from typing import Any

from app.nadeo_api.auth import nadeo_auth
from app.config import USER_AGENT

CORE_API_BASE = "https://prod.trackmania.core.nadeo.online"
LIVE_API_BASE = "https://live-services.trackmania.nadeo.live"


class RateLimiter:
    """Simple rate limiter to respect API limits (~1 req/sec)"""

    def __init__(self, requests_per_second: float = 1.0):
        self.min_interval = 1.0 / requests_per_second
        self.last_request_time = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self):
        async with self._lock:
            now = time.time()
            wait_time = self.min_interval - (now - self.last_request_time)
            if wait_time > 0:
                await asyncio.sleep(wait_time)
            self.last_request_time = time.time()


class NadeoClient:
    """Client for Nadeo Trackmania API with rate limiting"""

    def __init__(self):
        self.rate_limiter = RateLimiter(requests_per_second=1.0)

    async def _request(
        self,
        method: str,
        url: str,
        headers: dict | None = None,
        json: Any = None,
        params: dict | None = None,
    ) -> dict | list:
        """Make a rate-limited request to the API"""
        await self.rate_limiter.acquire()

        token = await nadeo_auth.get_access_token()
        request_headers = {
            "Authorization": f"nadeo_v1 t={token}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
        }
        if headers:
            request_headers.update(headers)

        async with httpx.AsyncClient() as client:
            response = await client.request(
                method=method,
                url=url,
                headers=request_headers,
                json=json,
                params=params,
                timeout=30.0,
            )
            response.raise_for_status()
            return response.json()

    async def get_player_display_names(self, account_ids: list[str]) -> dict[str, str]:
        """
        Get display names for a list of account IDs.
        Note: This uses the deprecated Core API endpoint. For production,
        consider using the OAuth API at api.trackmania.com instead.

        Returns: {account_id: display_name}
        """
        if not account_ids:
            return {}

        # Batch by 50 (API limit)
        results = {}
        for i in range(0, len(account_ids), 50):
            batch = account_ids[i : i + 50]
            account_list = ",".join(batch)

            url = f"{CORE_API_BASE}/accounts/displayNames/"
            try:
                data = await self._request("GET", url, params={"accountIdList": account_list})
                for item in data:
                    results[item["accountId"]] = item["displayName"]
            except httpx.HTTPStatusError as e:
                # If Core API fails (deprecated), return empty
                if e.response.status_code == 401:
                    # Need OAuth token - for now just skip
                    pass
                raise

        return results

    async def get_trophy_rankings(self, account_ids: list[str]) -> list[dict]:
        """
        Get trophy rankings for players.

        Returns list of:
        {
            "accountId": str,
            "countPoint": int,
            "echelon": int,
            "zones": [{"zoneName": str, "ranking": {"position": int}}]
        }
        """
        if not account_ids:
            return []

        url = f"{LIVE_API_BASE}/api/token/leaderboard/trophy/player"
        body = {"listPlayer": [{"accountId": aid} for aid in account_ids]}

        data = await self._request("POST", url, json=body)
        return data.get("rankings", [])

    async def get_map_leaderboard_top(
        self,
        map_uid: str,
        length: int = 100,
        offset: int = 0,
        group_uid: str = "Personal_Best",
    ) -> list[dict]:
        """
        Get top records for a map.

        Returns list of:
        {
            "accountId": str,
            "position": int,
            "score": int (time in ms)
        }
        """
        url = f"{LIVE_API_BASE}/api/token/leaderboard/group/{group_uid}/map/{map_uid}/top"
        params = {"length": length, "offset": offset, "onlyWorld": "true"}

        data = await self._request("GET", url, params=params)
        tops = data.get("tops", [])
        if tops:
            return tops[0].get("top", [])
        return []

    async def get_map_records_by_accounts(
        self,
        map_id: str,
        account_ids: list[str],
    ) -> list[dict]:
        """
        Get records for specific accounts on a map.

        Returns list of:
        {
            "accountId": str,
            "mapId": str,
            "recordScore": {"time": int, "score": int},
            "medal": int (0=None, 1=Bronze, 2=Silver, 3=Gold, 4=Author)
        }
        """
        if not account_ids:
            return []

        url = f"{CORE_API_BASE}/v2/mapRecords/by-account/"
        account_list = ",".join(account_ids)
        params = {"accountIdList": account_list, "mapId": map_id}

        try:
            data = await self._request("GET", url, params=params)
            return data if isinstance(data, list) else []
        except httpx.HTTPStatusError:
            return []

    async def get_record_position_for_score(
        self,
        map_uid: str,
        score: int,
        group_uid: str = "Personal_Best",
    ) -> dict:
        """
        Get the position for a specific score on a map's leaderboard.

        Returns:
        {
            "tops": [{"top": [{"position": int, "score": int}]}]
        }
        """
        url = f"{LIVE_API_BASE}/api/token/leaderboard/group/{group_uid}/map/{map_uid}/surround/0/0"
        params = {"score": score, "onlyWorld": "true"}

        data = await self._request("GET", url, params=params)
        return data

    async def get_world_position(self, map_uid: str, score: int) -> int | None:
        """
        Get the world ranking position for a specific time on a map.

        Returns the position as an integer, or None if not found.
        """
        try:
            data = await self.get_record_position_for_score(map_uid, score)
            tops = data.get("tops", [])
            if tops and tops[0].get("top"):
                return tops[0]["top"][0].get("position")
        except Exception:
            pass
        return None

    async def get_official_campaigns(self, length: int = 20, offset: int = 0) -> list[dict]:
        """
        Get official seasonal campaigns.

        Returns list of:
        {
            "id": int,
            "name": str,
            "seasonUid": str,
            "startTimestamp": int,
            "endTimestamp": int,
            "playlist": [{"mapUid": str, "position": int}]
        }
        """
        url = f"{LIVE_API_BASE}/api/token/campaign/official"
        params = {"length": length, "offset": offset}

        data = await self._request("GET", url, params=params)
        return data.get("campaignList", [])

    async def get_map_info(self, map_uids: list[str]) -> dict[str, dict]:
        """
        Get map information including names and medal times.

        Returns: {map_uid: {"name": str, "author": str, "authorTime": int, ...}}
        """
        if not map_uids:
            return {}

        result = {}

        # Fetch each map individually to get medal times
        for map_uid in map_uids:
            try:
                url = f"{LIVE_API_BASE}/api/token/map/{map_uid}"
                data = await self._request("GET", url)
                result[map_uid] = {
                    "name": data.get("name", ""),
                    "author": data.get("author", ""),
                    "authorTime": data.get("authorTime"),
                    "goldTime": data.get("goldTime"),
                    "silverTime": data.get("silverTime"),
                    "bronzeTime": data.get("bronzeTime"),
                }
            except httpx.HTTPStatusError:
                result[map_uid] = {"name": f"Map {map_uid[:8]}"}

        return result

    async def get_club_map_leaderboard(
        self,
        map_uid: str,
        club_id: int,
        length: int = 100,
        offset: int = 0,
        group_uid: str = "Personal_Best",
    ) -> list[dict]:
        """
        Get map leaderboard filtered by club members.
        Much faster than searching global leaderboard.

        Returns list of:
        {
            "accountId": str,
            "position": int (global position),
            "score": int (time in ms)
        }
        """
        url = f"{LIVE_API_BASE}/api/token/leaderboard/group/{group_uid}/map/{map_uid}/club/{club_id}/top"
        params = {"length": length, "offset": offset}

        try:
            data = await self._request("GET", url, params=params)
            return data.get("top", [])
        except httpx.HTTPStatusError:
            return []

    async def get_club_records_for_map(
        self,
        map_uid: str,
        club_id: int,
        group_uid: str = "Personal_Best",
    ) -> dict[str, dict]:
        """
        Get all club members' records on a map in a single API call.

        Returns: {account_id: {"position": int, "score": int}}
        """
        records = await self.get_club_map_leaderboard(
            map_uid=map_uid,
            club_id=club_id,
            length=100,  # Should be enough for a small club
            group_uid=group_uid,
        )

        result = {}
        for record in records:
            account_id = record.get("accountId")
            if account_id:
                result[account_id] = {
                    "position": record.get("position"),
                    "score": record.get("score"),
                }
        return result


# Global client instance
nadeo_client = NadeoClient()
