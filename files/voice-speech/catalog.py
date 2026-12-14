"""Restrict audio.cpp and its checksum-pinned GGUF to the gateway catalog."""
import json
from pathlib import Path
import shutil
import struct
import sys

from service import LANG, VOICES


def encode(obj):
    return json.dumps(obj, separators=(',', ':'), ensure_ascii=False).encode()


def catalog(raw):
    spec = json.loads(raw)
    option = next(x for x in spec['options']['request'] if x['name'] == 'voice_id')
    if not set(VOICES) <= set(option['values']):
        raise ValueError('missing Kokoro presets')
    option['values'] = spec['ui']['builtin_voices'] = VOICES
    spec['languages'] = list(LANG.values())
    spec['description'] = f'Kokoro 82M multilingual text-to-speech with {len(VOICES)} preset voices.'
    return encode(spec)


def string(data):
    return struct.pack('<Q', len(data)) + data


def strings(items):
    return struct.pack('<IQ', 8, len(items)) + b''.join(string(x.encode()) for x in items)


def filter_model(src, dst):
    # Only the first ten GGUF v3 metadata fields contain catalog/assets.
    # Keep tensor descriptors, relative offsets and all weights byte-identical.
    def number(fmt='Q'):
        return struct.unpack('<' + fmt, src.read(struct.calcsize(fmt)))[0]

    def text():
        return src.read(number()).decode()

    def field(key, kind):
        if text() != key or number('I') != kind:
            raise ValueError(f'unexpected GGUF field: {key}')
        return string(key.encode()) + struct.pack('<I', kind)

    def array(kind):
        if number('I') != kind:
            raise ValueError('unexpected GGUF array type')
        return range(number())

    header = src.read(24)
    if header[:8] != b'GGUF\x03\0\0\0':
        raise ValueError('expected GGUF v3')
    for key in ['general.architecture', 'general.name']:
        header += field(key, 8) + string(text().encode())
    for key, selected in [('kokoro.languages', list(LANG.values())), ('kokoro.voices', VOICES)]:
        header += field(key, 9) + strings(selected)
        if not set(selected) <= {text() for _ in array(8)}:
            raise ValueError(f'incomplete {key}')
    header += field('audiocpp.model_spec.version', 4) + src.read(4)
    header += field('audiocpp.model_spec.family', 8) + string(text().encode())
    header += field('audiocpp.model_spec.json', 8)
    spec = catalog(text())
    prefix = 'audiocpp.embedded_files.'
    names_key = field(prefix + 'names', 9)
    names = [text() for _ in array(8)]
    offsets_key = field(prefix + 'offsets', 9)
    offsets = [number() for _ in array(10)]
    data_key = field(prefix + 'data', 9)
    size = len(array(0))
    start = src.tell()
    if len(offsets) != len(names) + 1 or offsets[-1] != size or offsets != sorted(offsets):
        raise ValueError('invalid embedded file offsets')
    files = {}
    for name, a, b in zip(names, offsets, offsets[1:]):
        if name.startswith('unidic/') or name == 'g2p/ja.json':
            continue
        if name.startswith('voices/') and Path(name).stem not in VOICES:
            continue
        src.seek(start + a)
        files[name] = src.read(b - a)
    voices = json.loads(files['voices.json'])
    files['voices.json'] = encode({v: voices[v] for v in VOICES})
    versions = json.loads(files['g2p/versions.json'])
    del versions['unidic']
    files['g2p/versions.json'] = encode(versions)
    for voice in VOICES:
        if not files['voices/' + voices[voice]['path']]:
            raise ValueError(f'empty preset: {voice}')
    positions = [0]
    for data in files.values():
        positions.append(positions[-1] + len(data))
    table = names_key + strings(files) + offsets_key + struct.pack('<IQ', 10, len(positions))
    table += struct.pack(f'<{len(positions)}Q', *positions) + data_key + struct.pack('<IQ', 0, positions[-1])
    # Legal trailing JSON whitespace preserves the original 32-byte GGUF alignment.
    end = start + size
    padding = (end - len(header) - len(string(spec)) - len(table) - positions[-1]) % 32
    dst.write(header + string(spec + b' ' * padding) + table)
    for data in files.values():
        dst.write(data)
    src.seek(end)
    shutil.copyfileobj(src, dst)


if __name__ == '__main__':
    source = Path(sys.argv[1])
    if source.suffix == '.json':
        source.write_bytes(catalog(source.read_bytes()))
    else:
        with source.open('rb') as src, open(sys.argv[2], 'wb') as dst:
            filter_model(src, dst)
