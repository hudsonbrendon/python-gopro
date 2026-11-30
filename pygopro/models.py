"""Typed results."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class CameraInfo:
    model_number: int
    model_name: str
    firmware_version: str
    serial_number: str
    ap_ssid: str = ""
    ap_mac: str = ""
    board_type: str = ""
    lens_count: int | None = None
    git_sha1: str = ""

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> CameraInfo:
        data = data.get("info", data)
        lens = data.get("lens_count")
        return cls(
            model_number=int(data.get("model_number") or 0),
            model_name=str(data.get("model_name") or "GoPro"),
            firmware_version=str(data.get("firmware_version") or ""),
            serial_number=str(data.get("serial_number") or ""),
            ap_ssid=str(data.get("ap_ssid") or ""),
            ap_mac=str(data.get("ap_mac_addr") or data.get("ap_mac") or ""),
            board_type=str(data.get("board_type") or ""),
            lens_count=int(lens) if lens not in (None, "") else None,
            git_sha1=str(data.get("git_sha1") or ""),
        )


@dataclass(frozen=True)
class CohnCredentials:
    """Everything needed to reach a camera over its home network."""

    host: str
    username: str
    password: str
    certificate: str  # PEM of the camera's root CA ("GoPro Camera Root")
    mac_address: str = ""
    ssid: str = ""


@dataclass(frozen=True)
class CohnStatus:
    provisioned: bool
    state: str
    username: str = ""
    password: str = ""
    ip_address: str = ""
    enabled: bool = False
    ssid: str = ""
    mac_address: str = ""


@dataclass(frozen=True)
class CameraState:
    status: dict[int, Any]
    settings: dict[int, int]

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> CameraState:
        return cls(
            status={int(k): v for k, v in (data.get("status") or {}).items()},
            settings={int(k): int(v) for k, v in (data.get("settings") or {}).items() if _is_int(v)},
        )


def _is_int(v: Any) -> bool:
    try:
        int(v)
    except (TypeError, ValueError):
        return False
    return True


@dataclass(frozen=True)
class MediaFile:
    folder: str
    name: str
    size: int
    created: datetime | None
    modified: datetime | None
    low_res_size: int | None = None
    group_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @property
    def path(self) -> str:
        return f"{self.folder}/{self.name}"

    @property
    def extension(self) -> str:
        return self.name.rsplit(".", 1)[-1].upper() if "." in self.name else ""

    @property
    def is_video(self) -> bool:
        return self.extension in {"MP4", "360", "LRV"}

    @property
    def is_photo(self) -> bool:
        return self.extension in {"JPG", "36P", "GPR"}


def parse_media_list(data: dict[str, Any]) -> list[MediaFile]:
    out: list[MediaFile] = []
    for folder in data.get("media") or []:
        d = folder.get("d", "")
        for f in folder.get("fs") or []:
            out.append(
                MediaFile(
                    folder=d,
                    name=f.get("n", ""),
                    size=int(f.get("s") or 0),
                    created=_ts(f.get("cre")),
                    modified=_ts(f.get("mod")),
                    low_res_size=int(f["ls"]) if str(f.get("ls", "")).lstrip("-").isdigit() and int(f["ls"]) >= 0 else None,
                    group_id=str(f["g"]) if "g" in f else None,
                    raw=f,
                )
            )
    out.sort(key=lambda m: (m.created or datetime.min, m.path))
    return out


def _ts(v: Any) -> datetime | None:
    # The camera stores local wall-clock time as if it were UTC seconds.
    try:
        return datetime.fromtimestamp(int(v), UTC).replace(tzinfo=None) if v not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        return None


PRESET_GROUP_IDS = {"PRESET_GROUP_ID_VIDEO": 1000, "PRESET_GROUP_ID_PHOTO": 1001, "PRESET_GROUP_ID_TIMELAPSE": 1002}


@dataclass(frozen=True)
class Preset:
    id: int
    group_id: int
    group: str
    mode: str
    title_id: str
    custom_title: str
    is_modified: bool
    is_visible: bool
    user_defined: bool
    settings: dict[int, int]

    @property
    def title(self) -> str:
        """Readable title ("PRESET_TITLE_TIME_WARP" -> "Time Warp")."""
        if self.custom_title:
            return self.custom_title
        t = self.title_id.removeprefix("PRESET_TITLE_").replace("_", " ").strip()
        return t.title() if t else str(self.id)


def parse_presets(data: dict[str, Any]) -> list[Preset]:
    out: list[Preset] = []
    for g in data.get("presetGroupArray") or []:
        gid = str(g.get("id", ""))
        for p in g.get("presetArray") or []:
            out.append(
                Preset(
                    id=int(p.get("id", 0)),
                    group_id=PRESET_GROUP_IDS.get(gid, 0),
                    group=gid.removeprefix("PRESET_GROUP_ID_").lower(),
                    mode=str(p.get("mode", "")),
                    title_id=str(p.get("titleId", "")),
                    custom_title=str(p.get("customName", "") or ""),
                    is_modified=bool(p.get("isModified")),
                    is_visible=bool(p.get("isVisible", True)),
                    user_defined=bool(p.get("userDefined")),
                    settings={int(s["id"]): int(s["value"]) for s in p.get("settingArray") or [] if "id" in s},
                )
            )
    return out


@dataclass(frozen=True)
class AccessPoint:
    ssid: str
    signal_bars: int
    frequency_mhz: int
    flags: int

    @property
    def configured(self) -> bool:
        return bool(self.flags & 0x02)

    @property
    def open(self) -> bool:
        return not self.flags & 0x01


@dataclass(frozen=True)
class HardwareInfo:
    model_number: int
    model_name: str
    firmware_version: str
    serial_number: str
    ap_ssid: str
    ap_mac: str


@dataclass(frozen=True)
class FirmwareRelease:
    model_number: int
    model_string: str
    name: str
    version: str
    url: str
    release_date: str
    sha1: str
    release_html: str = ""

    @property
    def full_version(self) -> str:
        """Same shape as ``firmware_version`` reported by the camera (e.g. H24.02.01.34.00)."""
        return f"{self.model_string}.{self.version}"
