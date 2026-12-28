"""Which program has a terminal: with real shells on terminals of our own, and without a screen. Only the last test needs one."""
import asyncio
import os
import pty
import re
import subprocess
import time

import pytest

from khubin.driver.linux import terminals

from .test_mouse_keyboard import fresh


class Terminal:
    """A shell as a terminal program starts it. What it prints is thrown away."""

    def __init__(self) -> None:
        self.fd, inside = pty.openpty()
        self.shell = subprocess.Popen(["setsid", "--ctty", "bash", "--norc", "--noprofile"], stdin=inside, stdout=inside, stderr=inside)
        os.close(inside)
        os.set_blocking(self.fd, False)

    def type(self, text: str) -> None:
        os.write(self.fd, text.encode())

    def close(self) -> None:
        self.shell.kill()
        os.close(self.fd)
        self.shell.wait()


def becomes(wanted: str | None, terminal: Terminal) -> bool:
    until = time.monotonic() + 5
    while terminals.in_front(os.getpid()) != wanted and time.monotonic() < until:
        try:
            os.read(terminal.fd, 100_000)
        except BlockingIOError:
            pass
        time.sleep(0.03)
    return terminals.in_front(os.getpid()) == wanted


@pytest.fixture
def terminal():
    t = Terminal()
    yield t
    t.close()


def test_the_shell_at_its_prompt_and_what_it_starts(terminal, tmp_path):
    script = tmp_path / "setup.sh"
    script.write_text('#!/bin/bash\nread -p "name: " n\n')
    assert becomes("", terminal)
    for start, name, end in (("yes | less\n", "yes less", "q"), (f"bash {script}\n", "setup.sh", "x\n"), ("cat\n", "cat", "\x04")):
        terminal.type(start)
        assert becomes(name, terminal), f"{start!r}: {terminals.in_front(os.getpid())!r}"
        terminal.type(end)
        assert becomes("", terminal), f"after {start!r}: {terminals.in_front(os.getpid())!r}"


def test_several_terminals_of_one_program_cannot_be_told_apart(terminal):
    assert becomes("", terminal)
    other = Terminal()
    try:
        assert becomes(None, terminal)
    finally:
        other.close()
    assert becomes("", terminal)


def test_a_program_without_a_terminal():
    assert terminals.in_front(os.getpid()) is None
    assert terminals.in_front(2**22 + 1) is None


@pytest.mark.parametrize("window,yes", [("Gnome-terminal gnome-terminal-server", True), ("kitty kitty", True), ("Google-chrome google-chrome", False),
                                        ("libreoffice-calc libreoffice", False)])
def test_what_looks_like_a_terminal(window, yes):
    assert bool(re.search(terminals.LOOKS, window)) == yes


@pytest.mark.desk
@pytest.mark.asyncio(loop_scope="session")
async def test_the_driver_says_what_runs_in_the_window_in_front(rig, page):
    async def runs(wanted):
        for _ in range(60):
            if (got := (await rig.driver.call("focused")).get("runs")) == wanted:
                break
            await asyncio.sleep(0.1)
        return got
    await fresh(rig, page)
    assert await runs(None) is None                     # a browser
    await rig.act("open", text="Terminal")
    await rig.driver.call("settle", gen=rig.gen, after="open", final=True, timeout=15)
    await rig.look()
    assert await runs("") == ""
    await rig.act("type", text="cat | less\n")
    assert await runs("cat less") == "cat less"
    await rig.act("key", text="ctrl+c")
    await rig.act("key", text="q")
    assert await runs("") == ""
    await rig.act("type", text="exit\n")
    assert await runs(None) is None
