"""Kestrel: clockwise from noon; Thermalright correction is 33.75 degrees."""
FPS = 24
# Channel, first pixel, count, clockwise degrees from noon, signed step.
# The Thermalrights start a quarter of a pixel clockwise from noon.
RINGS = (
    (1, 0, 12, 150, 30),
    (2, 0, 9, 135, 40),
    (2, 9, 9, 135, 40),
    (3, 0, 8, 11.25, -45),
    (4, 0, 8, 11.25, -45),
)


def geometry():
    for channel, first, count, zero, step in RINGS:
        for i in range(count):
            angle = (zero + step * i) % 360
            # Reflect the radiator view to match the bottom fans in space.
            if channel == 2:
                angle = (180 - angle) % 360
            yield 3 * ((channel - 1) * 255 + first + i), angle, channel == 1


LEDS = tuple(geometry())
