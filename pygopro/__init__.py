"""Local async client for GoPro cameras (Open GoPro HTTP/COHN + BLE)."""

from .const import GOPRO_MANUFACTURER_ID, GOPRO_SERVICE_UUID, PresetGroup, Status
from .exceptions import (
    GoProAuthError,
    GoProBleError,
    GoProCommandError,
    GoProConnectionError,
    GoProControllerUnavailableError,
    GoProError,
)
from .firmware import fetch_catalog, latest_for
from .http import GoProHttp, build_ssl_context
from .models import (
    AccessPoint,
    CameraInfo,
    CameraState,
    CohnCredentials,
    CohnStatus,
    FirmwareRelease,
    HardwareInfo,
    MediaFile,
    Preset,
)
from .schema import Schema, Setting, SettingOption, StatusField

__version__ = "0.1.4"

__all__ = [
    "GOPRO_MANUFACTURER_ID",
    "GOPRO_SERVICE_UUID",
    "AccessPoint",
    "CameraInfo",
    "CameraState",
    "CohnCredentials",
    "CohnStatus",
    "FirmwareRelease",
    "GoProAuthError",
    "GoProBle",
    "GoProBleError",
    "GoProCommandError",
    "GoProConnectionError",
    "GoProControllerUnavailableError",
    "GoProError",
    "GoProHttp",
    "HardwareInfo",
    "MediaFile",
    "Preset",
    "PresetGroup",
    "Schema",
    "Setting",
    "SettingOption",
    "Status",
    "StatusField",
    "build_ssl_context",
    "fetch_catalog",
    "latest_for",
]


def __getattr__(name: str):
    # bleak is optional: import the BLE client lazily.
    if name == "GoProBle":
        from .ble import GoProBle

        return GoProBle
    raise AttributeError(name)
