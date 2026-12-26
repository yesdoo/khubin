"""install.sh, run for real in a home folder that is made up, without the network. The packages and the models are stand-ins."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
FETCH = "import sys\nprint('fetching')\nsys.exit({})\n"


class Computer:
    """Somebody whose folders have spaces and Thai letters in their names."""

    def __init__(self, folder: Path):
        self.project, self.home = folder / "โปรเจกต์ ของ ฉัน", folder / "บ้าน ของฉัน"
        for d in (self.project / "tools", self.home, folder / "run"):
            d.mkdir(parents=True)
        shutil.copytree(PROJECT / "khubin", self.project / "khubin", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(PROJECT / "install.sh", self.project)
        self.needs("")
        self.models(there=True)
        self.app = self.home / ".local/share/khubin"
        self.command, self.menu = self.home / ".local/bin/khubin", self.home / ".local/share/applications/khubin.desktop"
        # Its own runtime folder, or "khubin quit" would reach a Khubin that the person at this computer is using.
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "XDG_RUNTIME_DIR": str(folder / "run"), "PIP_NO_INDEX": "1", "LC_ALL": "C.UTF-8"}

    def needs(self, packages: str) -> None:
        (self.project / "requirements.txt").write_text(packages + "\n")

    def models(self, there: bool) -> None:
        for name in ("fetch_ears_model.py", "fetch_eyes_model.py"):
            (self.project / "tools" / name).write_text(FETCH.format(0 if there else 1))

    def install(self, *options: str) -> subprocess.CompletedProcess:
        return subprocess.run([self.project / "install.sh", *options], env=self.env, cwd="/", capture_output=True, text=True, timeout=120)

    def version(self) -> str:
        """Asked for in the project's folder, where one is after the installation. It holds a version of its own."""
        return subprocess.run([self.command, "--version"], env=self.env, cwd=self.project, capture_output=True, text=True, timeout=30).stdout.strip()


@pytest.fixture(scope="module")
def computer(tmp_path_factory):
    if subprocess.run(["/usr/bin/python3", "-c", "import dbus, ensurepip, PIL, gi"], env={**os.environ, "PYTHONPATH": ""}, capture_output=True).returncode:
        pytest.skip("this computer lacks the Ubuntu packages that Khubin needs")
    return Computer(tmp_path_factory.mktemp("install"))


# One after the other these tell the life of one installation.


def test_an_unknown_option_installs_nothing(computer):
    r = computer.install("--unistall")
    assert r.returncode == 2 and "--uninstall" in r.stdout and not computer.app.exists()


def test_without_the_models_one_can_type_already(computer):
    """The installation broke off before the last step: no command, no entry in the menu. python3-venv had been missing at the
    first try; what that leaves behind was taken for a finished environment for ever after."""
    subprocess.run(["/usr/bin/python3", "-m", "venv", "--without-pip", "--system-site-packages", computer.app / "venv"], check=True)
    site = next((computer.app / "venv/lib").glob("python3*")) / "site-packages"
    (site / "pip.py").write_text("raise ImportError('No module named pip')\n")       # as on a computer without python3-pip
    computer.models(there=False)
    r = computer.install()
    assert r.returncode == 1 and "a model is still missing" in r.stdout and "ยังขาดโมเดล" in r.stdout, r.stderr
    assert computer.version().startswith("Khubin ") and f'Exec="{computer.command}"' in computer.menu.read_text()


def test_the_second_time_it_is_complete(computer):
    computer.models(there=True)
    r = computer.install()
    assert r.returncode == 0 and "Done." in r.stdout, r.stderr


def test_an_update_that_fails_leaves_the_older_version_alone(computer):
    """There was no internet when the packages of the new version were to be fetched, and the older one had gone already."""
    (computer.app / "app/khubin/__init__.py").write_text('__version__ = "0.9"\n')
    computer.needs("a-package-that-only-the-new-version-needs==1.0")
    r = computer.install()
    assert r.returncode and "Run ./install.sh again" in r.stdout and computer.version() == "Khubin 0.9"
    computer.needs("")
    assert computer.install().returncode == 0 and computer.version() != "Khubin 0.9"


def test_it_can_be_removed_again(computer):
    settings = computer.home / ".config/khubin/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("{}")
    assert computer.install("--uninstall").returncode == 0
    assert not computer.app.exists() and not computer.command.exists() and not computer.menu.exists() and settings.exists()
    assert computer.install("--uninstall", "--all").returncode == 0 and not settings.exists()
