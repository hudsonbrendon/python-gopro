"""Command line: ``pygopro ble-scan``, ``pygopro provision``, ``pygopro state``...

Credentials for HTTP commands come from ``--creds file.json`` (as written by ``provision``)
or ``--host/--password/--cert``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .http import GoProHttp


def _http(args: argparse.Namespace) -> GoProHttp:
    if args.creds:
        c = json.loads(Path(args.creds).read_text())
        return GoProHttp(c["host"], username=c["username"], password=c["password"], certificate=c["certificate"])
    if args.cert:
        cert = Path(args.cert).read_text()
        return GoProHttp(args.host, username=args.username, password=args.password, certificate=cert)
    return GoProHttp(args.host, ssl=False, port=args.port or 8080)


def _dump(obj) -> None:
    if hasattr(obj, "__dataclass_fields__"):
        obj = asdict(obj)
    elif isinstance(obj, list):
        obj = [asdict(o) if hasattr(o, "__dataclass_fields__") else o for o in obj]
    print(json.dumps(obj, indent=2, default=str, ensure_ascii=False))


async def _ble_device(name: str | None):
    from bleak import BleakScanner

    from .const import GOPRO_MANUFACTURER_ID

    def match(d, adv) -> bool:
        if name:
            return (d.name or "") == name or d.address == name
        return GOPRO_MANUFACTURER_ID in adv.manufacturer_data or (d.name or "").startswith("GoPro")

    dev = await BleakScanner.find_device_by_filter(match, timeout=20)
    if dev is None:
        sys.exit("GoPro not found over BLE (is it on / advertising?)")
    return dev


async def run(args: argparse.Namespace) -> None:
    cmd = args.cmd
    if cmd == "ble-scan":
        from bleak import BleakScanner

        from .const import GOPRO_MANUFACTURER_ID

        found = await BleakScanner.discover(timeout=10, return_adv=True)
        for d, adv in found.values():
            if GOPRO_MANUFACTURER_ID in adv.manufacturer_data or (d.name or "").startswith("GoPro"):
                print(d.address, d.name, adv.rssi)
        return
    if cmd in {"provision", "ble-info", "wifi-scan", "wake"}:
        from .ble import GoProBle

        async with GoProBle(await _ble_device(args.device)) as cam:
            if cmd == "ble-info":
                _dump(await cam.get_hardware_info())
                _dump({"open_gopro": await cam.get_open_gopro_version(), "cohn": asdict(await cam.cohn_get_status())})
            elif cmd == "wifi-scan":
                _dump(await cam.scan_networks())
            elif cmd == "wake":
                await cam.keep_alive()
                print("ok")
            else:
                creds = await cam.provision_cohn(args.ssid, args.wifi_password, new_certificate=args.new_cert)
                out = asdict(creds)
                if args.out:
                    Path(args.out).write_text(json.dumps(out, indent=2))
                    Path(args.out).chmod(0o600)
                    print(f"credentials written to {args.out} (host {creds.host})")
                else:
                    _dump(out)
        return
    async with _http(args) as cam:
        if cmd == "info":
            _dump(await cam.get_info())
        elif cmd == "state":
            _dump(await cam.get_state())
        elif cmd == "schema":
            _dump((await cam.get_schema()).raw)
        elif cmd == "presets":
            _dump(await cam.get_presets())
        elif cmd == "media":
            _dump(await cam.get_media_list())
        elif cmd == "shutter":
            await cam.shutter(args.action == "start")
        elif cmd == "set":
            await cam.set_setting(args.setting, args.option)
        elif cmd == "locate":
            await cam.locate(args.action == "on")
        elif cmd == "sleep":
            await cam.sleep()
        elif cmd == "get":
            _dump(await cam.request(args.path))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="pygopro", description=__doc__)
    p.add_argument("--host", default="172.2x.1yz.51")
    p.add_argument("--port", type=int)
    p.add_argument("--username", default="gopro")
    p.add_argument("--password")
    p.add_argument("--cert", help="camera root CA (PEM) for COHN")
    p.add_argument("--creds", help="JSON written by `provision --out`")
    p.add_argument("--device", help="BLE name or address")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ble-scan")
    sub.add_parser("ble-info")
    sub.add_parser("wifi-scan")
    sub.add_parser("wake")
    pr = sub.add_parser("provision", help="join Wi-Fi + enable COHN, print credentials")
    pr.add_argument("--ssid")
    pr.add_argument("--wifi-password")
    pr.add_argument("--new-cert", action="store_true")
    pr.add_argument("--out")
    for c in ("info", "state", "schema", "presets", "media", "sleep"):
        sub.add_parser(c)
    s = sub.add_parser("shutter")
    s.add_argument("action", choices=["start", "stop"])
    s = sub.add_parser("locate")
    s.add_argument("action", choices=["on", "off"])
    s = sub.add_parser("set")
    s.add_argument("setting", type=int)
    s.add_argument("option", type=int)
    s = sub.add_parser("get")
    s.add_argument("path")
    asyncio.run(run(p.parse_args(argv)))


if __name__ == "__main__":
    main()
