import math


def frame(t, leds):
    for _, angle, pump in leds:
        if pump:
            height = math.cos(math.radians(angle))
            glow = (1 - math.cos(math.tau * t / 12 - 0.85 * height)) / 2
            rgb = (1 + 10 * glow ** 2, 5 + 10 * glow, 13 + 6 * glow)
        else:
            lag = (60 * t - angle + 90) % 360 - 90
            core = math.exp(-0.5 * (lag / 23) ** 2)
            tail = math.exp(-0.5 * (lag / (71 if lag > 0 else 19)) ** 2)
            rgb = (24 * core, 21 * core + 10 * tail, 11 * core + 26 * tail)
        yield rgb
