"""Where things are on the screen, from what programs say about it. Without any program."""
import pytest

from khubin.driver.a11y_items import overlap
from khubin.driver.a11y_roles import R, S
from khubin.driver.linux import a11y_names as names
from khubin.driver.linux import a11y_programs as programs
from khubin.driver.linux import a11y_tree as tree


@pytest.mark.parametrize("reported,visible,whole,scale", [(900, 1800, 1880, 2.0), (940, 1800, 1880, 2.0), (1854, 3708, 3708, 2.0), (900, 900, 940, 1.0), (1000, 1250, 1300, 1.25), (3708, 3708, 3708, 1.0), (1000, 1500, 1500, 1.5)])
def test_pixels_per_logical_pixel(reported, visible, whole, scale):
    assert programs.window_scale(reported, visible, whole) == scale


def test_only_what_is_on_the_screen():
    """A window that is half outside: the screen cuts it off."""
    top = tree.Surface((":1", "/w"), 0, 0, 1.0, overlap((-500, 100, 1000, 800), (0, 0, 1920, 1080)))
    root = tree.Node((":1", "/w"), None, top)
    root.st, root.role, root.raw, root.clip = S.SHOWING, R.FRAME, (-500, 100, 1000, 800), top.rect

    def button(x, w):
        n = tree.Node((":1", f"/{x}"), root, top)
        n.st, n.role, n.box = S.SHOWING | S.SENSITIVE, R.BUTTON, (x, 200, w, 40)
        return names.node_item(n)
    assert button(-300, 100) is None and button(100, 80).box == (100, 200, 80, 40)
    assert button(-40, 100).box == (0, 200, 60, 40) and button(-95, 100) is None      # only its right edge can be seen: of no use


def test_the_true_corner_of_a_gtk4_widget():
    """The program gives the corner of the inside with the size of the outside: 10 and 5 for this button."""
    top = tree.Surface((":1", "/w"), 0, 0, 2.0, (0, 0, 1000, 1000))

    def node(up, role, x, y, w, h, kids=0):
        n = tree.Node((":1", f"/{id(up)}{role}{x}{y}"), up, top)
        n.st, n.role, n.raw, n.x, n.y, n.refs = S.SHOWING, role, (x, y, w, h), x + (up.x if up else 0), y + (up.y if up else 0), [None] * kids
        if up:
            up.kids.append(n)
        return n
    window = node(None, R.FRAME, 0, 0, 500, 500, 1)
    button = node(window, R.BUTTON, 110, 55, 100, 34, 1)        # really at 100, 50
    label = node(button, R.LABEL, 0, 0, 80, 24)
    tree.undo_padding([window, button, label])
    assert button.pad == (10, 5) and tree.on_screen(button) == (200, 100, 200, 68)


@pytest.mark.parametrize("raw,window,where", [((0, 0, 396, 324), (0, 0, 792, 648), (0, 0)), ((0, 6, 131, 126), (0, 0, 262, 264), (0, 6)), ((40, 90, 131, 126), (0, 0, 262, 252), (0, 0)), ((0, 0, 100, 100), (0, 0, 262, 264), None), ((0, 0, 300, 100), (0, 0, 262, 264), None)])
def test_which_window_a_popover_has(raw, window, where):
    assert tree.gap(raw, 2.0, window) == where
