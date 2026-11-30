"""Protocol constants (Open GoPro + firmware reverse engineering)."""

from __future__ import annotations

from enum import IntEnum

# --- BLE -------------------------------------------------------------------------------------------
GOPRO_MANUFACTURER_ID = 0x02F2  # 754
GOPRO_SERVICE_UUID = "0000fea6-0000-1000-8000-00805f9b34fb"


def _u(n: str) -> str:
    return f"b5f9{n}-aa8d-11e3-9046-0002a5d5c51b"


UUID_AP_SSID = _u("0002")
UUID_AP_PASSWORD = _u("0003")
UUID_AP_POWER = _u("0004")
UUID_AP_STATE = _u("0005")
UUID_COMMAND = _u("0072")
UUID_COMMAND_RESP = _u("0073")
UUID_SETTINGS = _u("0074")
UUID_SETTINGS_RESP = _u("0075")
UUID_QUERY = _u("0076")
UUID_QUERY_RESP = _u("0077")
UUID_NETWORK = _u("0091")
UUID_NETWORK_RESP = _u("0092")


class BleCommand(IntEnum):
    """TLV command ids written to UUID_COMMAND."""

    SET_SHUTTER = 0x01
    SLEEP = 0x05
    SET_DATE_TIME = 0x0D
    GET_DATE_TIME = 0x0E
    SET_LOCAL_DATE_TIME = 0x0F
    GET_LOCAL_DATE_TIME = 0x10
    SET_AP_CONTROL = 0x17
    HILIGHT_MOMENT = 0x18
    GET_HARDWARE_INFO = 0x3C
    LOAD_PRESET_GROUP = 0x3E
    LOAD_PRESET = 0x40
    SET_THIRD_PARTY_CLIENT = 0x50
    GET_OPEN_GOPRO_VERSION = 0x51


class BleQuery(IntEnum):
    """TLV query ids written to UUID_QUERY."""

    GET_SETTING_VALUES = 0x12
    GET_STATUS_VALUES = 0x13
    GET_SETTING_CAPABILITIES = 0x32
    REGISTER_SETTING_VALUES = 0x52
    REGISTER_STATUS_VALUES = 0x53
    REGISTER_SETTING_CAPABILITIES = 0x62
    UNREGISTER_SETTING_VALUES = 0x72
    UNREGISTER_STATUS_VALUES = 0x73
    NOTIF_SETTING_VALUE = 0x92
    NOTIF_STATUS_VALUE = 0x93


# Protobuf feature ids (first byte) and action ids (second byte); responses are action | 0x80.
FEATURE_NETWORK = 0x02
FEATURE_COMMAND = 0xF1
FEATURE_QUERY = 0xF5

ACTION_SCAN_START = 0x02
ACTION_SCAN_ENTRIES = 0x03
ACTION_CONNECT = 0x04
ACTION_CONNECT_NEW = 0x05
ACTION_NOTIF_SCAN = 0x0B
ACTION_NOTIF_PROVISIONING = 0x0C
ACTION_SET_COHN_SETTING = 0x65
ACTION_CLEAR_COHN_CERT = 0x66
ACTION_CREATE_COHN_CERT = 0x67
ACTION_SET_CAMERA_CONTROL = 0x69
ACTION_SET_TURBO = 0x6B
ACTION_GET_LAST_MEDIA = 0x6D
ACTION_GET_COHN_CERT = 0x6E
ACTION_GET_COHN_STATUS = 0x6F
ACTION_GET_PRESET_STATUS = 0x72

# Setting 91 = "keep alive" (write 66 every few seconds).
KEEP_ALIVE_SETTING = 91
KEEP_ALIVE_VALUE = 66


class ProvisioningState(IntEnum):
    """EnumProvisioning (NotifProvisioningState.provisioning_state)."""

    UNKNOWN = 0
    NEVER_STARTED = 1
    STARTED = 2
    ABORTED_BY_SYSTEM = 3
    CANCELLED_BY_USER = 4
    SUCCESS_NEW_AP = 5
    SUCCESS_OLD_AP = 6
    ERROR_FAILED_TO_ASSOCIATE = 7
    ERROR_PASSWORD_AUTH = 8
    ERROR_EULA_BLOCKING = 9
    ERROR_NO_INTERNET = 10
    ERROR_UNSUPPORTED_TYPE = 11


class CohnState(IntEnum):
    """EnumCOHNNetworkState."""

    INIT = 0
    ERROR = 1
    EXIT = 2
    IDLE = 5
    NETWORK_CONNECTED = 27
    NETWORK_DISCONNECTED = 28
    CONNECTING_TO_NETWORK = 29
    INVALID = 30


# --- HTTP ------------------------------------------------------------------------------------------
# Endpoints that are known to wedge the camera. Never call them from automation.
# GET /gopro/camera/control/wired_usb hung for 6 s on a MAX2 and left every /gopro/* route answering
# 503 until the battery was pulled.
DANGEROUS_PATHS = ("/gopro/camera/control/wired_usb", "/gp/gpControl/command/system/wired_usb")

CONTROLLER_UNAVAILABLE_MARKER = "settings controller"


class Status(IntEnum):
    """Well known status ids (names follow the camera's own schema)."""

    INTERNAL_BATTERY_PRESENT = 1
    INTERNAL_BATTERY_LEVEL = 2
    EXTERNAL_BATTERY_PRESENT = 3
    EXTERNAL_BATTERY_LEVEL = 4
    SYSTEM_HOT = 6
    SYSTEM_BUSY = 8
    QUICK_CAPTURE_ACTIVE = 9
    ENCODING_ACTIVE = 10
    LCD_LOCK_ACTIVE = 11
    VIDEO_PROGRESS_COUNTER = 13
    BROADCAST_PROGRESS_COUNTER = 14
    WIRELESS_ENABLE = 17
    PAIR_STATE = 19
    PAIR_TYPE = 20
    SCAN_STATE = 22
    SCAN_TIME_MSEC = 23
    PROVISION_STATUS = 24
    REMOTE_CONTROL_CONNECTED = 27
    WLAN_SSID = 29
    AP_SSID = 30
    APP_COUNT = 31
    SD_STATUS = 33
    REMAINING_PHOTOS = 34
    REMAINING_VIDEO_TIME = 35
    NUM_TOTAL_PHOTOS = 38
    NUM_TOTAL_VIDEOS = 39
    OTA_STATUS = 41
    DOWNLOAD_CANCEL_PENDING = 42
    CAMERA_LOCATE_ACTIVE = 45
    MULTI_SHOT_COUNT_DOWN = 49
    REMAINING_SPACE = 54
    STREAM_SUPPORTED = 55
    WIFI_BARS = 56
    NUM_HILIGHTS = 58
    LAST_HILIGHT_TIME_MSEC = 59
    NEXT_POLL_MSEC = 60
    ANALYTICS_READY = 61
    EXPOSURE_SELECT_TYPE = 65
    EXPOSURE_SELECT_X = 66
    EXPOSURE_SELECT_Y = 67
    GPS_STATUS = 68
    AP_STATE = 69
    INTERNAL_BATTERY_PERCENTAGE = 70
    ACC_MIC_STATUS = 74
    WIRELESS_BAND = 76
    BAND_5GHZ_AVAILABLE = 81
    SYSTEM_READY = 82
    BATTERY_OK_FOR_OTA = 83
    VIDEO_LOW_TEMP_ALERT = 85
    ACTUAL_ORIENTATION = 86
    CURRENT_MODE = 89
    PROTUNE_DEFAULT = 90
    LOGS_READY = 91
    ACTIVE_VIDEO_PRESETS = 93
    ACTIVE_PHOTO_PRESETS = 94
    ACTIVE_TIMELAPSE_PRESETS = 95
    ACTIVE_PRESETS_GROUP = 96
    ACTIVE_PRESET = 97
    PRESET_MODIFIED = 98
    CAPTURE_DELAY_ACTIVE = 101
    MEDIA_MOD_MIC_STATUS = 102
    VIDEO_HINDSIGHT_ACTIVE = 106
    SCHEDULED_PRESET = 107
    SCHEDULED_ENABLED = 108
    CREATING_PRESET = 109
    MEDIA_MOD_STATUS = 110
    SD_RATING_CHECK_ERROR = 111
    SD_WRITE_SPEED_ERROR = 112
    TURBO_TRANSFER = 113
    CAMERA_CONTROL_STATUS = 114
    USB_CONNECTED = 115
    ALLOW_CONTROL_OVER_USB = 116
    TOTAL_SD_SPACE_KB = 117
    INTERVAL_CAPTURE_COUNT = 118
    CAMERA_LENS_MOD = 119
    CAMERA_NAME = 122


class PresetGroup(IntEnum):
    """UI mode groups (``ui_mode_groups`` in the schema)."""

    VIDEO = 1000
    PHOTO = 1001
    TIMELAPSE = 1002


SD_STATUS = {0: "ok", 1: "full", 2: "removed", 3: "format_error", 4: "busy", 8: "swapped", 255: "unknown"}
ORIENTATION = {0: "upright", 1: "upside_down", 2: "on_right_side", 3: "on_left_side"}
OTA_STATUS = {
    0: "idle",
    1: "downloading",
    2: "verifying",
    3: "download_failed",
    4: "verify_failed",
    5: "ready",
    6: "gopro_app_downloading",
    7: "gopro_app_verifying",
    8: "gopro_app_download_failed",
    9: "gopro_app_verify_failed",
    10: "gopro_app_ready",
}
PAIR_STATE = {0: "never_started", 1: "started", 2: "aborted", 3: "cancelled", 4: "completed"}
SCAN_STATE = {0: "never_started", 1: "started", 2: "aborted", 3: "cancelled", 4: "completed"}
CAMERA_CONTROL = {0: "camera_idle", 1: "camera_control", 2: "camera_external_control"}
WIRELESS_BAND = {0: "2.4ghz", 1: "5ghz"}
