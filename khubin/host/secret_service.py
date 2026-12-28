"""The keyring of a Linux desktop (GNOME, KDE, KeePassXC), through the Secret Service that all of them offer on the session bus.

A keyring that is locked, because the person logs in without a password, counts as none: it would ask for a password that many people
do not know they have.
"""
from __future__ import annotations

import os
from typing import Any

SERVICE, ROOT, KIND = "org.freedesktop.secrets", "/org/freedesktop/secrets", "org.freedesktop.Secret."
NOTHING = "/"                   # the path that stands for no object
PATIENCE = 3                    # seconds


def bus() -> str:
    """The address of the session bus. libdbus itself asks for it only once in the life of a program, and a test that has a bus of its own
    would then write into the person's keyring."""
    return os.environ.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path={os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}'}/bus"


class Keyring:
    """Use it with `with`. Raises OSError when there is none, or none that is open."""

    def __init__(self) -> None:
        self._bus: Any = None

    def __enter__(self) -> Keyring:
        try:
            import dbus
            import dbus.bus

            self._dbus, self._bus = dbus, dbus.bus.BusConnection(bus())
            self._bus.set_exit_on_disconnect(False)         # libdbus would end us together with the bus
            _, self._session = self._ask(ROOT, "Service", "OpenSession", "plain", dbus.String("", variant_level=1))
        except Exception as e:                              # no D-Bus, no module for it, nobody who keeps secrets
            self.__exit__()
            raise OSError(f"no keyring: {e}") from None
        return self

    def __exit__(self, *_: object) -> None:
        if self._bus:
            self._bus.close()

    def _ask(self, path: str, kind: str, method: str, *args: Any) -> Any:
        thing = self._bus.get_object(SERVICE, path, introspect=False)
        return getattr(thing, method)(*args, dbus_interface=KIND + kind, timeout=PATIENCE)

    def _known_as(self, name: str) -> Any:
        return self._dbus.Dictionary({"application": "khubin", "name": name}, signature="ss")

    def _items(self, name: str) -> list[str]:
        """Those of ours that can be read. Raises OSError when the only one is behind a lock."""
        try:
            free, locked = self._ask(ROOT, "Service", "SearchItems", self._known_as(name))
        except self._dbus.DBusException as e:
            raise OSError(f"the keyring cannot be searched: {e.get_dbus_name()}") from None
        if locked and not free:
            raise OSError("the keyring is locked")
        return list(free)

    def get(self, name: str) -> str | None:
        for item in self._items(name):
            try:
                return bytes(self._ask(item, "Item", "GetSecret", self._session)[2]).decode()
            except (self._dbus.DBusException, UnicodeDecodeError):
                continue                                    # it has just been deleted, or is not one of ours
        return None

    def put(self, name: str, value: str) -> None:
        dbus = self._dbus
        what = dbus.Dictionary({KIND + "Item.Label": f"Khubin ({name})", KIND + "Item.Attributes": self._known_as(name)}, signature="sv")
        secret = dbus.Struct((self._session, dbus.ByteArray(b""), dbus.ByteArray(value.encode()), "text/plain; charset=utf8"), signature="oayays")
        try:
            item, prompt = self._ask(ROOT + "/aliases/default", "Collection", "CreateItem", what, secret, True)      # True: in the place of an older one
        except dbus.DBusException as e:
            raise OSError(f"the keyring does not take it: {e.get_dbus_name()}") from None
        if item == NOTHING or prompt != NOTHING:
            raise OSError("the keyring wants a password first")

    def delete(self, name: str) -> None:
        for item in self._items(name):
            try:
                self._ask(item, "Item", "Delete")
            except self._dbus.DBusException as e:
                raise OSError(f"the keyring keeps it: {e.get_dbus_name()}") from None
