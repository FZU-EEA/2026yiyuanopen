"""Temporary verbose flash helper for diagnosing COM17 upload hangs."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import repl_flash_verify as f


def main() -> int:
    files = f.iter_upload_files()
    print("[DBG] files={}".format(len(files)), flush=True)
    repl = None
    try:
        print("[DBG] open COM17", flush=True)
        repl = f.RawRepl("COM17", 115200, timeout=1.0)
        print("[DBG] enter raw repl", flush=True)
        repl.enter_raw_repl()
        print("[DBG] mkdirs begin", flush=True)
        f.mkdirs(repl, files)
        print("[DBG] mkdirs done", flush=True)
        for index, path in enumerate(files, 1):
            remote = f.board_path_for(path)
            print(
                "[FLASH][WRITE] {}/{} {} -> {}".format(
                    index, len(files), path.relative_to(f.ROOT), remote
                ),
                flush=True,
            )
            f.upload_file(repl, path)
        print("[FLASH][PASS] files={}".format(len(files)), flush=True)
        return 0
    except Exception as exc:
        print("[FLASH][FAIL] {!r}".format(exc), flush=True)
        raise
    finally:
        if repl is not None:
            try:
                repl.exit_raw_repl()
            except Exception:
                pass
            repl.close()


if __name__ == "__main__":
    raise SystemExit(main())
