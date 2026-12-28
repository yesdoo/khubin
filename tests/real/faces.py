"""What the first five minutes ask of a real system, without a window: its name, its language, and the models from their makers.

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.faces

It fetches the 12 MB of the eyes, and only the beginning of the 665 MB of the ears, which it then puts off and takes up again."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path


async def models(folder: Path) -> list[str]:
    from khubin.core import models as M
    came, wrong, jobs = [], [], []

    def later(work):
        jobs.append(asyncio.create_task(work))
        return jobs[-1]
    m = M.Models(later, lambda: None, came.append)
    part = folder / "ears/encoder_int8.onnx.part"

    async def until(true, seconds=90):
        for _ in range(seconds * 10):
            if true():
                return True
            await asyncio.sleep(0.1)
        wrong.append(f"waited too long: {m.told()} {came}")
        return False
    m.fetch()
    await until(lambda: came == ["eyes"] and part.exists() and part.stat().st_size > 5_000_000)
    m.fetch(ears=False)
    await asyncio.sleep(1)
    size = part.stat().st_size
    await asyncio.sleep(1)
    if part.stat().st_size != size or m.state != "off":
        wrong.append("putting it off did not stop it")
    m.fetch()
    await until(lambda: part.stat().st_size > size + 5_000_000)
    print("models:", came, m.told(), f"{size} bytes, then {part.stat().st_size}")
    for j in jobs:
        j.cancel()
    return wrong


def main() -> int:
    if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
        print("only on a computer that nobody uses: KHUBIN_REAL_DESKTOP=yes")
        return 2
    folder = Path(tempfile.mkdtemp(prefix="kb"))
    os.environ["KHUBIN_MODELS"] = str(folder)
    from khubin import host
    print("machine:", host.machine(), "| version:", host.version(), "| language:", host.language(), "| away:", host.away(), flush=True)
    wrong = asyncio.run(models(folder))
    if host.NAME == "mac" and host.version() < (15, 0):
        wrong.append("a Mac without a version")
    print("\n".join(wrong) or "all good")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
