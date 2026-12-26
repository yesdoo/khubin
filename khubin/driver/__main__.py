"""python -m khubin.driver: started by the core, speaks the Driver API on stdin and stdout."""
from __future__ import annotations

import sys

from ..wire import Conn
from .system import NotHere


def main() -> int:
    conn = Conn()
    sys.setswitchinterval(0.001)            # several threads take turns; a mouse movement must not wait 5 ms for a picture
    try:
        from .service import Service
        from .system import here
        service = Service(conn, here)
    except NotHere as e:
        print(f"driver: {e}", file=sys.stderr)
        for m, _ in conn.messages():
            if "m" in m:
                conn.fail(m["id"], "no_display", str(e))
        return 2
    here.run(service.run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
