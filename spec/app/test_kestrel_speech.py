"""Kestrel gateway contract, without a GPU or model download."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[2] / 'files/voice-speech'
sys.path.insert(0, str(APP))
import service
sys.path.pop(0)

EXPECTED = """
af_alloy af_aoede af_bella af_heart af_jessica af_kore af_nicole af_nova
af_river af_sarah af_sky am_adam am_echo am_eric am_fenrir am_liam
am_michael am_onyx am_puck am_santa bf_alice bf_emma bf_isabella bf_lily
bm_daniel bm_fable bm_george bm_lewis ef_dora em_alex em_santa ff_siwis
hf_alpha hf_beta hm_omega hm_psi if_sara im_nicola pf_dora pm_alex
pm_santa zf_xiaobei zf_xiaoni zf_xiaoxiao zf_xiaoyi zm_yunjian zm_yunxi zm_yunxia
zm_yunyang
""".split()


class GatewayTest(unittest.TestCase):
    def test_retained_voices(self):
        self.assertEqual(service.VOICES, EXPECTED)
        self.assertEqual(set(service.VOICE_LANG_CODES), {v[:2] for v in EXPECTED})
        languages = dict(a='en-us', b='en-gb', e='es', f='fr-fr', h='hi', i='it', p='pt-br', z='zh')
        self.assertEqual(service.LANG, languages)
        with patch.object(service, 'infer', side_effect=InterruptedError) as infer:
            for voice in EXPECTED:
                with self.assertRaises(InterruptedError):
                    service.speech(dict(input='Hello', voice=voice))
                body = json.loads(infer.call_args.args[2])
                self.assertEqual((body['voice'], body['language']), (voice, languages[voice[0]]))

    def test_removed_voices_never_reach_inference(self):
        with patch.object(service, 'infer') as infer:
            for voice in 'jf_alpha jf_gongitsune jf_nezumi jf_tebukuro jm_kumo'.split():
                with self.assertRaisesRegex(ValueError, 'invalid speech options'):
                    service.speech(dict(input='Hello', voice=voice))
            infer.assert_not_called()

    def test_whisper_keeps_language_selection(self):
        with patch.object(service.subprocess, 'run') as decode, patch.object(service, 'infer') as infer:
            decode.return_value.returncode = 0
            decode.return_value.stdout = bytes(320)
            infer.return_value = b'{"text":""}'
            for language in ['ja', 'zh', 'en', 'auto']:
                service.transcribe(dict(file=b'audio', language=language))
                kind, path, body, _ = infer.call_args.args
                self.assertEqual((kind, path), ('stt', '/inference'))
                self.assertIn(f'name="language"\r\n\r\n{language}\r\n'.encode(), body)

    def test_whisper_transcript_spacing(self):
        for seconds, windows, expected in [
            (1, ['  Café!\n    東京\r\n\tA\u00a0 B…\n'], 'Café! 東京 A B…'),
            (1, ["Don't change iOS, OK?"], "Don't change iOS, OK?"),
            (1, ['\t\n '], ''),
            (27, ['One.\n  Two!\n', '\t', ' Three?\tFour.'], 'One. Two! Three? Four.'),
        ]:
            with self.subTest(windows=windows), patch.object(service.subprocess, 'run') as decode, patch.object(service, 'infer') as infer:
                decode.return_value.returncode = 0
                decode.return_value.stdout = bytes(seconds * 32000)
                infer.side_effect = [json.dumps({'text': text}).encode() for text in windows]
                self.assertEqual(service.transcribe(dict(file=b'audio')), {'text': expected})
                self.assertEqual(infer.call_count, len(windows))

    def test_build_and_runtime(self):
        build = (APP / 'build.sh').read_text()
        start = (APP / 'start.sh').read_text()
        self.assertNotIn('mecab', (build + start).lower())
        for item in ['libespeak-ng.so.1', 'espeak-ng-data']:
            self.assertIn(item, build)
            self.assertIn(item, start)
        self.assertIn('whisper-server', build)
        self.assertEqual(service.MODEL, 'whisper-large-v3-turbo')
