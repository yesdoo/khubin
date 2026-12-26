"""The microphones of this computer, and who records on it: linux.py (PipeWire or PulseAudio), mac.py (Core Audio) or win.py (WASAPI).

Each of them brings along
    microphones()                   -> (every real microphone, the id of the one that the system prefers, or ""). What the computer plays
                                    itself is none. Raises NoMic. Must answer within 2 s, even when the sound of this computer hangs
    Recorder(mic, heard, lost)      records until close(). heard(bytes): 16 kHz mono s16le, some 10 to 60 ms at a time. lost(any_sound, why, denied):
                                    once, when the sound ends by itself, or cannot begin; any_sound: whether there had been some; denied: as in
                                    NoMic, False when it is left out. Both come from a thread of the recorder, and nothing is heard any more
                                    once close() has returned. May raise NoMic. It never goes over to another microphone by itself: in the
                                    worst case that would be what the computer plays
"""
from __future__ import annotations

import sys

from .mic import Mic, NoMic

if sys.platform == "darwin":
    from .mac import Recorder, microphones
elif sys.platform == "win32":
    from .win import Recorder, microphones
else:
    from .linux import Recorder, microphones  # noqa: F401  (Recorder: for service.py)


def choose(wanted: str) -> Mic:
    """The microphone the person picked; when it is not there (or none was picked), the system's own choice."""
    found, default = microphones()
    if not found:
        raise NoMic("no microphone is connected")
    by_id = {m.id: m for m in found}
    return by_id.get(wanted) or by_id.get(default) or found[0]
