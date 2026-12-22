"""Post one stage dispatch as the human: python -B dispatch_send.py <room> <dispatch-file> <coordinator-agent-id> <log-file>."""
import datetime
import pathlib
import subprocess
import sys

B = r"C:\Users\prade\AppData\Local\Band\band.exe"
room, path, coord, log = sys.argv[1:5]
msg = pathlib.Path(path).read_text(encoding="utf8").strip()
r = subprocess.run([B, "room", "send", room, msg, "--mention", coord],
                   capture_output=True, text=True, encoding="utf8", timeout=90)
with open(log, "a", encoding="utf8") as f:
    f.write(f"{datetime.datetime.now().astimezone().isoformat()} band room send {room} <{pathlib.Path(path).name} {len(msg)} chars> --mention {coord} exit={r.returncode}\n")
print(r.returncode, (r.stdout or "").strip()[:200], (r.stderr or "").strip()[:200])
sys.exit(r.returncode)
