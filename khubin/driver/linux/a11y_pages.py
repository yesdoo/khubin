"""Web pages in Chrome, Firefox and WebKit programs.

A page can have thousands of parts, so it is not walked but searched, in one call, and what the search finds is asked for
its place and its name. A search ends when it has found enough. On a page with 15,000 parts all useful things take 80 ms,
but the first sixty 1 ms as long as the page is not scrolled far down. So a big page is searched for some things first;
the others are added if they are found in time, and else they are there for the next look.

Then the page is asked what lies in the middle of each: a button may be covered by a banner, an entry cut off by the box it
scrolls in, and the middle of a link that goes over two lines may be next to the link. Chrome's answer to that is a guess
from the boxes it knows, and worse: when the point lies in the box of the last thing it really looked up, it names that
thing, be it the whole page. The truth comes 3 to 5 ms later and is there for whoever asks again, or much later when the
script of the page is busy. One point can wait for that; for a list of sixty things the guess has to do, and is only believed
where it cannot be such a memory.
"""
from __future__ import annotations

import time
from typing import Any, Generator, NamedTuple

from ..a11y_items import Box, Item, called, overlap
from ..a11y_roles import DIALOGS, HEADERS, USEFUL, R, S, useful
from ..system import inside
from .a11y_bus import TEXT, Call, Job, Patient, Pause, Ref, as_bits, as_ref, as_refs, ask, at_point, extents, matches, prop, role, state
from .a11y_tree import Node, Reader, page_scale

SOME, MOST = 60, 500    # useful things on one page: so many are looked for first, and so many at all
PORTION = 120           # of them are asked about at a time
KNOWN_PAGES = 40
RETRY = 10.0
BEARABLE = 0.1          # searching keeps the browser busy: after a search longer than this there is a pause
ENOUGH = 0.045          # seconds that must be left after a search to ask about what it has found
LAST = 0.03             # and after the search for the others, when some are listed already
FOR_NAMES = 0.02        # and after the places, to choose and look for missing names
LINE = 30               # css px: a link higher than this may go over more than one line
TRUTH = 0.008           # seconds after which Chrome has looked up what is really at a point
TO_DESCRIBE = 0.02      # seconds that a point needs once it is known what is there
OLD = 0.4               # by then even a busy page has looked up the last point
POINTS = 8              # so many are asked about at a time: in a table of a thousand lines each may take 2 ms
FEW = 8                 # more doubtful things than this at a time, or most of them, are a wrong memory of Chrome's
QUICK = 0.02            # a page that is searched faster than this is small enough to list everything on it


class Search:
    """When a page was last searched for so many things, and how long that took."""
    __slots__ = ("most", "asked", "took", "running")

    def __init__(self, most: int, took: float | None):
        self.most, self.asked, self.took, self.running = most, -1e9, took, False

    def due(self, bearable: float) -> bool:
        took = self.took or 0.0
        return not self.running and time.monotonic() - self.asked > (10 * took if took > bearable else 0)

    def fits(self, seconds: float) -> bool:
        return self.took is not None and self.took < seconds


class Known:
    """What has been found on a page. Whether it is still there, and where, is always asked again."""
    __slots__ = ("refs", "roles", "unable_until", "more", "some", "all", "last")

    def __init__(self) -> None:
        self.refs: list[Ref] = []
        self.roles: dict[Ref, int] = {}     # these never change
        self.unable_until = 0.0
        self.more = False               # are there more than some?
        self.some, self.all = Search(SOME, 0.0), Search(MOST, None)
        self.last: tuple[float, float, float] | None = None     # the last point that was asked about, and when

    @property
    def able(self) -> bool:
        """Some programs cannot search. But it may just not have been ready, so it is tried again now and then."""
        return time.monotonic() >= self.unable_until

    def keep(self, search: Search, found: Any) -> None:
        search.running, search.took = False, time.monotonic() - search.asked
        if found is None:
            if search.took < 5:         # an error after so long means only that the browser was hanging
                self.unable_until = time.monotonic() + RETRY
            return
        refs = as_refs(found)
        if search is self.some:
            self.more = len(refs) >= SOME
            if self.more:
                new = set(refs)
                refs += [r for r in self.refs if r not in new][:MOST - SOME]
            else:
                self.all.took = search.took         # it has gone through the whole page
        self.refs = refs
        self.roles = {r: self.roles[r] for r in refs if r in self.roles}


class Thing(NamedTuple):
    """Something in sight on a page."""
    ref: Ref
    role: int
    st: int
    name: str
    box: Box


Page = tuple[Node, Known]
Todo = list[tuple[Ref, Known, Search]]


class Pages:
    def __init__(self) -> None:
        self._known: dict[Ref, Known] = {}
        self._big: list[Page] = []                  # those of the last look that are not searched while somebody waits

    def forget(self, program: str) -> None:
        for ref in [r for r in self._known if r[0] == program]:
            del self._known[ref]

    # ---- everything on them

    def items(self, job: Job, reader: Reader) -> Generator[list[Call], list, list[Item]]:
        """The useful things in sight on the pages of a window. An answer that is too late now is there for the next look."""
        pages = [(n, self._known.setdefault(n.ref, Known())) for n in reader.tree.pages]
        while len(self._known) > KNOWN_PAGES + len(pages):
            del self._known[next(iter(self._known))]
        spare = 0.6 * (job.left() - ENOUGH)         # the browser may be busier than it was the last time
        small = [(n, k) for n, k in pages if k.able and k.all.fits(spare)]
        big = [(n, k) for n, k in pages if k.able and not k.all.fits(spare)]
        yield from self._search(job, [(n.ref, k, k.all) for n, k in small if k.all.due(BEARABLE)], job.left() - ENOUGH)
        yield from self._search(job, [(n.ref, k, k.some) for n, k in big if k.some.fits(spare) and k.some.due(BEARABLE)], job.left() - ENOUGH)
        if walk := [n for n, k in pages if not k.able]:
            yield from reader.read_below(walk)      # this program cannot search
        pages = [(n, k) for n, k in pages if k.able]
        found: dict[int, dict[Ref, Thing | None]] = {id(n): {} for n, _ in pages}
        yield from self._look_at(job, pages, found)
        new = [(n, k) for n, k in big if k.more and k.all.took is None]
        yield from self._search(job, [(n.ref, k, k.all) for n, k in new if k.all.due(BEARABLE)], job.left() - LAST)
        yield from self._look_at(job, [(n, k) for n, k in new if k.able], found)
        self._big = big
        return [i for n, _ in pages for i in sort_out(n, [t for t in found[id(n)].values() if t], reader.popups)]

    def search_on(self, job: Job) -> Generator[list[Call], list, None]:
        """Search big pages while nobody waits for it, but not more than a tenth of the time."""
        big, self._big = self._big, []
        yield from self._search(job, [(n.ref, k, k.some) for n, k in big if not k.some.fits(QUICK) and k.some.due(0)], 0)
        yield from self._search(job, [(n.ref, k, k.all) for n, k in big if k.more and k.all.due(0)], 0)

    def _search(self, job: Job, todo: Todo, seconds: float) -> Generator[list[Call], list, None]:
        if job.late:
            return                                  # nothing is sent any more, so no answer would ever end this search
        for _, _, search in todo:
            search.running, search.asked = True, time.monotonic()
        yield Patient([matches(ref, [*USEFUL, *DIALOGS], S.SHOWING, search.most) for ref, _, search in todo], max(0.0, seconds),
                      lambda i, found: todo[i][1].keep(todo[i][2], found))

    def _look_at(self, job: Job, pages: list[Page], found: dict[int, dict[Ref, Thing | None]]) -> Generator[list[Call], list, None]:
        """Ask for the places of everything known on these pages, and for the names of what is in sight."""
        for page, known in pages:
            s, view, have = page_scale(page), page.seen, found[id(page)]
            refs = [r for r in known.refs if r not in have]
            for at in range(0, len(refs), PORTION):
                if job.left() < FOR_NAMES:
                    return
                some = refs[at:at + PORTION]
                have |= dict.fromkeys(some)
                places = zip(some, (yield [extents(r) for r in some]))
                here = [(r, box) for r, raw in places if raw is not None and min((box := overlap(scaled(raw, s), view))[2:]) >= 3]
                fresh = [r for r, _ in here if r not in known.roles]
                answers = yield [role(r) for r in fresh] + [c for r, _ in here for c in (state(r), prop(r, "Name"))]
                known.roles |= {r: int(ro) for r, ro in zip(fresh, answers) if ro is not None}
                for (r, box), st, name in zip(here, answers[len(fresh)::2], answers[len(fresh) + 1::2]):
                    if st is not None and r in known.roles:
                        have[r] = Thing(r, known.roles[r], as_bits(st), called(known.roles[r], name), box)

    # ---- is it really there

    def reachable(self, job: Job, items: list[Item]) -> Generator[list[Call], list, list[Item]]:
        """Without what lies under something else. What can only be clicked in a part of it gets the place of that part."""
        ours = [i for i in items if i.page]
        if not ours:
            return items
        until = time.monotonic() + job.left() / 2           # what the fields contain is asked for after this
        whole = {id(i): i.box for i in ours}
        yield from self._unwrap(ours)
        # The first question is about something small: that is then what Chrome remembers while we ask about them all.
        begun, smallest = time.monotonic(), min(ours, key=lambda i: i.box[2] * i.box[3])
        yield [self._at(smallest.page, *smallest.middle)]
        yield Pause(max(0.0, TRUTH - time.monotonic() + begun))
        spots = [(i, *i.middle, whole[id(i)]) for i in ours]
        for last in (False, True):
            others = yield from self._others_at(spots, until)
            missed = [(i, other) for i, other in zip(ours, others) if other]
            covered = yield from self._lies_over(missed)
            doubtful = len(missed) - len(covered)
            if doubtful <= min(FEW, len(others) // 2):
                break
            if last or time.monotonic() > until:
                missed = [(i, other) for i, other in missed if id(i) in covered]
                break
            yield Pause(TRUTH)                              # that was still the old memory
        parts = [(i, part) for i, _ in missed for part in (i.box, *_edges(i.box))]
        others = yield from self._others_at([(i, x + w / 2, y + h / 2, whole[id(i)]) for i, (x, y, w, h) in parts], until)
        free: dict[int, Box] = {}
        for (i, part), other in zip(parts, others):
            if other is None:
                free.setdefault(id(i), part)
        for i, _ in missed:
            i.box = free.get(id(i), i.box)
        return [i for i in items if id(i) not in covered or id(i) in free]

    def _others_at(self, spots: list[tuple[Item, float, float, Box]], until: float) -> Generator[list[Call], list, list[Ref | None]]:
        """What a click at (x, y) reaches when that is neither the item nor something in it. The list ends where the time
        was up."""
        refs: list[Ref | None] = []
        for at in range(0, len(spots), POINTS):
            if time.monotonic() > until:
                break
            some = spots[at:at + POINTS]
            answers = yield [self._at(i.page, x, y) for i, x, y, _ in some]
            refs += [ref if (ref := as_ref(a)) != i.ref else None for a, (i, *_) in zip(answers, some)]
        known = list(dict.fromkeys(r for r in refs if r))
        raws = dict(zip(known, (yield [extents(r) for r in known])))
        out: list[Ref | None] = []
        for (i, _, _, whole), ref in zip(spots, refs):
            raw = raws.get(ref)
            box = overlap(scaled(raw, page_scale(i.page)), i.page.seen) if raw is not None else (0, 0, 0, 0)
            out.append(ref if box[2] * box[3] > 0 and not _mostly_in(box, whole) else None)
        return out

    def _at(self, page: Node, x: float, y: float) -> Call:
        s = 1.0 if page.top.real_points else page_scale(page)
        self._known.setdefault(page.ref, Known()).last = x, y, time.monotonic()
        return at_point(page.ref, x / s, y / s)

    def _lies_over(self, missed: list[tuple[Item, Ref]]) -> Generator[list[Call], list, set[int]]:
        """The items that something is painted over: what comes later on a page lies on top. What comes before an item may
        be what it is a part of, and then it says nothing."""
        pages = {i.page.ref for i, _ in missed if i.page.ref in self._known and self._known[i.page.ref].all.fits(QUICK)}
        order: dict[Ref, int] = {}
        for answer in (yield [matches(page, range(1, 131), S.SHOWING, 1500) for page in pages]):
            order |= {ref: n for n, ref in enumerate(as_refs(answer))}
        return {id(i) for i, other in missed if order.get(other, -1) > order.get(i.ref, len(order))}

    def _unwrap(self, items: list[Item]) -> Generator[list[Call], list, None]:
        """The place of a link that goes over several lines is the box around all of them, and its middle can lie between
        two lines or in front of the first word. The letter in the middle of its text is certainly on the link."""
        tall = [i for i in items if i.role == R.LINK and i.box[3] > LINE * i.page.top.scale]
        counts = yield [prop(i.ref, "CharacterCount", TEXT) for i in tall]
        links = [(i, int(n)) for i, n in zip(tall, counts) if n is not None and n > 1]
        letters = yield [ask(i.ref, TEXT, "GetCharacterExtents", "iu", at, 0) for i, n in links for at in (0, n // 2, n - 1)]
        for (i, _), first, middle, last in zip(links, letters[0::3], letters[1::3], letters[2::3]):
            if first is None or middle is None or last is None or last[1] < first[1] + first[3] / 2:
                continue                                # all on one line
            for letter in (middle, first, last):
                x, y, w, h = scaled(letter, page_scale(i.page))
                if w > 0 and h > 0 and inside(i.box, x + w / 2, y + h / 2):
                    half = max(w / 2, min(x + w / 2 - i.box[0], i.box[0] + i.box[2] - x - w / 2))
                    i.box = (x + w / 2 - half, y, 2 * half, h)
                    break

    # ---- one point on them

    def at(self, job: Job, page: Node, x: float, y: float, sure: bool = False) -> Generator[list[Call], list, Ref | None]:
        """The innermost thing that a click at this point of a page reaches. Nothing else that lies there is of interest: a
        menu may be made of parts that have no role at all, and below it are boxes to tick. `sure`: take all the time there is."""
        last, question = self._known.setdefault(page.ref, Known()).last, self._at(page, x, y)
        begun = time.monotonic()
        guess = found = as_ref((yield [question])[0])
        pause = max(TRUTH, 2 * (time.monotonic() - begun))
        while job.left() > TO_DESCRIBE + pause:
            yield Pause(pause)
            found = as_ref((yield [question])[0]) or guess
            if found is None or page.top.real_points:
                return found                                # Firefox has no such memory
            if found == guess and sure:
                continue
            if last is None or abs(last[0] - x) + abs(last[1] - y) < 4:
                return found
            raw = (yield [extents(found)])[0]
            if raw is None or not inside(scaled(raw, page_scale(page)), *last[:2]) or found != guess and begun - last[2] > OLD:
                return found
            # The last point lies in it too: this may still be what Chrome remembers of that. A busy page takes its time.
        if found is None or found == page.ref:
            return found
        # Is there something smaller in it, such as the button on a card?
        within = as_refs((yield [matches(found, USEFUL, S.SHOWING, POINTS * 4)])[0])
        boxes = zip(within, (yield [extents(r) for r in within]))
        return next((r for r, raw in reversed(list(boxes)) if raw is not None and inside(scaled(raw, page_scale(page)), x, y)), found)


def sort_out(page: Node, things: list[Thing], popups: list[Box]) -> list[Item]:
    """What can be used of the things in sight on a page, given in the order in which they are on it."""
    own: list[Item] = []
    dialogs: list[tuple[int, Box]] = []             # (how many came before it, its place)
    for t in things:
        if t.role in DIALOGS:                       # what it hides comes before it
            own = [i for i in own if not inside(t.box, *i.middle)]
            dialogs.append((len(own), t.box))
        elif useful(t.role, t.st) and (t.role not in HEADERS or t.st & S.FOCUSABLE):
            own.append(Item(t.ref, t.role, t.st, t.name, t.box, page=page, popup=page.top.popup))
    for at, i in enumerate(own):
        i.popup |= any(at >= start and inside(box, *i.middle) for start, box in dialogs)
    # A closed list reports the entry that is chosen as if it were showing, and not always at the place of the list.
    lists = [i.box for i in own if i.role == R.COMBO_BOX]
    return [i for i in own if any(inside(p, *i.middle) for p in popups) or not (
        i.role == R.MENU_ITEM and i.st & S.SELECTED or i.role in (R.MENU_ITEM, R.LIST_ITEM) and any(inside(b, *i.middle) for b in lists))]


def scaled(raw: Any, s: float) -> Box:
    return int(raw[0]) * s, int(raw[1]) * s, int(raw[2]) * s, int(raw[3]) * s


def _mostly_in(a: Box, b: Box) -> bool:
    both = overlap(a, b)
    return both[2] * both[3] >= 0.6 * max(1.0, a[2] * a[3])


def _edges(b: Box) -> list[Box]:
    """The upper, lower, left and right third."""
    x, y, w, h = b
    return [(x, y, w, h / 3), (x, y + h * 2 / 3, w, h / 3), (x, y, w / 3, h), (x + w * 2 / 3, y, w / 3, h)]
