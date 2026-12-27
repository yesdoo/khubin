"""Pictures of the X server, with a stand-in for the server."""
import numpy as np

from khubin.driver.linux.camera import Camera


def test_a_picture_is_tried_again_when_the_screen_has_got_another_size(monkeypatch):
    """Whoever comes in through a remote desktop often changes the size of the screen, perhaps in the middle of a picture."""
    class Server:
        sizes = [(800, 600), (640, 480), (640, 480)]

        def size(self):
            return self.sizes.pop(0) if len(self.sizes) > 1 else self.sizes[0]

    camera = object.__new__(Camera)
    camera.d, camera.size, camera._image, camera._shm, camera._shared = Server(), (0, 0), None, None, False
    asked = []

    def part(rect):
        asked.append(rect)
        if len(asked) == 1:
            raise OSError("the X server gave no picture")
        return np.zeros(rect[:1:-1], np.uint32)
    monkeypatch.setattr(camera, "part", part, raising=False)
    assert camera.grab().shape == (480, 640) and asked == [(0, 0, 800, 600), (0, 0, 640, 480)]
