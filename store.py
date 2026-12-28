"""The real store of this system with the names that the speech uses."""
import os
import subprocess
import sys

sys.path.insert(0, os.getcwd())
from khubin import host
from khubin.core.ways import hearers, keys

base = "http://192.168.1.20:8080/v1"
listed = lambda: [x.strip() for x in subprocess.run(["cmdkey", "/list"], capture_output=True, text=True).stdout.splitlines() if "hubin" in x.lower() or "speech" in x]
print("moved:", os.environ.get("KHUBIN_HOME"), "| before:", hearers.key_for(base), listed())
print("kept:", keys.keep(hearers.key_name(base), "home-key"), listed())
print("found:", hearers.key_for(base) == ("home-key", ""))
keys.keep(f"service {base}", "the AI's key")
keys.forget(hearers.key_name(base))
print("without its own that of the AI:", hearers.key_for(base) == ("the AI's key", "other"), listed())
keys.forget(f"service {base}")
print("gone:", hearers.key_for(base) == ("", ""), listed())
