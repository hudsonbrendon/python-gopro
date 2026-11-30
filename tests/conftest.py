"""Small, hand-written fixtures shaped like the MAX2 answers."""

import pytest

SCHEMA = {
    "version": 5,
    "schema_version": 6,
    "modes": [{"id": 12, "display_name": "Video"}, {"id": 16, "display_name": "Single Photo"}],
    "ui_mode_groups": [{"display_name": "VIDEO", "id": 1000, "modes": [12]}],
    "settings": [
        {
            "id": 2,
            "display_name": "Resolution",
            "options": [{"id": 1, "display_name": "4K"}, {"id": 112, "display_name": "4K"}, {"id": 31, "display_name": "8K"}],
        },
        {
            "id": 3,
            "display_name": "Frames Per Second",
            "options": [{"id": 0, "display_name": "240"}, {"id": 8, "display_name": "30"}],
        },
        {"id": 83, "display_name": "GPS", "options": [{"id": 1, "display_name": "On"}, {"id": 0, "display_name": "Off"}]},
    ],
    "filters": [
        {"activated_by": [{"setting_id": 2, "ids": [31]}], "blacklist": [{"setting_id": 3, "opt_ids": [0]}]},
        {
            "activated_by": [{"setting_id": 2, "ids": [1]}, {"status_id": 89, "values": [16]}],
            "blacklist": [{"setting_id": 83, "opt_ids": [1]}],
        },
    ],
    "commands": [
        {"key": "GPCAMERA_SHUTTER", "network_types": ["ble", "wifi", "usb"]},
        {"key": "GPCAMERA_AP_CONTROL", "network_types": ["ble"]},
    ],
    "status": {"groups": [{"group": "system", "fields": [{"id": 70, "name": "internal_battery_percentage"}]}]},
    "display_hints": [{"key": "GPCAMERA_GROUP_GSD", "settings": [{"setting_id": 83, "widget_type": "toggle"}]}],
    "info": {"model_number": 64, "model_name": "MAX2"},
}

INFO = {
    "model_number": "64",
    "model_name": "MAX2",
    "firmware_version": "H24.02.01.34.00",
    "serial_number": "C0000000000000",
    "ap_mac_addr": "000000000000",
    "ap_ssid": "GoPro 00000000",
}

MEDIA = {
    "id": "1",
    "media": [
        {
            "d": "100GOPRO",
            "fs": [
                {"n": "GS010010.360", "cre": "1796050743", "mod": "1796050743", "ls": "334414", "s": "4197657"},
                {"n": "GS010008.36P", "cre": "1796037967", "mod": "1796037967", "s": "4569526"},
            ],
        }
    ],
}

PRESETS = {
    "presetGroupArray": [
        {
            "id": "PRESET_GROUP_ID_VIDEO",
            "presetArray": [
                {
                    "id": 1835008,
                    "mode": "FLAT_MODE_VIDEO",
                    "titleId": "PRESET_TITLE_360_VIDEO",
                    "userDefined": False,
                    "settingArray": [{"id": 2, "value": 39}],
                    "isModified": True,
                    "isVisible": True,
                }
            ],
        }
    ]
}


@pytest.fixture
def schema_json():
    return SCHEMA
