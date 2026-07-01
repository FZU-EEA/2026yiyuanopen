#!/usr/bin/env python3
"""build_china_cells.py — 用 OpenCelliD 免费 token 下载中国(MCC=460)小区库并建本地 SQLite。

拿到 token 后一键跑（在服务端 venv 或本地任意 Python 都行）：
    python build_china_cells.py <OPENCELLID_TOKEN>

产物：与 server_cell_resolver.py 同目录的 cells.sqlite（带 (mcc,mnc,area,cell) 索引），
之后 resolver 查询完全离线、免 key。建好后在服务端 config.yaml 配 db_path 指向它即可。
"""
import os
import sys
import gzip
import shutil

import requests
import server_cell_resolver as r  # 同目录

HERE = os.path.dirname(os.path.abspath(__file__))
GZ = os.path.join(HERE, "460.csv.gz")
CSV = os.path.join(HERE, "460.csv")
DB = os.path.join(HERE, "cells.sqlite")
URL = "https://opencellid.org/ocid/downloads"


def main():
    if len(sys.argv) < 2:
        print("用法: python build_china_cells.py <OPENCELLID_TOKEN>")
        sys.exit(1)
    token = sys.argv[1].strip()

    print("[1/3] 下载中国(MCC=460)小区库 ...")
    with requests.get(URL, params={"token": token, "type": "mcc", "file": "460.csv.gz"},
                      stream=True, timeout=120) as resp:
        ct = resp.headers.get("content-type", "")
        if resp.status_code != 200 or "text/html" in ct:
            print(f"  下载失败 status={resp.status_code} ct={ct} body={resp.text[:200]}")
            print("  (token 无效 / 当日下载额度用完都会这样，OpenCelliD 每 token 每天有下载次数限制)")
            sys.exit(2)
        with open(GZ, "wb") as fh:
            for chunk in resp.iter_content(65536):
                fh.write(chunk)
    print(f"  保存 {GZ} ({os.path.getsize(GZ)} bytes)")

    print("[2/3] 解压 ...")
    with gzip.open(GZ, "rb") as fi, open(CSV, "wb") as fo:
        shutil.copyfileobj(fi, fo)
    print(f"  {CSV} ({os.path.getsize(CSV)} bytes)")

    print("[3/3] 建 SQLite ...")
    rows = r.build_sqlite_from_csv(CSV, DB, radio_filter=("LTE", "UMTS", "GSM"))
    print(f"  cells.sqlite 建好，{rows} 行 -> {DB}")

    # 自检：用一个示例 460 小区试解析（命中与否取决于该小区是否在库里）
    demo = {"mcc": 460, "mnc": 0, "lac": 12880, "cid": 187055887}
    print("自检 resolve_cell ->", r.resolve_cell(demo, {"db_path": DB}))
    print("完成。把服务端 config.yaml 的 plugins.cell_locator.db_path 指向这个 cells.sqlite 即可。")


if __name__ == "__main__":
    main()
