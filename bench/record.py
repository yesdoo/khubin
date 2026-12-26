#!/usr/bin/env python3
"""Record a virtual desktop as a small WebM film, 1920x1080, with the mouse pointer.

  record.py --name a film.webm [--seconds 20] [--fps 15]      until Ctrl+C, or for so many seconds

    r = Recorder(desk, Path("film.webm")); r.start(); ...; r.stop()
"""
from __future__ import annotations

import argparse
import signal
import subprocess
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path[0] = str(Path(__file__).resolve().parents[1])
    __package__ = "bench"

from .desk import Desk, DeskError


class Recorder:
    def __init__(self, desk: Desk, out: Path, fps: int = 15, size: tuple[int, int] = (1920, 1080), kbit: int = 3000):
        self.desk, self.out, self.fps, self.size, self.kbit = desk, Path(out).resolve(), fps, size, kbit
        self._process: subprocess.Popen | None = None

    def start(self) -> None:
        if self.out.suffix != ".webm":
            raise DeskError("the film has to be a .webm file: this computer has no encoder for MP4")
        w, h = self.size
        pipeline = ["ximagesrc", "use-damage=false", "show-pointer=true", "do-timestamp=true",
                    "!", f"video/x-raw,framerate={self.fps}/1", "!", "videoscale", "method=nearest-neighbour" if self._halves() else "method=bilinear",
                    "!", f"video/x-raw,width={w},height={h}", "!", "videoconvert", "!", "queue", "max-size-buffers=30", "leaky=downstream",
                    "!", "vp8enc", "deadline=1", "cpu-used=8", "threads=3", f"target-bitrate={self.kbit * 1000}", "end-usage=cq", "cq-level=18",
                    f"keyframe-max-dist={self.fps * 4}", "!", "webmmux", "!", "filesink", f"location={self.out}"]
        # Not in the desk's process group, so that the film is finished properly even while the desk is being stopped.
        self._process = subprocess.Popen(["gst-launch-1.0", "-e", "-q", *pipeline], env=self.desk.env, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True, text=True)

    def _halves(self) -> bool:
        return self.desk.size == (self.size[0] * 2, self.size[1] * 2)

    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def stop(self) -> Path:
        """Finish the film. Raises DeskError when there is none."""
        p, self._process = self._process, None
        if p is None:
            raise DeskError("the recorder was not running")
        if p.poll() is None:
            p.send_signal(signal.SIGINT)            # -e turns this into a proper end of the file
        try:
            _, err = p.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            _, err = p.communicate()
        if not self.out.exists() or self.out.stat().st_size < 1000:
            raise DeskError(f"no film was recorded: {(err or '').strip()[-400:]}")
        return self.out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--name", default="main", help="the desk, as in desk.py")
    ap.add_argument("--seconds", type=float, default=0)
    ap.add_argument("--fps", type=int, default=15)
    a = ap.parse_args()
    try:
        r = Recorder(Desk.load(a.name), a.out, a.fps)
        r.start()
        until = time.monotonic() + a.seconds if a.seconds else float("inf")
        try:
            while r.running() and time.monotonic() < until:
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass
        path = r.stop()
    except DeskError as e:
        print(f"record: {e}", file=sys.stderr)
        return 1
    print(f"{path}, {path.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
