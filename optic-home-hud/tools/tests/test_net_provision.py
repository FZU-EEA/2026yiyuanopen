import subprocess
from unittest.mock import patch, MagicMock
import sys, pathlib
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
