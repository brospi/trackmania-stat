from __future__ import annotations

import base64
import time
import json
import httpx

from app.config import NADEO_EMAIL, NADEO_PASSWORD, USER_AGENT

UBI_APP_ID = "86263886-327a-4328-ac69-527f0d20a237"
UBI_AUTH_URL = "https://public-ubiservices.ubi.com/v3/profiles/sessions"
NADEO_AUTH_URL = "https://prod.trackmania.core.nadeo.online/v2/authentication/token/ubiservices"
NADEO_REFRESH_URL = "https://prod.trackmania.core.nadeo.online/v2/authentication/token/refresh"


class NadeoAuth:
    """Handles authentication with Nadeo API via Ubisoft credentials"""

    def __init__(self):
        self.access_token: str | None = None
        self.refresh_token: str | None = None
        self.token_expiry: float = 0
        self.audience: str = "NadeoLiveServices"

    def _decode_jwt_payload(self, token: str) -> dict:
        """Decode JWT payload without verification"""
        parts = token.split(".")
        if len(parts) != 3:
            return {}
        payload = parts[1]
        # Add padding if needed
        padding = 4 - len(payload) % 4
        if padding != 4:
            payload += "=" * padding
        try:
            decoded = base64.urlsafe_b64decode(payload)
            return json.loads(decoded)
        except Exception:
            return {}

    async def _get_ubisoft_ticket(self) -> str:
        """Get Ubisoft authentication ticket"""
        credentials = base64.b64encode(f"{NADEO_EMAIL}:{NADEO_PASSWORD}".encode()).decode()

        headers = {
            "Content-Type": "application/json",
            "Ubi-AppId": UBI_APP_ID,
            "Authorization": f"Basic {credentials}",
            "User-Agent": USER_AGENT,
        }

        async with httpx.AsyncClient() as client:
            response = await client.post(UBI_AUTH_URL, headers=headers, json={})
            response.raise_for_status()
            data = response.json()
            return data["ticket"]

    async def _get_nadeo_token(self, ubi_ticket: str) -> dict:
        """Exchange Ubisoft ticket for Nadeo access token"""
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"ubi_v1 t={ubi_ticket}",
            "User-Agent": USER_AGENT,
        }

        body = {"audience": self.audience}

        async with httpx.AsyncClient() as client:
            response = await client.post(NADEO_AUTH_URL, headers=headers, json=body)
            response.raise_for_status()
            return response.json()

    async def _refresh_access_token(self) -> dict:
        """Refresh the access token using refresh token"""
        headers = {
            "Authorization": f"nadeo_v1 t={self.refresh_token}",
            "User-Agent": USER_AGENT,
        }

        async with httpx.AsyncClient() as client:
            response = await client.post(NADEO_REFRESH_URL, headers=headers)
            response.raise_for_status()
            return response.json()

    async def authenticate(self) -> None:
        """Perform full authentication flow"""
        ubi_ticket = await self._get_ubisoft_ticket()
        tokens = await self._get_nadeo_token(ubi_ticket)
        self._store_tokens(tokens)

    def _store_tokens(self, tokens: dict) -> None:
        """Store tokens and parse expiry"""
        self.access_token = tokens["accessToken"]
        self.refresh_token = tokens["refreshToken"]

        payload = self._decode_jwt_payload(self.access_token)
        self.token_expiry = payload.get("exp", time.time() + 3600)

    async def get_access_token(self) -> str:
        """Get a valid access token, refreshing if needed"""
        # If no token or expired (with 5 min buffer)
        if not self.access_token or time.time() > (self.token_expiry - 300):
            if self.refresh_token:
                try:
                    tokens = await self._refresh_access_token()
                    self._store_tokens(tokens)
                except httpx.HTTPStatusError:
                    # Refresh failed, do full auth
                    await self.authenticate()
            else:
                await self.authenticate()

        return self.access_token

    def get_auth_header(self) -> dict:
        """Get authorization header for API requests"""
        return {"Authorization": f"nadeo_v1 t={self.access_token}"}


# Global auth instance
nadeo_auth = NadeoAuth()
