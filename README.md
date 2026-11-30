# python-gopro

[![PyPI](https://img.shields.io/pypi/v/python-gopro.svg)](https://pypi.org/project/python-gopro/)
[![Tests](https://github.com/hudsonbrendon/python-gopro/actions/workflows/tests.yml/badge.svg)](https://github.com/hudsonbrendon/python-gopro/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Async, local client for GoPro cameras: HTTPS over **Camera on the Home Network (COHN)** and **BLE**.
It was built by reverse engineering a **GoPro MAX2** (firmware H24.02.01.34.00) and its Linux userland,
and it is the communication layer of the [GoPro Home Assistant integration](https://github.com/hudsonbrendon/ha-gopro).

* No cloud, no USB cable: the camera joins your Wi-Fi once (provisioned over BLE) and is reachable at
  `https://<ip>` with basic auth and its own root CA.
* **Self-describing**: settings, options, statuses, modes, commands and option filters are read from the
  camera itself (`GET /gp/gpControl`), so HERO12/HERO13/MAX2 and future firmwares work without code changes.
* Legacy `/gp/gpControl/command/*` routes recovered from the firmware (locate, sleep, tag moment...).
* BLE: pairing, hardware info, statuses, settings, shutter, presets, date/time, Wi-Fi scan + provisioning,
  COHN certificate/status, keep-alive and wake.

## Install

```bash
pip install python-gopro          # HTTP only
pip install "python-gopro[ble]"   # + BLE (bleak)
```

## Quick start

```python
import asyncio
from pygopro import GoProBle, GoProHttp

async def main():
    # 1) one-time: put the camera in pairing mode (Preferences > Connections > Connect Device)
    async with GoProBle("GoPro 8832") as ble:
        creds = await ble.provision_cohn("MyWiFi", "wifi-password")

    # 2) from now on, plain HTTPS on the home network
    async with GoProHttp(creds.host, username=creds.username, password=creds.password,
                         certificate=creds.certificate) as cam:
        print(await cam.get_info())
        state = await cam.get_state()
        schema = await cam.get_schema()          # every setting/status with names and options
        for sid, value in state.settings.items():
            s = schema.settings.get(sid)
            if s:
                print(s.name, s.option_names.get(value))
        await cam.shutter(True)                  # start recording
        await cam.shutter(False)
        print(await cam.get_media_list())

asyncio.run(main())
```

CLI:

```bash
pygopro ble-scan
pygopro provision --ssid MyWiFi --wifi-password secret --out gopro.json
pygopro --creds gopro.json state
pygopro --creds gopro.json locate on
```

## Things learned the hard way

* **Never call `/gopro/camera/control/wired_usb`.** On the MAX2, sent while the camera was on its "USB connected"
  screen, it hung and left every `/gopro/*` route answering `503 "Unable to establish comminucation with settings
  controller"` (the same call over Wi-Fi/COHN answered 200 and changed nothing). The power button only
  suspends the camera, so the state survives until the **battery is removed**. The client refuses that
  path and raises `GoProControllerUnavailableError` for the 503.
* Over BLE, messages must fit in one write; continuation packets written with response are rejected
  (GATT 0xD1). Protobuf queries (`0xF5`) go to the query characteristic.
* Without valid basic auth the COHN server closes the socket without an answer.

See [docs/PROTOCOL.md](docs/PROTOCOL.md) for the full write-up.

## License

MIT. Not affiliated with GoPro, Inc. "GoPro" is a trademark of GoPro, Inc.
