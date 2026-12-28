"""Khubin: run your computer by talking or typing."""
from . import host as _host

__version__ = "0.9.0"
_host.prepare()                 # here, because every process of ours comes past this place before it loads anything else
