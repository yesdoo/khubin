"""A program of others that Khubin starts on a Mac does not see the screen and press keys with the permissions that the person has given to Khubin."""
import asyncio
import json
import os
import signal
import sys

import pytest

from khubin.host import tied

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="only a Mac lends permissions")
OF_OTHERS = """
import ctypes, json, os, signal, sys
print(json.dumps({"pid": os.getpid(), "answers": ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid(os.getpid()), "words": sys.argv[1:], "folder": os.getcwd(),
                  "here": os.environ.get("HERE")}), file=sys.stderr if len(sys.argv) > 2 else sys.stdout, flush=True)
if len(sys.argv) > 2: signal.pause()
"""


def test_it_answers_for_itself(tmp_path):
    async def go():
        env, theirs = {**os.environ, "HERE": "ที่นี่"}, [sys.executable, "-S", "-c", OF_OTHERS]
        once = json.loads(await tied.once([*theirs, "one"], tmp_path, env, 20))
        assert once["answers"] == once["pid"] and once["words"] == ["one"] and once["here"] == "ที่นี่"
        p = await tied.Tied.start([*theirs, "two", "words"], tmp_path, env)
        said = json.loads(await asyncio.wait_for(p.process.stderr.readline(), 20))
        assert said["answers"] == said["pid"] == p.process.pid and said["words"] == ["two", "words"] and os.path.realpath(said["folder"]) == os.path.realpath(tmp_path)
        await p.stop()
        assert p.process.returncode == -signal.SIGTERM, "and it still ends when we say so"
        assert "No such file" in await tied.once([str(tmp_path / "nothing")], tmp_path, env, 20)
    asyncio.run(go())
