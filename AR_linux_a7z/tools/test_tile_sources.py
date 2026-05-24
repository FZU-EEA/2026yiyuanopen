"""Test which Chinese tile providers the board can reach."""
import paramiko
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.3.203", username="radxa", password="radxa")

tests = [
    ("amap_road",
     "https://wprd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&style=8&x=54377&y=28147&z=16"),
    ("amap_sat",
     "https://webst01.is.autonavi.com/appmaptile?style=6&x=54377&y=28147&z=16"),
    ("tencent",
     "https://rt0.map.gtimg.com/tile?z=16&x=54377&y=37388&styleid=1"),
    ("baidu",
     "https://maponline0.bdimg.com/tile/?qt=vtile&x=42477&y=10421&z=18&styles=pl&scaler=1&udt=20220630"),
    ("osm_de",
     "https://a.tile.openstreetmap.de/16/54377/28147.png"),
    ("carto_light",
     "https://a.basemaps.cartocdn.com/light_all/16/54377/28147.png"),
    ("gscloud",
     "https://t0.tianditu.gov.cn/img_w/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=img&STYLE=default&TILEMATRIXSET=w&FORMAT=tiles&TILEMATRIX=16&TILEROW=28147&TILECOL=54377"),
]
for name, url in tests:
    cmd = (
        f"curl -sS -m 8 -o /tmp/test-{name}.png "
        f"-w 'http=%{{http_code}} size=%{{size_download}} time=%{{time_total}}s' "
        f"-A 'ar-hud-test/1.0' '{url}' "
        f"2>&1 ; echo"
    )
    _, o, e = c.exec_command(cmd)
    out = o.read().decode("utf-8", errors="replace").strip()
    err = e.read().decode("utf-8", errors="replace").strip()
    print(f"{name:14s} {out or err}")

c.close()
