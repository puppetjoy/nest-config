from math import cos, exp, radians, sin, tau


def frame(t, leds):
    for i, (_, deg, pump) in enumerate(leds):
        a = radians(deg)
        if pump:
            moon = 0.5 + 0.5 * cos(tau * t / 19 - 0.8 * cos(a))
            halo = exp(4 * (cos(a) - 1)) * (0.5 + 0.5 * cos(tau * t / 11))
            rgb = (3 + 4 * moon + 5 * halo, 4 + 4 * moon + 4 * halo, 8 + 3 * moon + 3 * halo)
        else:
            bottom = i >= 30
            right = 21 <= i < 30 or i >= 38
            u = t - 2.7 * bottom - 1.2 * right
            light = 0
            for j in range(7):
                age = (u - 3.4 * j - 0.48 * sin(4 * j + right) + 12) % 23.8 - 12
                angle = 2.4 * j + 0.45 * right + 0.32 * sin(0.85 * age + j) + 0.18 * bottom
                light += exp(6 * (cos(a - angle) - 1) - (age / (0.78 + 0.4 * bottom)) ** 2) * (0.75 + 0.25 * cos(j * 5 + right))
            drift = 0.5 + 0.5 * sin(0.36 * u + sin(a))
            rgb = (1 + 14 * light, 1 + drift + 16 * light, 5 + 2 * drift + 17 * light)
        yield rgb
