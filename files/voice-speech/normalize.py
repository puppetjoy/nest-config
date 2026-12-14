"""Nest pronunciation and normalization rules."""
import re

VOICE_LANG_CODES = {
    'af': 'a', 'am': 'a',
    'bf': 'b', 'bm': 'b',
    'ef': 'e', 'em': 'e',
    'ff': 'f',
    'hf': 'h', 'hm': 'h',
    'if': 'i', 'im': 'i',
    'jf': 'j', 'jm': 'j',
    'pf': 'p', 'pm': 'p',
    'zf': 'z', 'zm': 'z',
}
RECOMMENDED_VOICES = ['af_heart', 'af_nova', 'af_alloy']
PRONUNCIATIONS = [
    (re.compile(r'\bKubeCM\b'), 'cube see em'),
    (re.compile(r'\bkubectl\b'), 'cube control'),
    (re.compile(r'\bllama-qwen\b', re.IGNORECASE), 'llama qwen'),
    (re.compile(r'\bEyrie\b'), 'airy'),
    (re.compile(r'\bOpenVox\b'), 'open vox'),
    (re.compile(r'\bROCm\b'), 'rock em'),
    (re.compile(r'\bStrix Halo\b'), 'Strix halo'),
]

def normalize_url(scheme: str, value: str):
    suffix = ''
    while value and value[-1] in '.!?':
        suffix = value[-1] + suffix
        value = value[:-1]
    return 'link' + suffix

def normalize_path(match):
    value = match.group(0)
    suffix = ''
    while value and value[-1] in '.,;:':
        suffix = value[-1] + suffix
        value = value[:-1]
    parts = [part for part in value.split('/') if part and part != '~']
    if not parts:
        return 'path recorded' + suffix
    return 'path ' + ' '.join(parts[:3]) + (' and more' if len(parts) > 3 else '') + suffix

def smooth_recorded_phrases(text: str):
    text = re.sub(r'\b(?:request\s+recorded\s*){2,}', 'request recorded', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(?:task\s+recorded\s*){2,}', 'task recorded', text, flags=re.IGNORECASE)
    text = re.sub(r'\brecorded\s+recorded\b', 'recorded', text, flags=re.IGNORECASE)
    return text

def normalize_for_tts(text: str):
    exact_match = re.match(r'^\s*(?:exact|verbatim)\s*:\s*(.+)\s*$', text, flags=re.IGNORECASE | re.DOTALL)
    if exact_match:
        return re.sub(r'\s+', ' ', exact_match.group(1)).strip()

    normalized = text
    normalized = re.sub(r'https://([^\s,;]+)', lambda m: normalize_url('H T T P S', m.group(1)), normalized)
    normalized = re.sub(r'http://([^\s,;]+)', lambda m: normalize_url('H T T P', m.group(1)), normalized)
    normalized = re.sub(r'\b(?:agent\s+request|request)\s+ar-[0-9]{8}-[0-9]{6}-[0-9a-f]{6,12}\b', 'request recorded', normalized, flags=re.IGNORECASE)
    normalized = re.sub(r'\bar-[0-9]{8}-[0-9]{6}-[0-9a-f]{6,12}\b', 'request recorded', normalized, flags=re.IGNORECASE)
    normalized = re.sub(r'\b(?:acceptance\s+ID\s*[:=]?\s*)?rva-[0-9]{8}-[0-9]{6}-[0-9a-f]{6,12}\b', 'review acceptance recorded', normalized, flags=re.IGNORECASE)
    normalized = re.sub(r'\btask\s+t_[0-9a-f]{8,16}\b', 'task recorded', normalized, flags=re.IGNORECASE)
    normalized = re.sub(r'\bt_[0-9a-f]{8,16}\b', 'task recorded', normalized, flags=re.IGNORECASE)
    normalized = re.sub(r'\b(commit|revision|rev)\s*[:=]?\s*[0-9a-f]{7,40}\b', r'\1 recorded', normalized, flags=re.IGNORECASE)
    normalized = re.sub(r'\b(?:sha(?:-?256)?|checksum|digest|hash)\s*[:=]?\s*[0-9a-f]{32,128}\b', 'checksum recorded', normalized, flags=re.IGNORECASE)
    normalized = re.sub(r'\b[0-9a-f]{32,128}\b', 'checksum recorded', normalized, flags=re.IGNORECASE)
    normalized = re.sub(r'(?<!\w)/(?:[A-Za-z0-9._-]+/?)+', normalize_path, normalized)
    for pattern, replacement in PRONUNCIATIONS:
        normalized = pattern.sub(replacement, normalized)
    normalized = smooth_recorded_phrases(normalized)
    normalized = re.sub(r'\s+', ' ', normalized).strip()
    return normalized
