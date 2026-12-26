"""`python -m khubin.ears`: started by the core, talks to it over stdin and stdout, leaves when stdin closes."""
from __future__ import annotations

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")      # NumPy would start a dozen threads and has work for none of them
os.environ["ORT_DISABLE_TELEMETRY"] = "1"               # otherwise ONNX Runtime tells Microsoft when and how it is used

from khubin.host import models_dir  # noqa: E402  (both read these lines when they are loaded)
from khubin.wire import Conn  # noqa: E402

from .service import Service  # noqa: E402

if __name__ == "__main__":
    Service(Conn(), models_dir() / "ears").run()
    os._exit(0)         # the recogniser may be in the middle of something; nobody waits for it any more
