"""How quick the computer is that runs the tests."""
import os

SLOW = 4 if os.environ.get("CI") else 1                 # what "at once" and "soon" are multiplied with: GitHub's computers do many things at a time
