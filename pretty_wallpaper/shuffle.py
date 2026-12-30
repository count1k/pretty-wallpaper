"""Choose random images without early repetitions."""
import random


class Shuffle:
    def __init__(self):
        self._shown = set()

    def pick(self, paths, current=None):
        """Return one of `paths`, or None if there is no other image than the current one.

        No image is repeated until all of them have been returned.
        """
        paths = set(paths) - {current}
        left = paths - self._shown
        if not left:
            self._shown -= paths
            left = paths
        if not left:
            return None
        path = random.choice(sorted(left))
        self._shown.add(path)
        return path
