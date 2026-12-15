#!/bin/zsh
set -eu
cd -- "${0:A:h}"
/usr/bin/python3 - <<'PY'
import fcntl
import http.client
import json
from pathlib import Path
import subprocess
import time

def ready():
    connection = http.client.HTTPConnection("127.0.0.1", 18764, timeout=2)
    try:
        connection.request("GET", "/api/operations/dates")
        response = connection.getresponse()
        return response.status == 200 and isinstance(json.load(response), list)
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()

logs = Path.home() / "Library/Logs"
with (logs / "com.wesley.shopee-cstore-workbench.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    if not ready():
        log = logs / "com.wesley.shopee-cstore-workbench.log"
        with log.open("ab") as stream:
            process = subprocess.Popen(["./换图", "--workbench", "--no-open"],
                                       stdin=subprocess.DEVNULL, stdout=stream, stderr=stream,
                                       start_new_session=True)
        for _ in range(60):
            if ready():
                break
            if process.poll() is not None:
                raise SystemExit(f"启动失败，请查看 {log}")
            time.sleep(0.25)
        else:
            raise SystemExit(f"工作台尚未就绪，请查看 {log}")
PY
