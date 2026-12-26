"""`python -m tandem.ears`: started by the core, talks to it over stdin and stdout, leaves when stdin closes."""
from __future__ import annotations

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")      # NumPy would start a dozen threads and has work for none of them

from tandem.paths import models_dir  # noqa: E402  (NumPy reads the line above when it is loaded)
from tandem.wire import Conn  # noqa: E402

from .service import Service  # noqa: E402

if __name__ == "__main__":
    Service(Conn(), models_dir() / "ears").run()
    os._exit(0)         # the recogniser may be in the middle of something; nobody waits for it any more
