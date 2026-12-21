from math import cos, exp, radians, sin, tau


def frame(t, leds):
    phase = tau * t / 16
    for _, deg, pump in leds:
        a = radians(deg)
        if pump:
            y = cos(a)
            flame = 0.5 + 0.35 * sin(2 * phase - 0.8 * y) + 0.09 * sin(4.7 * t + y) + 0.06 * sin(7.1 * t - 0.6 * y)
            rgb = (10 + 10 * flame, 3 + 5 * flame, flame ** 2)
        else:
            x = a - phase
            ruby = exp(3.6 * (cos(2 * x) - 1))
            pine = (1 - ruby) ** 2 * (6 + 2 * cos(x))
            star = exp(16 * (sin(x) - 1)) * (0.5 + 0.5 * cos(8 * phase)) ** 2
            glint = exp(18 * (-sin(x) - 1)) * (0.5 - 0.5 * cos(6 * phase)) ** 3
            gold = star + 0.8 * glint
            rgb = (22 * ruby + 21 * gold, pine * (1 - gold) + 10 * gold, pine * 0.04 + gold)
        yield rgb
