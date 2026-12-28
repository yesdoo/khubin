"""How quick the computer is that runs the tests, and what to do about its moods."""
import functools
import os
import warnings

SLOW = 4 if os.environ.get("CI") else 1                 # what "at once" and "soon" are multiplied with: GitHub's computers do many things at a time
TRIES = 3


def a_few_tries(test):
    """For an async test of what has to be quick, or needs a clean sound. A computer that stands still for a moment spoils one try, and so does a
    Chrome that swallows a part of the sound it was given; code that is too slow or deaf spoils them all. Each spoiled try stands among the warnings,
    so that somebody can see when there are too many."""
    @functools.wraps(test)
    async def tries(*a, **k):
        for left in reversed(range(TRIES)):
            try:
                return await test(*a, **k)
            except Exception as e:
                if not left:
                    raise
                warnings.warn(f"{test.__name__} gets another try: {str(e)[:300]}")
    return tries
