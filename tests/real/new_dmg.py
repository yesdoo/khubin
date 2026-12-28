"""The finished image with the code of this branch: python -m tests.real.new_dmg OLD.dmg NEW.dmg"""
import sys
import tempfile
from pathlib import Path

old, new = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
from tests.real import mac_app as M  # noqa: E402

M.out = Path("out").resolve()
M.out.mkdir(exist_ok=True)
from tests.real import mac_lan as L  # noqa: E402
from tests.real.mac_lan_walk import make  # noqa: E402

place, folder = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
M.run("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", place, old)
M.run("ditto", place / "Khubin.app", folder / "Khubin.app")
M.run("hdiutil", "detach", "-force", place, must=False)
make(folder / "Khubin.app", L.Signer(), "io.github.yesdoo.khubin")
M.run("rm", "-rf", M.APP)
print(M.run("hdiutil", "create", "-volname", "Khubin", "-srcfolder", folder, "-ov", "-format", "UDZO", new, seconds=300))
