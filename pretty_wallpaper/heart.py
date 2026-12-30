"""Shape of the heart that marks favorites."""


def heart_path(cr, x, y, scale=1):
    """Create the path of a heart around (x, y), 25 × 20 px large."""
    cr.save()
    cr.translate(x, y)
    cr.scale(scale, scale)
    cr.new_path()
    cr.move_to(0, 9)
    cr.curve_to(-15, -1, -10, -11, -5, -10)
    cr.curve_to(-2.5, -10, -1, -8.5, 0, -6)
    cr.curve_to(1, -8.5, 2.5, -10, 5, -10)
    cr.curve_to(10, -11, 15, -1, 0, 9)
    cr.close_path()
    cr.restore()


RED = 0.9, 0.12, 0.25
