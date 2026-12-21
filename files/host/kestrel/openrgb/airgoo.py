#!/usr/bin/env python3
"""Airgoo calibration. Preview only unless --live."""
import argparse
import contextlib
import socket
import struct
import time


def frames(channel, size, start, action):
    if not (1 <= channel <= 8 and 0 <= start < size <= 255):
        raise ValueError('require A1..A8 and 0 <= index < size <= 255')
    black = bytes(8 * size * 3)
    indices = range(start, size) if action in ('step', 'chase') else [start]
    for index in indices:
        for component in range(3 if action == 'rgb' else 1):
            frame = bytearray(black)
            frame[((channel - 1) * size + index) * 3 + component] = 8
            yield index, 'RGB'[component], bytes(frame)
    yield None, 'black', black



HEADER = struct.Struct('<4sIII')
COUNT = 8 * 255


def receive(sock, length):
    data = bytearray()
    while len(data) < length:
        block = sock.recv(length - len(data))
        if not block:
            raise ConnectionError('SDK closed')
        data.extend(block)
    return data


def request(sock, command, payload=b''):
    # Legacy SDK v0 addresses the single controller by index.
    sock.sendall(HEADER.pack(b'ORGB', 0, command, len(payload)) + payload)
    if command == 1050:
        return bytearray()
    magic, device, reply, length = HEADER.unpack(receive(sock, HEADER.size))
    if (magic, device, reply) != (b'ORGB', 0, command) or length > 1048576:
        raise ValueError('unexpected SDK reply')
    return receive(sock, length)


def check(sock):
    if request(sock, 0) != struct.pack('<I', 1):
        raise ValueError('expected exactly one controller')
    info = request(sock, 1)
    markers = [b'Airgoo AG-F8-DRGB08\0', b'Direct\0']
    for ch in range(1, 9):
        markers.append(f'Channel A{ch}, LED 254\0'.encode())
    if not all(m in info for m in markers) or info[-4*COUNT-2:-4*COUNT] != struct.pack('<H', COUNT):
        raise ValueError('expected Airgoo A1-A8 at 255 logical LEDs each')
    print('Airgoo Direct: A1-A8, 255 logical positions each')


def send(sock, frame):
    # Expand trial lengths to the SDK stride; never resize or save a zone.
    size = len(frame) // 24
    pixels = bytearray(COUNT * 4)
    for ch in range(8):
        for component in range(3):
            start = ch * 255 * 4 + component
            pixels[start:start + 4*size:4] = frame[ch*size*3+component:(ch+1)*size*3:3]
    request(sock, 1050, struct.pack('<IH', 6 + len(pixels), COUNT) + pixels)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['hold', 'step', 'chase', 'rgb', 'black', 'check'])
    parser.add_argument('channel', nargs='?', type=int, choices=range(1, 9), default=1)
    parser.add_argument('size', nargs='?', type=int, default=255, help='trial length, not physical count')
    parser.add_argument('index', type=int, nargs='?', default=0)
    parser.add_argument('--live', action='store_true', help='send frames to the local OpenRGB service')
    args = parser.parse_args()
    if not 0 <= args.index < args.size <= 255:
        parser.error('require 0 <= index < size <= 255')
    with contextlib.ExitStack() as stack:
        sock = None
        if args.live:
            sock = stack.enter_context(socket.create_connection(('127.0.0.1', 6742), timeout=3))
            check(sock)
        if args.action == 'check':
            if not sock:
                parser.error('check requires --live')
            return
        try:
            if args.action != 'black':
                for index, color, frame in frames(args.channel, args.size, args.index, args.action):
                    if index is None:
                        break
                    if sock:
                        send(sock, frame)
                    print(f'{"Live" if sock else "Preview"} A{args.channel} index={index} {color} level=8', flush=True)
                    if args.action in ('step', 'hold'):
                        input('Enter to advance, Ctrl-C to stop: ')
                    else:
                        time.sleep(1)
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            if sock:
                send(sock, bytes(24))
                time.sleep(0.25)
            print('Blackout sent' if sock else 'Preview ended; no hardware access')


if __name__ == '__main__':
    main()
