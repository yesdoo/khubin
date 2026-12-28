"""Plays core/hearing.py for tests of those who ask it. As it comes, nobody but our own recogniser is chosen; with `elsewhere = True` it is a service."""
import asyncio


class Hearing:
    elsewhere = False

    def __init__(self, settings, tell, change, later, say):
        self.settings, self.tell, self.change, self.later, self.say = settings, tell, change, later, say
        self.wishes, self.asked, self.woken, self.closed = [], [], 0, False
        self.answers, self.slow = {}, 0.05              # what was heard, by our words; and after how many seconds

    async def ask(self, sound, own):
        self.asked.append((sound, own))
        await asyncio.sleep(self.slow)
        return self.answers.get(own)

    def told(self):
        return {"chosen": self.settings["hearing"]["way"], "ways": [], "said": None, "trouble": ""}

    def status(self):
        return {"way": self.settings["hearing"]["way"], "trouble": "", "says": ""}

    def facts(self):
        return {"consent": "", "address": "", "connected": ("own",), "other": {}, "fetching": None, "ai_says": "", "trouble": "", "choices": (), "offers": ()}

    def do(self, p):
        self.wishes.append(p)

    def wake(self):
        self.woken += 1

    async def close(self):
        self.closed = True
