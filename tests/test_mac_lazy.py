"""Two threads of ours that ask PyObjC for the same name for the first time, on every system: with the part of PyObjC that stumbles over it."""
import importlib
import sys
import threading
import time
import types


def _as_in_pyobjc(*, globals_dict, functions):
    def __getattr__(name):
        if name not in functions:
            raise AttributeError(name)
        found = functions[name]
        time.sleep(0.02)                        # it asks the bundle
        functions.pop(name)                     # KeyError for the second thread, and an AttributeError for the third
        globals_dict[name] = found
        return found
    return (lambda: list(functions)), __getattr__


def test_a_name_is_found_by_all_who_ask_at_the_same_moment(monkeypatch):
    objc = types.ModuleType("objc")
    objc.createFrameworkDirAndGetattr = _as_in_pyobjc
    monkeypatch.setitem(sys.modules, "objc", objc)
    monkeypatch.delitem(sys.modules, "khubin.host.mac_lazy", raising=False)
    importlib.import_module("khubin.host.mac_lazy")
    quartz = types.ModuleType("Quartz")
    _, quartz.__getattr__ = objc.createFrameworkDirAndGetattr(globals_dict=vars(quartz), functions={"CGEventTapIsEnabled": 1})
    found = []

    def ask(wait):
        time.sleep(wait)
        try:
            found.append(quartz.CGEventTapIsEnabled)
        except Exception as e:
            found.append(repr(e))
    threads = [threading.Thread(target=ask, args=(n * 0.005,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    monkeypatch.delitem(sys.modules, "khubin.host.mac_lazy", raising=False)
    assert found == [1] * 6
