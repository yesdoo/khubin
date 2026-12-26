"""python -m tandem.driver: started by the core, speaks the Driver API on stdin and stdout."""
from __future__ import annotations

import sys

from ..wire import Conn
from .x11 import NoDisplay


def main() -> int:
    conn = Conn()
    sys.setswitchinterval(0.001)            # several threads take turns; a mouse movement must not wait 5 ms for a picture
    try:
        from .service import Service
        service = Service(conn)
    except NoDisplay as e:
        print(f"driver: {e}", file=sys.stderr)
        for m, _ in conn.messages():
            if "m" in m:
                conn.fail(m["id"], "no_display", str(e))
        return 2
    service.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
