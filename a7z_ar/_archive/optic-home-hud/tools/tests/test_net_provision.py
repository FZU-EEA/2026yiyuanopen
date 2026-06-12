import subprocess
import sys
import pathlib
from unittest.mock import patch, MagicMock
import json
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import net_provision

def test_scan_wifi_parses_nmcli():
    mock_out = "HomeWifi:75:WPA2:*\nNeighbor:42:WPA2:\nOpenAP:60::\n:30:WPA2:\n"
    with patch("subprocess.check_output", return_value=mock_out):
        results = list(net_provision.scan_wifi())
    assert len(results) == 3
    assert results[0] == {"ssid": "HomeWifi", "rssi": -25, "sec": "WPA2", "current": True}
    assert results[1] == {"ssid": "Neighbor", "rssi": -58, "sec": "WPA2", "current": False}
    assert results[2] == {"ssid": "OpenAP", "rssi": -40, "sec": "open", "current": False}

def test_scan_wifi_handles_subprocess_error():
    with patch("subprocess.check_output", side_effect=subprocess.CalledProcessError(1, "nmcli")):
        results = list(net_provision.scan_wifi())
    assert results == []

def test_scan_wifi_handles_escaped_colon_in_ssid():
    mock_out = "My\\:Network:80:WPA2:*\n"
    with patch("subprocess.check_output", return_value=mock_out):
        results = list(net_provision.scan_wifi())
    assert len(results) == 1
    assert results[0]["ssid"] == "My:Network"
    assert results[0]["rssi"] == -20
    assert results[0]["current"] is True

def test_apply_wifi_success():
    nmcli_responses = [MagicMock(returncode=0, stdout="", stderr="")]
    with patch("subprocess.run", side_effect=nmcli_responses), \
         patch("subprocess.check_output", return_value="192.168.3.203/24\n"):
        progress = list(net_provision.apply_wifi("HomeWifi", "secret"))
    assert progress[0] == {"state": "connecting", "ssid": "HomeWifi"}
    assert progress[-1]["state"] == "connected"
    assert progress[-1]["ip"] == "192.168.3.203"

def test_apply_wifi_auth_failed():
    err = subprocess.CalledProcessError(4, "nmcli", stderr="Error: Secrets were required")
    err.stderr = "Error: Secrets were required, but not provided"
    with patch("subprocess.run", side_effect=err):
        progress = list(net_provision.apply_wifi("HomeWifi", "wrong"))
    assert progress[-1]["state"] == "failed"
    assert progress[-1]["error"]["code"] == "auth_failed"

def test_write_mqtt_conf_writes_json(tmp_path):
    target = tmp_path / "conf.json"
    with patch.object(net_provision, "MQTT_CONF", str(target)), \
         patch("subprocess.run", return_value=MagicMock(returncode=0)):
        net_provision.write_mqtt_conf("192.168.3.200", 1883)
    data = json.loads(target.read_text())
    assert data["broker"] == "192.168.3.200:1883"
    assert data["client_id"] == "a7z-optic"

def test_write_mqtt_conf_with_auth(tmp_path):
    target = tmp_path / "conf.json"
    with patch.object(net_provision, "MQTT_CONF", str(target)), \
         patch("subprocess.run", return_value=MagicMock(returncode=0)):
        net_provision.write_mqtt_conf("h", 1883, user="u", password="p")
    data = json.loads(target.read_text())
    assert data["username"] == "u"
    assert data["password"] == "p"

def test_write_mqtt_conf_raises_on_restart_failure(tmp_path):
    target = tmp_path / "conf.json"
    with patch.object(net_provision, "MQTT_CONF", str(target)), \
         patch("subprocess.run", return_value=MagicMock(returncode=1, stderr="Unit not found")):
        with pytest.raises(RuntimeError, match="optic-mqtt restart failed"):
            net_provision.write_mqtt_conf("h", 1883)
