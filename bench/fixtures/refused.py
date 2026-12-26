"""The answer of a website that will not do what a page asks for."""
from __future__ import annotations


class Refused(ValueError):
    """The page asked for something that cannot be done; the text is shown on the page."""
