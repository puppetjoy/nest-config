"""Private Nest speech API. Only the gateway listens outside container loopback."""
import array
import email.policy
import fcntl
import http.client
import io
import json
import os
import re
import secrets
import signal
import sys
import subprocess
import tempfile
import threading
import time
import wave
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from normalize import RECOMMENDED_VOICES, VOICE_LANG_CODES, normalize_for_tts

VOICES = Path(__file__).with_name('voices.txt').read_text().split()
LANG = dict(a='en-us', b='en-gb', e='es', f='fr-fr', h='hi', i='it', p='pt-br', z='zh')
MODEL = 'whisper-large-v3-turbo'
workers = {}
evidence = {}
lock = threading.Lock()
ready = threading.Event()


def request(port, path, body=None, mime='application/json'):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=240 if body else 2)
    try:
        conn.request('POST' if body else 'GET', path, body, {'Content-Type': mime})
        response = conn.getresponse()
        data = response.read()
        if 400 <= response.status < 500:
            raise ValueError('unsupported worker input')
        if response.status != 200:
            raise RuntimeError(f'worker {port} returned {response.status}')
        return data
    finally:
        conn.close()


def infer(kind, path, body, mime='application/json'):
    # One request at a time. Read only this call's completed graph receipts;
    # worker logs can include private text and never leave the anonymous file.
    port, proc, log = workers[kind]
    log.truncate(0)
    log.seek(0)
    result = request(port, path, body, mime)
    trace = os.pread(log.fileno(), log.tell(), 0).decode(errors='replace')
    if kind == 'stt':
        stages = dict(re.findall(r'stage=(\w+) Vulkan0_matmul=([1-9]\d*) other_matmul=0', trace))
        if not {'encoder', 'decoder'} <= stages.keys():
            raise RuntimeError('missing Whisper Vulkan evidence')
    else:
        graphs = re.findall(r'speech graph=.*? backend=(\S+) mm=(\d+) nodes=\d+ status=(\d+)', trace)
        if not {98, 101} <= {int(mm) for _, mm, _ in graphs} or any(dev != 'Vulkan0' or status != '0' for dev, _, status in graphs):
            raise RuntimeError('missing Kokoro Vulkan evidence')
        stages = {'graphs': len(graphs), 'matmuls': sum(int(mm) for _, mm, _ in graphs)}
    evidence[kind] = dict(backend='Vulkan0', **stages, calls=evidence.get(kind, {}).get('calls', 0) + 1)
    return result


def speech(args):
    voice = args.get('voice', 'af_heart')
    speed = float(args.get('speed', 1))
    text = args['input']
    if (args.get('model', 'kokoro') != 'kokoro' or args.get('response_format', 'wav') != 'wav'
            or voice not in VOICES or not 0.25 <= speed <= 4 or not isinstance(text, str) or len(text) > 4096):
        raise ValueError('invalid speech options')
    normalize = args.get('normalize', True)
    text = normalize_for_tts(text) if normalize else text
    if not text.strip():
        raise ValueError('empty input')
    lang = VOICE_LANG_CODES[voice[:2]]
    body = dict(model='kokoro', voice=voice, language=LANG[lang], input=text, speed=speed, response_format='wav')
    start = time.monotonic()
    audio = infer('tts', '/v1/audio/speech', json.dumps(body).encode())
    with wave.open(io.BytesIO(audio)) as wav:
        duration = wav.getnframes() / wav.getframerate()
        samples = array.array('h', wav.readframes(wav.getnframes()))
        if (wav.getparams()[:3] != (1, 2, 24000) or not samples or max(map(abs, samples)) < 100
                or sum(abs(x) > 32760 for x in samples) > len(samples) // 100):
            raise RuntimeError('invalid waveform')
    elapsed = time.monotonic() - start
    return audio, {'Voice': voice, 'Lang': lang, 'Normalized': str(normalize).lower(), 'Seconds': f'{duration:.3f}',
                   'Wall-Seconds': f'{elapsed:.3f}', 'RTF': f'{elapsed / duration:.3f}'}


def transcribe(fields):
    if fields.get('model', MODEL) not in (MODEL, 'large-v3-turbo', 'turbo', 'whisper-turbo'):
        raise ValueError('unsupported model')
    language = fields.get('language', 'en')
    temperature = float(fields.get('temperature', 0))
    prompt = fields.get('initial_prompt', '')
    if not re.fullmatch('[a-z]{2,4}', language) or not 0 <= temperature <= 1 or len(prompt) > 4096:
        raise ValueError('invalid transcription options')
    decoded = subprocess.run(['/opt/voice-speech/bin/ffmpeg', '-v', 'error', '-i', 'pipe:0', '-t', '1801', '-ac', '1',
                              '-ar', '16000', '-f', 's16le', 'pipe:1'], input=fields['file'], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=60)
    if decoded.returncode or not 0 < len(decoded.stdout) <= 1800 * 32000:
        raise ValueError('invalid or oversized audio')
    # Long, repeated passages can collapse into one phrase within Whisper's
    # context window. Split independent windows at pauses, not mid-word. Keep
    # the full stream intact when previous-text conditioning is requested.
    pcm = memoryview(decoded.stdout).cast('h')
    parts = []
    while len(pcm) > 16 * 16000 and fields.get('condition_on_previous_text', 'false').lower() == 'false':
        cuts = range(10 * 16000, 14 * 16000, 320)
        cut = min(cuts, key=lambda i: sum(map(abs, pcm[i-640:i+640])))
        if max(map(abs, pcm[cut-640:cut+640])) > 600:
            break
        parts.append(transcribe_window(pcm[:cut], fields, language, temperature, prompt))
        pcm = pcm[cut:]
    parts.append(transcribe_window(pcm, fields, language, temperature, prompt))
    return {'text': ' '.join(' '.join(parts).split())}


def transcribe_window(pcm, fields, language, temperature, prompt):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', ''))
        wav.writeframes(pcm.cast('B'))
    boundary = secrets.token_hex(24)
    body = bytearray()
    for key, val in dict(language=language, temperature=temperature, prompt=prompt,
                         condition_on_previous_text=fields.get('condition_on_previous_text', 'false').lower()).items():
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{val}\r\n'.encode())
    body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode())
    body.extend(buf.getvalue())
    body.extend(f'\r\n--{boundary}--\r\n'.encode())
    response = infer('stt', '/inference', bytes(body), f'multipart/form-data; boundary={boundary}')
    return json.loads(response)['text'].strip()


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, format, *args):
        pass

    def reply(self, result, status=200, headers=None):
        audio = isinstance(result, bytes)
        payload = result if audio else json.dumps(result).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'audio/wav' if audio else 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        for key, value in (headers or {}).items():
            self.send_header('X-Nest-TTS-' + key, value)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/live':
            return self.reply({'status': 'ok'})
        if url.path == '/health':
            ok = ready.is_set() and all(p.poll() is None for _, p, _ in workers.values())
            return self.reply(dict(status='ok' if ok else 'unavailable', device='vulkan', stt_model=MODEL,
                                   tts_model='kokoro', evidence=evidence.copy()), 200 if ok else 503)
        if url.path == '/v1/audio/voices':
            return self.reply(dict(default='af_heart', recommended=RECOMMENDED_VOICES, cached=VOICES,
                                   language_prefixes=VOICE_LANG_CODES))
        if url.path == '/v1/models':
            return self.reply({'data': [dict(id=m, object='model', owned_by='nest') for m in ('kokoro', MODEL)]})
        if url.path == '/v1/audio/normalize':
            text = parse_qs(url.query).get('text', [''])[0]
            return self.reply(dict(input=text, normalized=normalize_for_tts(text)))
        self.reply({}, 404)

    def do_POST(self):
        # Include queued speech. One descriptor per caller; process death drops the signal.
        if os.environ.get('NEST_SPEECH_GATE'):
            with open(os.environ['NEST_SPEECH_GATE'], 'rb') as gate:
                fcntl.flock(gate, fcntl.LOCK_SH)
                return self.serve_audio()
        return self.serve_audio()

    def serve_audio(self):
        if not ready.is_set() or not lock.acquire(timeout=25):
            return self.reply({'detail': 'not ready or busy'}, 503)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 32 * 1024 * 1024:
                return self.reply({}, 413)
            body = self.rfile.read(size)
            if self.path == '/v1/audio/speech':
                audio, headers = speech(json.loads(body))
                return self.reply(audio, headers=headers)
            if self.path == '/v1/audio/transcriptions':
                header = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode()
                msg = BytesParser(policy=email.policy.default).parsebytes(header + body)
                fields = {}
                for part in msg.iter_parts():
                    key = part.get_param('name', header='content-disposition')
                    value = part.get_payload(decode=True)
                    if not isinstance(value, bytes):
                        raise ValueError()
                    fields[key] = value if key == 'file' else value.decode()
                return self.reply(transcribe(fields))
            self.reply({}, 404)
        except (KeyError, ValueError, TypeError, AttributeError):
            self.reply({'detail': 'invalid request'}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            print('inference failed:', type(exc).__name__, flush=True)
            ready.clear()
            self.reply({'detail': 'inference failed'}, 503)
        finally:
            lock.release()


def main():
    model = dict(id='kokoro', family='kokoro_tts', path='/opt/voice-speech/data/koko.gguf', task='tts', mode='offline',
                 voice_presets={v: dict(voice_id=v) for v in VOICES})
    config = dict(host='127.0.0.1', port=8080, backend='vulkan', lazy_load=False, ui=False, models=[model])
    Path('/tmp/server.json').write_text(json.dumps(config))
    server = ThreadingHTTPServer(('0.0.0.0', 8090), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for kind, port, cmd in [('tts', 8080, '/opt/voice-speech/bin/aserver --config /tmp/server.json'),
                            ('stt', 8081, '/opt/voice-speech/bin/wserver -m /opt/voice-speech/data/turbo.bin -t 4 --host 127.0.0.1 --port 8081')]:
        log = tempfile.TemporaryFile(buffering=0)
        workers[kind] = port, subprocess.Popen(cmd.split(), stderr=log, stdout=log), log
    for port, proc, log in workers.values():
        for _ in range(480):
            if proc.poll() is not None:
                raise RuntimeError(f'worker {port} exited during startup')
            try:
                request(port, '/health')
                break
            except (OSError, RuntimeError):
                time.sleep(1)
        else:
            raise TimeoutError(port)
    for voice in ['af_heart', 'af_alloy', 'bm_fable']:
        audio, _ = speech(dict(input='Please check the network and restart the server.', voice=voice))
        text = transcribe({'file': audio})['text'].lower()
        print('warmup', voice, text, flush=True)
        if 'network' not in text or 'server' not in text:
            raise RuntimeError('roundtrip failed')
    ready.set()
    while ready.is_set() and all(p.poll() is None for _, p, _ in workers.values()):
        time.sleep(1)
    raise RuntimeError('worker unhealthy')


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        main()
    finally:
        for _, worker, _ in workers.values():
            worker.terminate()
