import os, paramiko
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.3.203", username="radxa", password="radxa")
sftp = c.open_sftp()
out = r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\tile-samples"
os.makedirs(out, exist_ok=True)
for f in ["amap_road", "amap_sat", "tencent", "baidu", "osm_de", "gscloud"]:
    src = f"/tmp/test-{f}.png"
    dst = os.path.join(out, f + ".png")
    try:
        a = sftp.stat(src)
        sftp.get(src, dst)
        print(f"{f}: {a.st_size} bytes -> {dst}")
    except Exception as e:
        print(f"{f}: skip ({e})")
sftp.close(); c.close()
