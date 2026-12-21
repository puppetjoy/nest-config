#!/usr/bin/env python3
"""Frozen Core for Kestrel. Stop frozen-core.service before calibration."""
import math
import runpy
import socket
import time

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


def frame(t):
    pixels = bytearray(8 * 255 * 3)
    for offset, angle, pump in LEDS:
        if pump:
            height = math.cos(math.radians(angle))
            glow = (1 - math.cos(math.tau * t / 12 - 0.85 * height)) / 2
            rgb = (1 + 10 * glow**2, 5 + 10 * glow, 13 + 6 * glow)
        else:
            lag = (60 * t - angle + 90) % 360 - 90
            core = math.exp(-0.5 * (lag / 23)**2)
            tail = math.exp(-0.5 * (lag / (71 if lag > 0 else 19))**2)
            rgb = (24 * core, 21 * core + 10 * tail, 11 * core + 26 * tail)
        pixels[offset:offset + 3] = bytes(map(round, rgb))
    return bytes(pixels)


def main():
    sdk = runpy.run_path('/usr/local/bin/airgoo')
    with socket.create_connection(('127.0.0.1', 6742), timeout=3) as sock:
        sdk['check'](sock)
        start = time.monotonic()
        while True:
            elapsed = time.monotonic() - start
            sdk['send'](sock, frame(elapsed % 12))
            deadline = start + (int(elapsed * FPS) + 1) / FPS
            time.sleep(max(0, deadline - time.monotonic()))


if __name__ == '__main__':
    main()
