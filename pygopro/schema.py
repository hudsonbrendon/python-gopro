"""Camera self-description served at ``GET /gp/gpControl``.

The firmware ships one ``settings.json`` per model (``/usr/local/gopro/etc/<model>/settings.json``) and
serves it over HTTP. It lists every setting with its options, every status field with its name,
the modes, the command catalogue and the *filters* that disable options depending on other
settings or statuses. Using it means new models/firmwares work without code changes.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class SettingOption:
    id: int
    name: str


@dataclass(frozen=True)
class Setting:
    id: int
    name: str
    options: tuple[SettingOption, ...]
    group: str | None = None  # display hint group key (GPCAMERA_GROUP_*)
    widget: str | None = None  # select / toggle / slider

    @property
    def option_names(self) -> dict[int, str]:
        """Option id -> unique display name (duplicates get the id appended)."""
        counts = Counter(o.name for o in self.options)
        return {o.id: (o.name if counts[o.name] == 1 else f"{o.name} ({o.id})") for o in self.options}

    @property
    def is_toggle(self) -> bool:
        names = {o.name.lower() for o in self.options}
        return len(self.options) == 2 and names == {"on", "off"}

    def option_id(self, name_or_id: str | int) -> int:
        if isinstance(name_or_id, int) or str(name_or_id).isdigit():
            ident = int(name_or_id)
            if any(o.id == ident for o in self.options):
                return ident
        for ident, label in self.option_names.items():
            if label == name_or_id:
                return ident
        for o in self.options:
            if o.name == name_or_id:
                return o.id
        raise KeyError(f"option {name_or_id!r} not valid for setting {self.id} ({self.name})")


@dataclass(frozen=True)
class StatusField:
    id: int
    name: str
    group: str


@dataclass(frozen=True)
class Condition:
    setting_id: int | None
    status_id: int | None
    values: frozenset[int]

    def matches(self, settings: dict[int, int], status: dict[int, Any]) -> bool:
        if self.setting_id is not None:
            return settings.get(self.setting_id) in self.values
        try:
            return int(status.get(self.status_id)) in self.values  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return False


@dataclass(frozen=True)
class Filter:
    activated_by: tuple[Condition, ...]
    blacklist: dict[int, frozenset[int]]


@dataclass
class Schema:
    version: int
    schema_version: int
    settings: dict[int, Setting]
    status_fields: dict[int, StatusField]
    modes: dict[int, str]
    mode_groups: dict[int, tuple[str, tuple[int, ...]]]
    commands: dict[str, tuple[str, ...]]
    filters: list[Filter] = field(default_factory=list)
    info: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Schema:
        hints: dict[int, tuple[str, str]] = {}
        for h in data.get("display_hints") or []:
            for s in h.get("settings") or []:
                hints.setdefault(int(s["setting_id"]), (h.get("key", ""), s.get("widget_type", "")))
        settings = {}
        for s in data.get("settings") or []:
            sid = int(s["id"])
            group, widget = hints.get(sid, (None, None))
            settings[sid] = Setting(
                id=sid,
                name=str(s.get("display_name", sid)),
                options=tuple(SettingOption(int(o["id"]), str(o.get("display_name", o["id"]))) for o in s.get("options") or []),
                group=group,
                widget=widget,
            )
        status_fields: dict[int, StatusField] = {}
        for g in (data.get("status") or {}).get("groups") or []:
            for f in g.get("fields") or []:
                status_fields[int(f["id"])] = StatusField(int(f["id"]), str(f.get("name", "")), str(g.get("group", "")))
        filters: list[Filter] = []
        for f in data.get("filters") or []:
            conds = []
            for a in f.get("activated_by") or []:
                if "setting_id" in a:
                    conds.append(Condition(int(a["setting_id"]), None, frozenset(int(x) for x in a.get("ids") or [])))
                elif "status_id" in a:
                    conds.append(Condition(None, int(a["status_id"]), frozenset(int(x) for x in a.get("values") or [])))
            bl = {int(b["setting_id"]): frozenset(int(x) for x in b.get("opt_ids") or []) for b in f.get("blacklist") or []}
            filters.append(Filter(tuple(conds), bl))
        return cls(
            version=int(data.get("version") or 0),
            schema_version=int(data.get("schema_version") or 0),
            settings=settings,
            status_fields=status_fields,
            modes={int(m["id"]): str(m.get("display_name", m["id"])) for m in data.get("modes") or []},
            mode_groups={
                int(g["id"]): (str(g.get("display_name", "")), tuple(int(x) for x in g.get("modes") or []))
                for g in data.get("ui_mode_groups") or []
            },
            commands={str(c["key"]): tuple(c.get("network_types") or []) for c in data.get("commands") or []},
            filters=filters,
            info=dict(data.get("info") or {}),
            raw=data,
        )

    def blocked_options(self, settings: dict[int, int], status: dict[int, Any]) -> dict[int, set[int]]:
        """Option ids that the camera would currently refuse, per setting.

        A filter applies when *all* its ``activated_by`` conditions match (same semantics as the
        on-camera menu).
        """
        out: dict[int, set[int]] = {}
        for f in self.filters:
            if f.activated_by and all(c.matches(settings, status) for c in f.activated_by):
                for sid, opts in f.blacklist.items():
                    out.setdefault(sid, set()).update(opts)
        return out

    def available_options(self, setting_id: int, settings: dict[int, int], status: dict[int, Any]) -> list[int]:
        blocked = self.blocked_options(settings, status).get(setting_id, set())
        setting = self.settings[setting_id]
        current = settings.get(setting_id)
        return [o.id for o in setting.options if o.id not in blocked or o.id == current]

    def supports(self, command_key: str, network: str = "wifi") -> bool:
        return network in self.commands.get(command_key, ())
