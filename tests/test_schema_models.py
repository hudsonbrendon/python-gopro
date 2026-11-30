import pytest
from conftest import MEDIA, PRESETS

from pygopro.models import parse_media_list, parse_presets
from pygopro.schema import Schema


def test_schema_parsing(schema_json):
    s = Schema.from_json(schema_json)
    assert s.settings[2].option_names == {1: "4K (1)", 112: "4K (112)", 31: "8K"}
    assert s.settings[83].is_toggle
    assert s.settings[83].widget == "toggle"
    assert s.status_fields[70].name == "internal_battery_percentage"
    assert s.modes[12] == "Video"
    assert s.mode_groups[1000] == ("VIDEO", (12,))
    assert s.supports("GPCAMERA_SHUTTER")
    assert not s.supports("GPCAMERA_AP_CONTROL", "wifi")


def test_filters_single_and_and_conditions(schema_json):
    s = Schema.from_json(schema_json)
    assert s.available_options(3, {2: 31, 3: 8}, {}) == [8]
    assert s.available_options(3, {2: 1, 3: 8}, {}) == [0, 8]
    # both conditions needed
    assert s.available_options(83, {2: 1, 83: 0}, {89: 12}) == [1, 0]
    assert s.available_options(83, {2: 1, 83: 0}, {89: 16}) == [0]
    # the current value is always kept selectable
    assert s.available_options(83, {2: 1, 83: 1}, {89: 16}) == [1, 0]


def test_option_lookup(schema_json):
    s = Schema.from_json(schema_json)
    assert s.settings[2].option_id("8K") == 31
    assert s.settings[2].option_id("4K (112)") == 112
    assert s.settings[2].option_id(1) == 1
    with pytest.raises(KeyError):
        s.settings[2].option_id("1080")


def test_media_list():
    files = parse_media_list(MEDIA)
    assert [f.name for f in files] == ["GS010008.36P", "GS010010.360"]
    assert files[1].path == "100GOPRO/GS010010.360"
    assert files[1].is_video and files[0].is_photo
    assert files[1].low_res_size == 334414
    assert files[1].created.year == 2026


def test_presets():
    p = parse_presets(PRESETS)[0]
    assert p.group_id == 1000 and p.group == "video"
    assert p.title == "360 Video"
    assert p.settings == {2: 39}
