"""Client for the camera endpoints added to Mirror Home by device/patches."""
from __future__ import annotations

import httpx


class MirrorCamera:
    def __init__(self, host: str, token: str, client: httpx.Client, port: int = 8787):
        self._base = f"http://{host}:{port}/api/v1"
        self._headers = {"Authorization": f"Bearer {token}"}
        self._client = client

    def _get(self, path: str, timeout: float = 5) -> httpx.Response:
        response = self._client.get(self._base + path, headers=self._headers, timeout=timeout)
        response.raise_for_status()
        return response

    def info(self) -> dict:
        return self._get("/camera").json()

    def frame(self) -> bytes:
        """Latest low-resolution preview frame, JPEG."""
        return self._get("/camera/frame").content

    def still(self) -> bytes:
        """A full-resolution photo, JPEG. Slow: the camera has to switch modes."""
        response = self._client.post(self._base + "/camera/still", headers=self._headers, timeout=20)
        response.raise_for_status()
        return response.content

    def sleeping(self) -> bool:
        return bool(self._get("/automation").json().get("sleeping", False))
