# GoPro MAX2 — reverse engineering notes

Camera: MAX2 (model 64), firmware **H24.02.01.34.00** (2026-10-20). Firmware image from the public
catalogue `https://api.gopro.com/firmware/v2/catalog`.

## Firmware layout

* `UPDATE.zip` → `DATA.bin` (container magic `GPRO`), Socionext **Milbeaut** SoC.
* First ~80 MB: compressed/encrypted RTOS + boot (EL3 loader verifies hash/signature/AES).
* Linux **5.15.127** (Yocto poky, aarch64). Root filesystem = ext4 at offset `0x5d03860`, size `0x8bc6000`.
* GoPro userland in `/usr/local/gopro/bin`: `gpHttpServer` (civetweb 1.11), `gpControlD`, `gpBleSdkD`,
  `gpCamApi`, `gpCertMgr`, `gpNet`, `gpWifi`, `gpUsb`, `gpMtpServer`, `gpsv` (supervisor)...
* Per-model schema: `/usr/local/gopro/etc/{62,64,65}/settings.json` (HERO12, MAX2, HERO13), served at
  `GET /gp/gpControl`.

## Transport

| Link | Address | Auth |
|------|---------|------|
| USB (CDC-NCM, VID 0x2672 PID 0x0059) | `http://172.2X.1YZ.51:8080` (X/YZ = serial digits) | none |
| Camera AP | `http://10.5.5.9:8080` | none (Wi-Fi password) |
| Home network (COHN) | `https://<dhcp ip>` | basic auth `gopro:<password>`, root CA from BLE |
| mDNS | `_gopro-web._tcp`, instance = serial | TXT: model, fw_version, protocol_version |

Firewall (`/usr/local/gopro/scripts/iptrules`): on `wlan0` only 80, 8080, 443 (tcp/udp), 554, 8554 and ICMP echo.

## Web server

* One civetweb context with `listening_ports = 80,8000,8001,8080,443s`, `ssl_certificate=/tmp/fuse_b/s/cw/s.c`,
  `ssl_protocol_version=4` (TLS 1.2+). If the certificate fails to load, `mg_start` returns NULL and *no*
  port listens at all (all interfaces).
* `gpOpenGoProHandler` (all `/gopro/*`): opens a POSIX mqueue session with `gpControlD` per request
  (`/to_gpCtlD` + reply queue `/to_GPCU<pid>`, 5 × 10000 bytes). Failure → `503 Unable to establish
  comminucation with settings controller`.
* Legacy `/gp/gpControl/...` command table (`command_handler_table`, 67 entries) and
  `custom_command_handler_table` (20 entries) — see the list below.

### Legacy commands (`/gp/gpControl/<path>`)

```
command/shutter                command/mode                  command/sub_mode
command/setup/date_time        command/setup/date_time_dst   command/fwupdate/download/{start,done,cancel}
command/storage/tag_moment     command/storage/tag_moment/playback[/photo]
command/storage/delete/{last,all,group,list}  command/storage/delete
command/wireless/ap/control    command/wireless/band/select  command/wireless/ssid/{scan,list,select,delete}
command/wireless/rc/pair[/cancel]  command/wireless/pair/cancel
command/{video,photo,multi_shot}/protune/reset   command/protune/reset
command/system/{shutdown,sleep,locate,factory_reset,reset}
status  setting  notifications  info
command/transcode/{history,video_to_video,photo_to_video,status,cancel}
command/liveview/exposure_mode  debug/server_level  command/set_client_info
command/digital_zoom  command/photo_timer
command/mobile_offload/{clear_new_media_flag,get_state}
command/system/{notify_event,get_beacon,set_beacon,enable_beacon}
command/ble/control  command/set_mode  command/set_preset
command/system/{logs_clear,logs_prepare,logs_list}
command/onscreen_shortcuts_reset  command/timewarp_speed_ramp[_active]  command/button_set
command/set_in_contextual_menu  command/set_camera_control_status  command/system/wired_usb (!)
command/ble/{pairing_available,pairing_phase,configure,scan,scan/list}
command/ble/pair/{start,cancel,status}  command/ble/whitelist/{list,device,configure}
execute  analytics/get  analytics/clear  debug/client_level
command/wireless/pair/complete  command/wirelessOffload/{start,stop,pause}
command/system/suspend_resume_state
```

Other routes: `/gp/gpMediaList`, `/gp/gpMediaListEx`, `/gp/gpMediaMetadata`, `/gp/version`,
`/videos/DCIM/...` (directory listing on), `/fa_log` (file access log), `/GoProRootCA.crt`, `/bacpac/cv`.

## COHN certificates (`gpCertMgr`)

`openssl` CLI: GoPro root + intermediate CA, camera key, CSR, camera cert for the current IP
(182 days), concatenated into `s.c`; `killall gpHttpServer` + restart. `ReconcileTime` /
`ReconcileCertDates` run first; the cert is regenerated when the IP changes.

## Power

The power button suspends (`gpSuspend.sh` / `gpResume.sh`); RAM state persists. Pulling the battery is the
only real reboot.
