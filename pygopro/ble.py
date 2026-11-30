"""Async BLE client (Open GoPro over GATT), using bleak.

Validated live on a MAX2 (H24.02.01.34.00):

* Notifications on the response characteristics require an encrypted link; the first
  ``start_notify`` fails with "Encryption is insufficient" and makes macOS/BlueZ pair. The camera
  must be in pairing mode (Preferences > Connections > Connect Device) the first time.
* Messages must fit in one write (MTU 515 on macOS); continuation packets written with response
  are rejected with GATT error 0xD1.
* Protobuf queries (feature 0xF5) go to the *query* characteristic, commands (0xF1) and network
  management (0x02) to their own characteristics.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from .const import (
    ACTION_CLEAR_COHN_CERT,
    ACTION_CONNECT,
    ACTION_CONNECT_NEW,
    ACTION_CREATE_COHN_CERT,
    ACTION_GET_COHN_CERT,
    ACTION_GET_COHN_STATUS,
    ACTION_GET_LAST_MEDIA,
    ACTION_NOTIF_PROVISIONING,
    ACTION_NOTIF_SCAN,
    ACTION_SCAN_ENTRIES,
    ACTION_SCAN_START,
    ACTION_SET_CAMERA_CONTROL,
    ACTION_SET_COHN_SETTING,
    ACTION_SET_TURBO,
    FEATURE_COMMAND,
    FEATURE_NETWORK,
    FEATURE_QUERY,
    KEEP_ALIVE_SETTING,
    KEEP_ALIVE_VALUE,
    UUID_AP_PASSWORD,
    UUID_AP_SSID,
    UUID_COMMAND,
    UUID_COMMAND_RESP,
    UUID_NETWORK,
    UUID_NETWORK_RESP,
    UUID_QUERY,
    UUID_QUERY_RESP,
    UUID_SETTINGS,
    UUID_SETTINGS_RESP,
    BleCommand,
    BleQuery,
    CohnState,
    ProvisioningState,
)
from .exceptions import GoProBleError
from .models import AccessPoint, CohnCredentials, CohnStatus, HardwareInfo
from .protocol import (
    Reassembler,
    as_int,
    fragment,
    parse_id_values,
    parse_tlv,
    pb_decode,
    pb_encode,
    pb_first,
    pb_str,
    tlv_command,
)

if TYPE_CHECKING:
    from bleak import BleakClient
    from bleak.backends.device import BLEDevice

_LOGGER = logging.getLogger(__name__)
_PROTO_FEATURES = (FEATURE_NETWORK, FEATURE_COMMAND, FEATURE_QUERY)
RESPONSE_UUIDS = (UUID_COMMAND_RESP, UUID_SETTINGS_RESP, UUID_QUERY_RESP, UUID_NETWORK_RESP)

ClientFactory = Callable[["BLEDevice | str"], "asyncio.Future[BleakClient]"]


class GoProBle:
    """One BLE session with a camera.

    ``connect_func`` lets Home Assistant pass ``bleak_retry_connector.establish_connection``;
    by default a plain ``BleakClient`` is used.
    """

    def __init__(
        self,
        device: BLEDevice | str,
        *,
        connect_func: Callable[..., Any] | None = None,
        timeout: float = 15.0,
        pair: bool = True,
    ) -> None:
        self._device = device
        self._connect_func = connect_func
        self._timeout = timeout
        self._pair = pair
        self._client: BleakClient | None = None
        self._asm = {u: Reassembler() for u in RESPONSE_UUIDS}
        self._waiters: dict[Any, asyncio.Queue[bytes]] = {}
        self._lock = asyncio.Lock()
        self.status_callbacks: list[Callable[[dict[int, bytes]], None]] = []
        self.setting_callbacks: list[Callable[[dict[int, bytes]], None]] = []

    # -- connection ----------------------------------------------------------------------------------

    @property
    def connected(self) -> bool:
        return bool(self._client and self._client.is_connected)

    @property
    def mtu(self) -> int:
        try:
            return int(self._client.mtu_size) if self._client else 23
        except Exception:
            return 23

    async def connect(self) -> None:
        from bleak import BleakClient

        if self.connected:
            return
        if self._connect_func is not None:
            self._client = await self._connect_func(BleakClient, self._device, getattr(self._device, "name", "GoPro"))
        else:
            self._client = BleakClient(self._device, timeout=self._timeout)
            await self._client.connect()
        if self._pair:
            with contextlib.suppress(Exception):  # macOS pairs implicitly; some backends lack pair()
                await self._client.pair()
        last: Exception | None = None
        for _ in range(12):
            try:
                for uuid in RESPONSE_UUIDS:
                    await self._client.start_notify(uuid, self._on_notify)
                break
            except Exception as err:
                last = err
                _LOGGER.debug("waiting for encryption/pairing: %s", err)
                await asyncio.sleep(5)
        else:
            await self.disconnect()
            raise GoProBleError(f"could not enable notifications (camera not paired?): {last}")

    async def disconnect(self) -> None:
        if self._client:
            with contextlib.suppress(Exception):
                await self._client.disconnect()
        self._client = None

    async def __aenter__(self) -> GoProBle:
        await self.connect()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.disconnect()

    # -- transport -----------------------------------------------------------------------------------

    def _on_notify(self, char: Any, data: bytearray) -> None:
        uuid = str(getattr(char, "uuid", char)).lower()
        asm = self._asm.get(uuid)
        if asm is None:
            return
        msg = asm.feed(bytes(data))
        _LOGGER.debug(
            "notify %s %d bytes head=%02x -> %s",
            uuid[4:8],
            len(data),
            data[0] if data else 0,
            f"message {len(msg)} bytes" if msg else "partial",
        )
        if msg is None or not msg:
            return
        if msg[0] in _PROTO_FEATURES and len(msg) >= 2:
            key: Any = ("pb", msg[0], msg[1])
            payload = msg[2:]
        elif uuid == UUID_QUERY_RESP and msg[0] in (BleQuery.NOTIF_STATUS_VALUE, BleQuery.NOTIF_SETTING_VALUE):
            values = parse_id_values(msg[2:])
            cbs = self.status_callbacks if msg[0] == BleQuery.NOTIF_STATUS_VALUE else self.setting_callbacks
            for cb in cbs:
                cb(values)
            return
        else:
            key, payload = ("tlv", uuid, msg[0]), msg
        self._queue(key).put_nowait(payload)

    def _queue(self, key: Any) -> asyncio.Queue[bytes]:
        return self._waiters.setdefault(key, asyncio.Queue())

    async def _write(self, uuid: str, payload: bytes) -> None:
        if not self._client:
            raise GoProBleError("not connected")
        for packet in fragment(payload, max(20, self.mtu - 3)):
            await self._client.write_gatt_char(uuid, packet, response=True)

    async def _wait(self, key: Any, timeout: float | None = None) -> bytes:
        try:
            return await asyncio.wait_for(self._queue(key).get(), timeout or self._timeout)
        except TimeoutError as err:
            raise GoProBleError(f"timeout waiting for {key}") from err

    async def tlv(self, uuid: str, resp_uuid: str, command_id: int, *params: bytes, timeout: float | None = None) -> bytes:
        """Send a TLV message and return the full response ``[id][status][payload...]``."""
        async with self._lock:
            q = self._queue(("tlv", resp_uuid, command_id))
            while not q.empty():
                q.get_nowait()
            await self._write(uuid, tlv_command(command_id, *params))
            resp = await self._wait(("tlv", resp_uuid, command_id), timeout)
        if len(resp) > 1 and resp[1] != 0:
            raise GoProBleError(f"command 0x{command_id:02x} failed with status {resp[1]}")
        return resp

    async def proto(
        self,
        uuid: str,
        feature: int,
        action: int,
        fields: list[tuple[int, Any]] | None = None,
        *,
        response_action: int | None = None,
        timeout: float | None = None,
    ) -> dict[int, list[Any]]:
        key = ("pb", feature, response_action if response_action is not None else action | 0x80)
        async with self._lock:
            q = self._queue(key)
            while not q.empty():
                q.get_nowait()
            await self._write(uuid, bytes([feature, action]) + pb_encode(fields or []))
            return pb_decode(await self._wait(key, timeout))

    async def wait_proto(self, feature: int, action: int, timeout: float = 30) -> dict[int, list[Any]]:
        return pb_decode(await self._wait(("pb", feature, action), timeout))

    # -- commands ------------------------------------------------------------------------------------

    async def get_hardware_info(self) -> HardwareInfo:
        resp = await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.GET_HARDWARE_INFO)
        f = [v.decode(errors="replace") if isinstance(v, bytes) else v for v in parse_tlv(resp[2:])]
        raw = parse_tlv(resp[2:])
        return HardwareInfo(
            model_number=as_int(raw[0]) if raw else 0,
            model_name=f[1] if len(f) > 1 else "",
            firmware_version=f[3] if len(f) > 3 else "",
            serial_number=f[4] if len(f) > 4 else "",
            ap_ssid=f[5] if len(f) > 5 else "",
            ap_mac=f[6] if len(f) > 6 else "",
        )

    async def get_open_gopro_version(self) -> str:
        resp = await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.GET_OPEN_GOPRO_VERSION)
        parts = parse_tlv(resp[2:])
        return ".".join(str(as_int(p)) for p in parts) if parts else ""

    async def shutter(self, start: bool) -> None:
        await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.SET_SHUTTER, bytes([int(start)]))

    async def sleep(self) -> None:
        await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.SLEEP)

    async def hilight(self) -> None:
        await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.HILIGHT_MOMENT)

    async def set_ap(self, enabled: bool) -> None:
        """Camera access point on/off. Turning it on drops the home-network (STA) link."""
        await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.SET_AP_CONTROL, bytes([int(enabled)]))

    async def load_preset_group(self, group_id: int) -> None:
        await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.LOAD_PRESET_GROUP, group_id.to_bytes(2, "big"))

    async def load_preset(self, preset_id: int) -> None:
        await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.LOAD_PRESET, preset_id.to_bytes(4, "big"))

    async def set_third_party_client(self) -> None:
        await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.SET_THIRD_PARTY_CLIENT)

    async def get_date_time(self) -> datetime:
        r = await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.GET_DATE_TIME)
        p = r[3:]
        return datetime(p[0] << 8 | p[1], p[2], p[3], p[4], p[5], p[6])

    async def set_date_time(self, when: datetime) -> None:
        payload = bytes([when.year >> 8, when.year & 0xFF, when.month, when.day, when.hour, when.minute, when.second])
        await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.SET_DATE_TIME, payload)

    async def set_local_date_time(self, when: datetime, tz_offset_minutes: int, dst: bool = False) -> None:
        payload = bytes([when.year >> 8, when.year & 0xFF, when.month, when.day, when.hour, when.minute, when.second])
        tz = tz_offset_minutes.to_bytes(2, "big", signed=True)
        await self.tlv(UUID_COMMAND, UUID_COMMAND_RESP, BleCommand.SET_LOCAL_DATE_TIME, payload, tz, bytes([int(dst)]))

    async def set_setting(self, setting_id: int, value: int, size: int = 1) -> None:
        await self.tlv(UUID_SETTINGS, UUID_SETTINGS_RESP, setting_id, value.to_bytes(size, "big"))

    async def keep_alive(self) -> bool:
        """Poke the camera so it stays (or wakes) up.

        While it is still booting the camera may answer status 1; the link itself is what wakes it,
        so that is reported as ``False`` instead of raising.
        """
        try:
            await self.set_setting(KEEP_ALIVE_SETTING, KEEP_ALIVE_VALUE)
        except GoProBleError as err:
            if "failed with status" not in str(err):
                raise
            return False
        return True

    async def get_statuses(self, *status_ids: int) -> dict[int, bytes]:
        async with self._lock:
            key = ("tlv", UUID_QUERY_RESP, int(BleQuery.GET_STATUS_VALUES))
            q = self._queue(key)
            while not q.empty():
                q.get_nowait()
            await self._write(UUID_QUERY, bytes([BleQuery.GET_STATUS_VALUES, *status_ids]))
            resp = await self._wait(key)
        return parse_id_values(resp[2:])

    async def get_settings(self, *setting_ids: int) -> dict[int, bytes]:
        async with self._lock:
            key = ("tlv", UUID_QUERY_RESP, int(BleQuery.GET_SETTING_VALUES))
            q = self._queue(key)
            while not q.empty():
                q.get_nowait()
            await self._write(UUID_QUERY, bytes([BleQuery.GET_SETTING_VALUES, *setting_ids]))
            resp = await self._wait(key)
        return parse_id_values(resp[2:])

    async def register_status(self, *status_ids: int) -> dict[int, bytes]:
        async with self._lock:
            key = ("tlv", UUID_QUERY_RESP, int(BleQuery.REGISTER_STATUS_VALUES))
            await self._write(UUID_QUERY, bytes([BleQuery.REGISTER_STATUS_VALUES, *status_ids]))
            resp = await self._wait(key)
        return parse_id_values(resp[2:])

    async def read_ap_credentials(self) -> tuple[str, str]:
        if not self._client:
            raise GoProBleError("not connected")
        ssid = (await self._client.read_gatt_char(UUID_AP_SSID)).decode(errors="replace")
        password = (await self._client.read_gatt_char(UUID_AP_PASSWORD)).decode(errors="replace")
        return ssid, password

    # -- protobuf features ---------------------------------------------------------------------------

    async def set_camera_control(self, external: bool = True) -> None:
        await self.proto(UUID_COMMAND, FEATURE_COMMAND, ACTION_SET_CAMERA_CONTROL, [(1, 2 if external else 0)])

    async def set_turbo_transfer(self, enabled: bool) -> None:
        await self.proto(UUID_COMMAND, FEATURE_COMMAND, ACTION_SET_TURBO, [(1, int(enabled))])

    async def get_last_captured(self) -> str | None:
        r = await self.proto(UUID_QUERY, FEATURE_QUERY, ACTION_GET_LAST_MEDIA)
        media = pb_first(r, 2)
        if not isinstance(media, bytes):
            return None
        m = pb_decode(media)
        return f"{pb_str(m, 1)}/{pb_str(m, 2)}"

    async def scan_networks(self, timeout: float = 40) -> list[AccessPoint]:
        start = await self.proto(UUID_NETWORK, FEATURE_NETWORK, ACTION_SCAN_START)
        _LOGGER.debug("scan start: %s", start)
        while True:
            n = await self.wait_proto(FEATURE_NETWORK, ACTION_NOTIF_SCAN, timeout)
            state = pb_first(n, 1, 0)
            if state == 5:  # EnumScanning.SCANNING_SUCCESS
                break
            if state not in (0, 1, 2):
                raise GoProBleError(f"scan failed (state {state})")
        scan_id = pb_first(n, 2, 0)
        r = await self.proto(UUID_NETWORK, FEATURE_NETWORK, ACTION_SCAN_ENTRIES, [(1, 0), (2, 100), (3, scan_id)])
        out = []
        for raw in r.get(3, []):
            e = pb_decode(raw)
            out.append(AccessPoint(pb_str(e, 1), int(pb_first(e, 2, 0)), int(pb_first(e, 4, 0)), int(pb_first(e, 5, 0))))
        return sorted(out, key=lambda a: -a.signal_bars)

    async def _await_provisioning(self, timeout: float) -> ProvisioningState:
        while True:
            n = await self.wait_proto(FEATURE_NETWORK, ACTION_NOTIF_PROVISIONING, timeout)
            state = ProvisioningState(int(pb_first(n, 1, 0)))
            if state not in (ProvisioningState.UNKNOWN, ProvisioningState.NEVER_STARTED, ProvisioningState.STARTED):
                return state

    async def connect_new_network(self, ssid: str, password: str, timeout: float = 60) -> ProvisioningState:
        """Join a Wi-Fi network (the camera requires a scan first)."""
        await self.scan_networks()
        await self.proto(UUID_NETWORK, FEATURE_NETWORK, ACTION_CONNECT_NEW, [(1, ssid), (2, password)])
        state = await self._await_provisioning(timeout)
        if state not in (ProvisioningState.SUCCESS_NEW_AP, ProvisioningState.SUCCESS_OLD_AP):
            raise GoProBleError(f"provisioning failed: {state.name}")
        return state

    async def connect_known_network(self, ssid: str, timeout: float = 60) -> ProvisioningState:
        await self.scan_networks()
        await self.proto(UUID_NETWORK, FEATURE_NETWORK, ACTION_CONNECT, [(1, ssid)])
        state = await self._await_provisioning(timeout)
        if state not in (ProvisioningState.SUCCESS_NEW_AP, ProvisioningState.SUCCESS_OLD_AP):
            raise GoProBleError(f"provisioning failed: {state.name}")
        return state

    async def cohn_create_certificate(self, override: bool = True) -> None:
        r = await self.proto(UUID_COMMAND, FEATURE_COMMAND, ACTION_CREATE_COHN_CERT, [(1, int(override))])
        if pb_first(r, 1) != 1:
            raise GoProBleError(f"create COHN cert failed: {r}")

    async def cohn_clear_certificate(self) -> None:
        r = await self.proto(UUID_COMMAND, FEATURE_COMMAND, ACTION_CLEAR_COHN_CERT)
        if pb_first(r, 1) != 1:
            raise GoProBleError(f"clear COHN cert failed: {r}")

    async def cohn_set_enabled(self, enabled: bool) -> None:
        r = await self.proto(UUID_COMMAND, FEATURE_COMMAND, ACTION_SET_COHN_SETTING, [(1, int(enabled))])
        if pb_first(r, 1) != 1:
            raise GoProBleError(f"set COHN setting failed: {r}")

    async def cohn_get_certificate(self, timeout: float = 60, attempts: int = 2) -> str:
        """~1.3 KB answer: dozens of notifications through a 23-byte MTU proxy, so allow time and retry."""
        last: Exception | None = None
        for _ in range(attempts):
            try:
                r = await self.proto(UUID_QUERY, FEATURE_QUERY, ACTION_GET_COHN_CERT, timeout=timeout)
                return pb_str(r, 2)
            except GoProBleError as err:
                last = err
                for asm in self._asm.values():
                    asm.feed(b"\x00")  # drop any half-assembled message
        raise GoProBleError(f"COHN certificate not received: {last}")

    async def cohn_get_status(self, wait_for_ip: bool = False, timeout: float = 60) -> CohnStatus:
        r = await self.proto(UUID_QUERY, FEATURE_QUERY, ACTION_GET_COHN_STATUS, [(1, 1)], response_action=0xEF, timeout=30)
        deadline = asyncio.get_running_loop().time() + timeout
        while wait_for_ip and not pb_str(r, 5):
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            r = await self.wait_proto(FEATURE_QUERY, 0xEF, remaining)
        state = int(pb_first(r, 2, 0))
        return CohnStatus(
            provisioned=pb_first(r, 1) == 1,
            state=CohnState(state).name if state in CohnState._value2member_map_ else str(state),
            username=pb_str(r, 3),
            password=pb_str(r, 4),
            ip_address=pb_str(r, 5),
            enabled=bool(pb_first(r, 6, 0)),
            ssid=pb_str(r, 7),
            mac_address=pb_str(r, 8),
        )

    async def provision_cohn(
        self, ssid: str | None = None, password: str | None = None, *, new_certificate: bool = False
    ) -> CohnCredentials:
        """Join Wi-Fi (optional), make sure COHN is on and return the credentials."""
        if ssid:
            if password is not None:
                await self.connect_new_network(ssid, password)
            else:
                await self.connect_known_network(ssid)
        status = await self.cohn_get_status()
        if new_certificate or not status.provisioned:
            await self.cohn_create_certificate(override=True)
        await self.cohn_set_enabled(True)
        status = await self.cohn_get_status(wait_for_ip=True)
        cert = await self.cohn_get_certificate()
        if not status.ip_address:
            raise GoProBleError("camera has no IP on the home network (is Wi-Fi provisioned?)")
        return CohnCredentials(
            host=status.ip_address,
            username=status.username,
            password=status.password,
            certificate=cert,
            mac_address=status.mac_address,
            ssid=status.ssid,
        )
