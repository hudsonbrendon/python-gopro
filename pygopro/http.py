"""Async HTTP client (Open GoPro ``/gopro/*`` + legacy ``/gp/gpControl/*``).

Works over Camera-on-Home-Network (HTTPS :443, basic auth, camera root CA) and also over the
camera's own AP / USB network (plain HTTP :8080, no auth) by passing ``ssl=False``.
"""

from __future__ import annotations

import asyncio
import json
import re
import ssl as ssl_mod
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import aiohttp

from .const import CONTROLLER_UNAVAILABLE_MARKER, DANGEROUS_PATHS
from .exceptions import (
    GoProAuthError,
    GoProCommandError,
    GoProConnectionError,
    GoProControllerUnavailableError,
)
from .models import (
    CameraInfo,
    CameraState,
    CohnStatus,
    MediaFile,
    Preset,
    parse_media_list,
    parse_presets,
)
from .schema import Schema

DEFAULT_TIMEOUT = 10


def build_ssl_context(certificate: str) -> ssl_mod.SSLContext:
    """Trust only the camera's own root CA.

    Hostname checking is off: the server certificate is re-issued for the current IP by
    ``gpCertMgr`` and we may connect through a different address (mDNS name, old IP).
    Strict X.509 checks (default since Python 3.13) are relaxed: the camera-made certificates have
    no Authority Key Identifier, which strict mode rejects although the chain is valid.
    """
    ctx = ssl_mod.create_default_context(cadata=certificate)
    ctx.check_hostname = False
    ctx.verify_mode = ssl_mod.CERT_REQUIRED
    ctx.verify_flags &= ~getattr(ssl_mod, "VERIFY_X509_STRICT", 0)
    return ctx


class GoProHttp:
    """Thin async wrapper around the camera web server."""

    def __init__(
        self,
        host: str,
        *,
        username: str | None = None,
        password: str | None = None,
        certificate: str | None = None,
        session: aiohttp.ClientSession | None = None,
        port: int | None = None,
        ssl: bool | None = None,
        ssl_context: ssl_mod.SSLContext | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """``ssl_context`` lets callers build the context off the event loop (loading a CA blocks)."""
        self.host = host
        self._use_ssl = bool(certificate or ssl_context) if ssl is None else ssl
        self.port = port or (443 if self._use_ssl else 8080)
        self._auth = aiohttp.BasicAuth(username, password) if username and password else None
        self._ssl: ssl_mod.SSLContext | bool
        if ssl_context is not None:
            self._ssl = ssl_context
        elif self._use_ssl and certificate:
            self._ssl = build_ssl_context(certificate)
        else:
            self._ssl = self._use_ssl
        self._session = session
        self._own_session = session is None
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._lock = asyncio.Lock()

    # -- plumbing ------------------------------------------------------------------------------------

    @property
    def base_url(self) -> str:
        scheme = "https" if self._use_ssl else "http"
        default = 443 if self._use_ssl else 80
        port = "" if self.port == default else f":{self.port}"
        return f"{scheme}://{self.host}{port}"

    def url(self, path: str) -> str:
        return f"{self.base_url}{path if path.startswith('/') else '/' + path}"

    @property
    def auth(self) -> aiohttp.BasicAuth | None:
        return self._auth

    @property
    def ssl_context(self) -> ssl_mod.SSLContext | bool:
        return self._ssl

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._own_session = True
        return self._session

    async def close(self) -> None:
        if self._own_session and self._session and not self._session.closed:
            await self._session.close()

    async def __aenter__(self) -> GoProHttp:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def request(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        method: str = "GET",
        json_body: Any = None,
        raw: bool = False,
        timeout: float | None = None,
    ) -> Any:
        """Perform a request and decode JSON (or return bytes with ``raw=True``).

        Every request uses ``Connection: close``: the camera's civetweb drops idle connections
        after 1 s (``keep_alive_timeout_ms=1000``), so a pooled connection is usually dead and
        would surface as a bogus disconnect.
        """
        if any(path.startswith(p) for p in DANGEROUS_PATHS):
            raise GoProCommandError(f"{path} is blocked: it wedges the camera's control channel")
        for attempt in (1, 2):
            try:
                return await self._request_once(path, params, method, json_body, raw, timeout)
            except aiohttp.ServerDisconnectedError as err:
                if attempt == 2:
                    # A fresh connection closed without an answer: COHN does that for bad basic auth.
                    raise GoProAuthError("server closed the connection (missing or invalid credentials?)") from err
            except aiohttp.ClientOSError as err:
                if attempt == 2:
                    raise GoProConnectionError(f"{self.host}: {err!s}") from err
            await asyncio.sleep(0.3)
        raise GoProConnectionError(self.host)  # pragma: no cover

    async def _request_once(
        self, path: str, params: dict[str, Any] | None, method: str, json_body: Any, raw: bool, timeout: float | None
    ) -> Any:
        session = await self._get_session()
        to = aiohttp.ClientTimeout(total=timeout) if timeout else self._timeout
        try:
            async with session.request(
                method,
                self.url(path),
                params=params,
                json=json_body,
                auth=self._auth,
                ssl=self._ssl,
                timeout=to,
                headers={"Connection": "close"},
            ) as resp:
                body = await resp.read()
                if resp.status == 401:
                    raise GoProAuthError("credentials rejected")
                if resp.status == 503 and CONTROLLER_UNAVAILABLE_MARKER.encode() in body:
                    raise GoProControllerUnavailableError(
                        "camera web server cannot reach its settings controller (remove the battery to recover)"
                    )
                if resp.status >= 400:
                    raise GoProCommandError(
                        f"{method} {path} -> HTTP {resp.status}", resp.status, body.decode(errors="replace")[:500]
                    )
                if raw:
                    return body
                if not body.strip():
                    return {}
                try:
                    return json.loads(body)
                except ValueError:
                    return body.decode(errors="replace")
        except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError):
            raise
        except (aiohttp.ClientConnectorError, TimeoutError) as err:
            raise GoProConnectionError(f"{self.host}: {err!s}") from err
        except aiohttp.ClientResponseError as err:
            raise GoProCommandError(str(err), err.status) from err
        except aiohttp.ClientError as err:
            raise GoProConnectionError(f"{self.host}: {err!s}") from err

    async def stream(self, path: str, chunk_size: int = 1 << 16, headers: dict[str, str] | None = None) -> AsyncIterator[bytes]:
        """Stream a file (media download) chunk by chunk."""
        session = await self._get_session()
        try:
            async with session.get(
                self.url(path),
                auth=self._auth,
                ssl=self._ssl,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=None, sock_read=60),
            ) as resp:
                if resp.status >= 400:
                    raise GoProCommandError(f"GET {path} -> HTTP {resp.status}", resp.status)
                async for chunk in resp.content.iter_chunked(chunk_size):
                    yield chunk
        except aiohttp.ClientError as err:
            raise GoProConnectionError(str(err)) from err

    # -- reads ---------------------------------------------------------------------------------------

    async def get_version(self) -> str:
        return str((await self.request("/gopro/version")).get("version", ""))

    async def get_info(self) -> CameraInfo:
        return CameraInfo.from_json(await self.request("/gopro/camera/info"))

    async def get_state(self) -> CameraState:
        return CameraState.from_json(await self.request("/gopro/camera/state"))

    async def get_legacy_status(self) -> CameraState:
        """Same data as ``get_state`` through the legacy route (still works when /gopro/* is 503)."""
        return CameraState.from_json(await self.request("/gp/gpControl/status"))

    async def get_schema(self) -> Schema:
        return Schema.from_json(await self.request("/gp/gpControl", timeout=30))

    async def get_presets(self) -> list[Preset]:
        return parse_presets(await self.request("/gopro/camera/presets/get"))

    async def get_presets_raw(self) -> dict[str, Any]:
        return await self.request("/gopro/camera/presets/get")

    async def get_media_list(self) -> list[MediaFile]:
        return parse_media_list(await self.request("/gp/gpMediaList", timeout=30))

    async def get_last_captured(self) -> str | None:
        data = await self.request("/gopro/media/last_captured")
        if not data or not data.get("file"):
            return None
        return f"{data.get('folder', '')}/{data['file']}"

    async def get_media_info(self, path: str) -> dict[str, Any]:
        return await self.request("/gopro/media/info", {"path": path})

    async def get_date_time(self) -> dict[str, Any]:
        return await self.request("/gopro/camera/get_date_time")

    async def get_camera_name(self) -> str:
        return str((await self.request("/gopro/camera/name")).get("value", ""))

    async def get_cohn_status(self) -> CohnStatus:
        d = await self.request("/gopro/cohn/status")
        return CohnStatus(
            provisioned=d.get("status") == "COHN_PROVISIONED",
            state=re.sub(r"(?<!^)(?=[A-Z])", "_", str(d.get("state", "")).removeprefix("COHN_STATE_")).upper(),
            username=d.get("username", ""),
            password=d.get("password", ""),
            ip_address=d.get("ipaddress", ""),
            enabled=bool(d.get("enabled")),
            ssid=d.get("ssid", ""),
            mac_address=d.get("macaddress", ""),
        )

    async def get_mobile_offload_state(self) -> dict[str, Any]:
        return await self.request("/gp/gpControl/command/mobile_offload/get_state")

    async def get_beacon(self) -> dict[str, Any]:
        return await self.request("/gp/gpControl/command/system/get_beacon")

    async def get_analytics(self) -> bytes:
        return await self.request("/gopro/camera/analytics/get", raw=True)

    async def get_file_access_log(self) -> str:
        """``/fa_log``: recent file reads ("[R] 100GOPRO/GS010001.LRV")."""
        body = await self.request("/fa_log", raw=True)
        return body.decode(errors="replace")

    async def get_root_ca(self) -> str:
        return (await self.request("/GoProRootCA.crt", raw=True)).decode()

    async def get_webcam_status(self) -> dict[str, Any]:
        return await self.request("/gopro/webcam/status")

    # -- media ---------------------------------------------------------------------------------------

    @staticmethod
    def media_path(path: str) -> str:
        return f"/videos/DCIM/{path.lstrip('/')}"

    async def get_thumbnail(self, path: str) -> bytes:
        return await self.request("/gopro/media/thumbnail", {"path": path}, raw=True, timeout=30)

    async def get_screennail(self, path: str) -> bytes:
        return await self.request("/gopro/media/screennail", {"path": path}, raw=True, timeout=30)

    async def get_gpmf(self, path: str) -> bytes:
        return await self.request("/gopro/media/gpmf", {"path": path}, raw=True, timeout=60)

    async def get_telemetry(self, path: str) -> bytes:
        return await self.request("/gopro/media/telemetry", {"path": path}, raw=True, timeout=60)

    async def download(self, path: str) -> AsyncIterator[bytes]:
        async for chunk in self.stream(self.media_path(path)):
            yield chunk

    async def delete_file(self, path: str) -> None:
        await self.request("/gopro/media/delete/file", {"path": path})

    async def delete_last(self) -> None:
        await self.request("/gp/gpControl/command/storage/delete/last")

    async def delete_all(self) -> None:
        await self.request("/gp/gpControl/command/storage/delete/all", timeout=120)

    async def hilight_file(self, path: str, ms: int | None = None) -> None:
        params: dict[str, Any] = {"path": path}
        if ms is not None:
            params["ms"] = ms
        await self.request("/gopro/media/hilight/file", params)

    async def hilight_remove(self, path: str, ms: int | None = None) -> None:
        params: dict[str, Any] = {"path": path}
        if ms is not None:
            params["ms"] = ms
        await self.request("/gopro/media/hilight/remove", params)

    async def set_turbo_transfer(self, enabled: bool) -> None:
        await self.request("/gopro/media/turbo_transfer", {"p": int(enabled)})

    # -- control -------------------------------------------------------------------------------------

    async def keep_alive(self) -> None:
        await self.request("/gopro/camera/keep_alive")

    async def shutter(self, start: bool) -> None:
        await self.request(f"/gopro/camera/shutter/{'start' if start else 'stop'}")

    async def set_setting(self, setting_id: int, option_id: int) -> None:
        await self.request("/gopro/camera/setting", {"setting": setting_id, "option": option_id})

    async def load_preset(self, preset_id: int) -> None:
        await self.request("/gopro/camera/presets/load", {"id": preset_id})

    async def load_preset_group(self, group_id: int) -> None:
        await self.request("/gopro/camera/presets/set_group", {"id": group_id})

    async def set_date_time(self, when: datetime, tz_offset_minutes: int | None = None, dst: bool = False) -> None:
        params: dict[str, Any] = {
            "date": f"{when.year}_{when.month}_{when.day}",
            "time": f"{when.hour}_{when.minute}_{when.second}",
        }
        if tz_offset_minutes is not None:
            params["tzone"] = tz_offset_minutes
            params["dst"] = int(dst)
        await self.request("/gopro/camera/set_date_time", params)

    async def set_digital_zoom(self, percent: int) -> None:
        await self.request("/gopro/camera/digital_zoom", {"percent": max(0, min(100, int(percent)))})

    async def set_client_info(self) -> None:
        """Tell the camera a third-party client is in control (Open GoPro analytics)."""
        await self.request("/gopro/camera/analytics/set_client_info")

    async def set_camera_control(self, external: bool) -> None:
        """Claim (``True``) / release the UI so the camera shows "external control"."""
        await self.request("/gopro/camera/control/set_ui_controller", {"p": 2 if external else 0})

    async def start_preview(self, port: int | None = None) -> None:
        params = {"port": port} if port else None
        await self.request("/gopro/camera/stream/start", params)

    async def stop_preview(self) -> None:
        await self.request("/gopro/camera/stream/stop")

    # legacy commands (found in gpHttpServer's command_handler_table) --------------------------------

    async def legacy(self, command: str, **params: Any) -> Any:
        """``/gp/gpControl/command/<command>`` with ``p=`` style parameters."""
        return await self.request(f"/gp/gpControl/command/{command.strip('/')}", params or None)

    async def locate(self, on: bool) -> None:
        """Make the camera beep/blink so it can be found."""
        await self.legacy("system/locate", p=int(on))

    async def sleep(self) -> None:
        """Put the camera to sleep (BLE stays up so it can be woken)."""
        await self.legacy("system/sleep")

    async def tag_moment(self) -> None:
        """Add a HiLight to the current recording (Open GoPro route, legacy fallback)."""
        try:
            await self.request("/gopro/media/hilight/moment")
        except GoProCommandError:
            await self.legacy("storage/tag_moment")

    async def protune_reset(self) -> None:
        await self.legacy("protune/reset")

    async def set_photo_timer(self, seconds: int) -> None:
        await self.legacy("photo_timer", p=seconds)

    async def clear_new_media_flag(self) -> None:
        await self.legacy("mobile_offload/clear_new_media_flag")
