"""Run with the Hermes venv; no keys, network or private speech fixtures."""
import base64
import json
import runpy
import unittest
from pathlib import Path
from unittest.mock import patch

reader = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'files/app/hermes/realtime-tts.py'))


class Socket:
    def __init__(self, change, voice='alloy', status='completed'):
        self.change, self.voice, self.status = change, voice, status
        self.calls = []

    def send(self, data):
        request = json.loads(data)['response']
        assert request['conversation'] == 'none'
        assert request['audio']['output']['voice'] == 'alloy'
        text = request['input'][0]['content'][0]['text']
        self.calls.append(text)
        n = len(self.calls)
        audio = dict(request['audio']['output'], voice=self.voice)
        content = {'type': 'output_audio', 'transcript': self.change(n, text)}
        self.events = iter([
            {'type': 'response.output_audio.delta', 'response_id': n, 'delta': base64.b64encode(bytes([n, 0])).decode()},
            {'type': 'response.output_audio.done', 'response_id': n},
            {'type': 'response.done', 'response': {'id': n, 'status': self.status, 'audio': {'output': audio},
             'output': [{'status': 'completed', 'content': [content]}]}},
        ])

    def recv(self, timeout):
        assert 0 < timeout <= 20
        return json.dumps(next(self.events))


class Reading(unittest.TestCase):
    def test_only_failed_ranges_retried_in_order(self):
        sentence = 'Verify IPv6, Linux 6.18.56 and Qwen3.6 before publishing to the registry.'
        text = ' '.join([sentence] * 8)
        socket = Socket(lambda n, t: t[:-10] if n in (1, 3) else t)
        pcm = reader['read_script'](socket, 'alloy', text)
        self.assertEqual(pcm, bytes([2, 0, 4, 0, 5, 0]))
        self.assertEqual(socket.calls, [text, *[' '.join([sentence] * count) for count in (4, 4, 2, 2)]])

    def test_short_retry(self):
        socket = Socket(lambda n, t: 'extra ' + t if n == 1 else t)
        self.assertEqual(reader['read_script'](socket, 'alloy', 'IPv6'), bytes([2, 0]))

    def test_persistent_mismatch_is_bounded_and_private(self):
        socket = Socket(lambda n, t: 'unrelated')
        with self.assertRaisesRegex(ValueError, '^transcript mismatch after 4 attempts$'):
            reader['read_script'](socket, 'alloy', 'Private sentence. ' * 20)
        self.assertEqual(len(socket.calls), 4)

    def test_no_lossy_equivalence(self):
        for a, b in [('6.18.56', '61856'), ('-12', '12'), ('C++', 'C'), ('10%', '10'),
                     ('a part', 'apart'), ('A B', 'B A'), ('1,234', '1.234'), ('IPv6', 'IPv4'),
                     ('read it', 'say it'), ('read it', 'read it again'), ('read it', 'read')]:
            self.assertNotEqual(reader['normalized'](a), reader['normalized'](b))

    def test_bad_route_or_incomplete_not_retried(self):
        for kwargs in ({'voice': 'shimmer'}, {'status': 'incomplete'}):
            socket = Socket(lambda n, t: 'wrong', **kwargs)
            with self.assertRaises(RuntimeError):
                reader['read_script'](socket, 'alloy', 'Test')
            self.assertEqual(len(socket.calls), 1)

    def test_deadline_not_reset(self):
        socket = Socket(lambda n, t: 'wrong')
        with patch('time.monotonic', side_effect=[0, 1, 2, 3, 4, 121, 122]), self.assertRaises(TimeoutError):
            reader['read_script'](socket, 'alloy', 'Test')
        self.assertEqual(len(socket.calls), 1)


if __name__ == '__main__':
    unittest.main()
