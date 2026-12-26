"""Voxa 3D Composer Studio — Voice-to-JSON Musical Intent Compiler.

Translates natural producer voice/text commands into bar-quantized sequencer
and DAW actions. Runs an instant deterministic parser (< 2 ms) and optionally
enhances nuanced creative prompts via DeepSeek when DEEPSEEK_API_KEY is set.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request

VALID_LANES = ('drums', 'bass', 'chords', 'arp', 'perc', 'fx')
VALID_GENRES = ('deep_house', 'disco', 'afrohouse', 'organic_house', 'techno')
VALID_KEYS = ('Am', 'Fm', 'Dm', 'Cm')
VALID_WORLDS = ('obsidian', 'disco', 'minimal')

LANE_ALIASES = {
    'drums': ('drum', 'drums', 'kick', 'kick drum', 'beat', '909', 'snare', 'clap'),
    'bass': ('bass', 'bassline', 'bass line', 'baseline', 'base line', 'sub', 'sub-bass', 'sub bass', 'low end', 'low-end', '808', 'log drum'),
    'chords': ('chord', 'chords', 'cord', 'cords', 'rhodes', 'keys', 'piano', 'grand piano', 'salamander', 'pad', 'pads', 'synth chords'),
    'arp': ('arp', 'arpeggio', 'lead', 'melody', 'hook', 'synth', 'pluck', 'guitar', 'flamenco', 'spanish guitar', 'nylon guitar', 'oud', 'strings', 'violin', 'brass', 'horn', 'horns', 'trumpet'),
    'perc': ('perc', 'percussion', 'hat', 'hats', 'hi-hat', 'hihat', 'hi hat', 'high hat', 'high hats', 'shaker', 'shakers', 'rim', 'conga', 'palmas', 'darbuka'),
    'fx': ('fx', 'riser', 'sweep', 'swell', 'impact', 'noise', 'vocal', 'chop'),
}

TIMBRE_HINTS = {
    'flamenco': ('flamenco', 'spanish guitar', 'nylon guitar', 'acoustic guitar', 'guitar', 'rasgueado', 'andalusian'),
    'oud': ('oud', 'arabic', 'cairo', 'maqam', 'hijaz'),
    'piano': ('grand piano', 'salamander', 'acoustic piano', 'piano'),
    'strings': ('strings', 'violin', 'cello', 'orchestra', 'disco strings'),
    'brass': ('brass', 'horn', 'horns', 'trumpet', 'sax', 'saxophone'),
    'synth': ('acid', 'synth lead', 'saw', 'disco arp', 'bell'),
}

PATTERN_HINTS = {
    'drums': {'afro': 1, 'syncop': 1, 'disco': 2, 'funk': 2, 'half': 3, 'break': 3, 'four': 0, 'house': 0, 'club': 0},
    'bass': {'disco': 1, 'octave': 1, 'funk': 1, 'afro': 2, 'log': 2, 'sub': 3, 'sustained': 3, 'rolling': 0, 'deep': 0},
    'chords': {'piano': 4, 'grand': 4, 'salamander': 4, 'pad': 1, 'sustained': 1, 'lush': 1, 'funk': 2, 'offbeat': 2, 'disco': 2, 'pluck': 3, 'broken': 3, 'rhodes': 0, 'warm': 0, 'stab': 0},
    'arp': {'flamenco': 4, 'guitar': 4, 'spanish': 4, 'nylon': 4, 'oud': 5, 'arabic': 5, 'cairo': 5, 'acid': 1, 'hypnotic': 1, 'hook': 2, 'melod': 2, 'strings': 2, 'brass': 2, 'bell': 3, 'sparse': 3, 'disco': 0, '16th': 0},
    'perc': {'afro': 1, 'shaker': 1, 'darbuka': 1, 'disco': 2, 'open': 2, 'palmas': 2, 'minimal': 3, 'sparse': 3, 'club': 0, 'shuffle': 0},
    'fx': {'impact': 1, 'drop': 1, 'swell': 2, 'airy': 2, 'off': 3, 'riser': 0, 'build': 0},
}


def _find_lanes(text: str) -> list[str]:
    found = []
    for lane, words in LANE_ALIASES.items():
        if any(re.search(rf'\b{re.escape(w)}\b', text) for w in words):
            found.append(lane)
    return found


def parse_rule_intent(transcript: str, state: dict | None = None) -> dict:
    """Fast deterministic musical intent parser — always works offline with 0 ms latency."""
    raw = (transcript or '').strip()
    t = raw.lower()
    actions: list[dict] = []
    summary_parts: list[str] = []
    quantize = 'next_bar'

    # 1. Genre preset switch
    genre_map = [
        ('disco', 'disco', 'Switched to Disco (122 BPM · Fm)'),
        ('afro', 'afrohouse', 'Switched to Afrohouse (120 BPM · Dm)'),
        ('organic', 'organic_house', 'Switched to Organic House (118 BPM · Cm)'),
        ('techno', 'techno', 'Switched to Late-Night Techno (128 BPM · Am)'),
        ('deep house', 'deep_house', 'Switched to Deep House (123 BPM · Am)'),
    ]
    for kw, gid, msg in genre_map:
        if kw in t and any(w in t for w in ('switch', 'start', 'play', 'mode', 'groove', 'vibe', 'preset', 'make it', 'change to')):
            actions.append({'action': 'set_genre', 'genre': gid})
            summary_parts.append(msg)
            break

    # 2. Explicit BPM
    m_bpm = re.search(r'\b(9[0-9]|1[0-5][0-9])\s*bpm\b', t)
    if m_bpm:
        bpm = max(85, min(155, int(m_bpm.group(1))))
        actions.append({'action': 'set_bpm', 'bpm': bpm})
        summary_parts.append(f'Tempo → {bpm} BPM')
    elif 'faster' in t or 'speed up' in t:
        cur = int((state or {}).get('bpm', 123))
        bpm = min(150, cur + 4)
        actions.append({'action': 'set_bpm', 'bpm': bpm})
        summary_parts.append(f'Tempo → {bpm} BPM')
    elif 'slower' in t or 'slow down' in t:
        cur = int((state or {}).get('bpm', 123))
        bpm = max(90, cur - 4)
        actions.append({'action': 'set_bpm', 'bpm': bpm})
        summary_parts.append(f'Tempo → {bpm} BPM')

    # 3. Key switch
    key_patterns = [
        (r'\ba\s*minor\b|\bam\b', 'Am'),
        (r'\bf\s*minor\b|\bfm\b', 'Fm'),
        (r'\bd\s*minor\b|\bdm\b', 'Dm'),
        (r'\bc\s*minor\b|\bcm\b', 'Cm'),
    ]
    for pat, k in key_patterns:
        if re.search(pat, t):
            actions.append({'action': 'set_key', 'key': k})
            summary_parts.append(f'Key → {k}')
            break

    # 4. Macro cues: Drop / Breakdown
    if any(w in t for w in ('breakdown', 'break down', 'strip it back', 'strip back')):
        bars = 4
        m_bars = re.search(r'(\d+)\s*bar', t)
        if m_bars:
            bars = max(1, min(16, int(m_bars.group(1))))
        actions.append({'action': 'breakdown', 'bars': bars})
        summary_parts.append(f'{bars}-bar breakdown queued')
    elif any(w in t for w in ('drop it', 'hit the drop', 'bring everything', 'full beat', 'slam it', 'all in')):
        actions.append({'action': 'drop'})
        summary_parts.append('Full club drop on Beat 1')

    # 5. Lane add / mute / solo / pattern
    lanes = _find_lanes(t)
    is_mute = any(w in t for w in ('mute', 'cut', 'remove', 'kill', 'drop the', 'take out', 'stop the', 'no '))
    is_solo = 'solo' in t or 'only ' in t or 'except ' in t
    is_add = any(w in t for w in ('bring in', 'add', 'enable', 'unmute', 'turn on', 'swap', 'switch', 'funky', 'warm', 'rolling', 'more '))

    if lanes:
        if is_solo:
            actions.append({'action': 'solo_lanes', 'lanes': lanes})
            summary_parts.append(f"Solo {', '.join(lanes)}")
        else:
            for lane in lanes:
                pat_idx = None
                for hint, idx in PATTERN_HINTS.get(lane, {}).items():
                    if hint in t:
                        pat_idx = idx
                        break
                if is_mute and not ('bring in' in t or 'add' in t):
                    actions.append({'action': 'set_lane', 'lane': lane, 'active': False})
                    summary_parts.append(f'Muted {lane}')
                else:
                    act: dict = {'action': 'set_lane', 'lane': lane, 'active': True}
                    if pat_idx is not None:
                        act['pattern'] = pat_idx
                    timbre = None
                    if lane in ('arp', 'chords'):
                        for tb, kws in TIMBRE_HINTS.items():
                            if any(k in t for k in kws):
                                timbre = tb
                                break
                        if timbre:
                            act['timbre'] = timbre
                    actions.append(act)
                    detail = f' ({timbre})' if timbre else (f' (pat {pat_idx + 1})' if pat_idx is not None else '')
                    summary_parts.append(f'Active {lane}{detail}')

    # 6. Master filter & reverb
    if any(w in t for w in ('open the filter', 'open filter', 'brighter', 'bright', 'sweep up')):
        actions.append({'action': 'set_filter', 'cutoff': 16000})
        summary_parts.append('Filter open (16 kHz)')
        quantize = 'immediate'
    elif any(w in t for w in ('close the filter', 'underwater', 'muffled', 'darker', 'dark', 'low pass', 'lowpass', 'sweep down')):
        actions.append({'action': 'set_filter', 'cutoff': 680})
        summary_parts.append('Filter closed (680 Hz)')
        quantize = 'immediate'
    if any(w in t for w in ('more reverb', 'add reverb', 'space', 'wash', 'wet', 'echo', 'delay')):
        actions.append({'action': 'set_reverb', 'wet': 0.65})
        summary_parts.append('Reverb space → 65%')
        quantize = 'immediate'
    elif any(w in t for w in ('dry', 'less reverb', 'no reverb', 'tight')):
        actions.append({'action': 'set_reverb', 'wet': 0.14})
        summary_parts.append('Mix dry (14% reverb)')
        quantize = 'immediate'

    # 7. Visual world switch
    if 'disco mirror' in t or 'neon' in t or ('disco' in t and 'visual' in t):
        actions.append({'action': 'set_world', 'world': 'disco'})
        summary_parts.append('Visual world → Disco Mirror')
    elif 'minimal' in t or 'wireframe' in t:
        actions.append({'action': 'set_world', 'world': 'minimal'})
        summary_parts.append('Visual world → Minimal Studio')
    elif 'obsidian' in t or 'brass' in t:
        actions.append({'action': 'set_world', 'world': 'obsidian'})
        summary_parts.append('Visual world → Obsidian Brass')

    # 8. Transport
    if re.search(r'\b(stop|pause)\b', t) and not lanes:
        actions.append({'action': 'transport', 'playing': False})
        summary_parts.append('Transport stopped')
        quantize = 'immediate'
    elif re.search(r'\b(start|play)\b', t) and not actions:
        actions.append({'action': 'transport', 'playing': True})
        summary_parts.append('Transport playing')
        quantize = 'immediate'

    return {
        'event': 'voice.prompt',
        'ts': round(time.time(), 2),
        'transcript': raw,
        'quantize': quantize,
        'actions': actions,
        'summary': ' · '.join(summary_parts) if summary_parts else 'Parsed cue (no parameter change)',
        'engine': 'rules',
    }


CREATIVE_WORDS = (
    'variation', 'vary', 'different', 'custom', 'compose', 'write', 'invent', 'weird',
    'jazzy', 'emotional', 'bouncy', 'syncopated', 'groovy', 'complex', 'ghost', 'triplet',
    'descending', 'ascending', 'arpeggiated', 'wild', 'minimalist', 'garage', 'ukg',
    'switch it up', 'change it up', 'new melody', 'new pattern', 'new groove',
)


def _wants_custom_composition(text: str) -> bool:
    t = (text or '').lower()
    return any(w in t for w in CREATIVE_WORDS)


def _sanitize_custom_action(act: dict) -> dict | None:
    if not isinstance(act, dict) or not act.get('action'):
        return None
    if act['action'] == 'set_lane':
        if act.get('lane') not in VALID_LANES:
            return None
        clean: dict = {'action': 'set_lane', 'lane': act['lane']}
        if isinstance(act.get('active'), bool):
            clean['active'] = act['active']
        if isinstance(act.get('pattern'), int):
            clean['pattern'] = max(0, min(5, act['pattern']))
        if isinstance(act.get('timbre'), str) and act['timbre'] in ('synth', 'flamenco', 'oud', 'piano', 'rhodes', 'strings', 'brass'):
            clean['timbre'] = act['timbre']
        steps = act.get('steps')
        if isinstance(steps, list) and len(steps) == 16:
            clean['steps'] = [max(0, min(3, int(x))) for x in steps]
        notes = act.get('notes')
        if isinstance(notes, list) and len(notes) == 16:
            clean['notes'] = [max(-12, min(24, int(x))) for x in notes]
        if isinstance(act.get('label'), str) and act['label'].strip():
            clean['label'] = act['label'].strip()[:28]
        return clean
    return act


def compile_composer_intent(transcript: str, state: dict | None = None) -> dict:
    """Parse voice/text cue with fast local rules, or surgical DeepSeek custom-pattern composer."""
    raw = (transcript or '').strip()
    parsed = parse_rule_intent(raw, state)
    wants_creative = _wants_custom_composition(raw)

    if parsed['actions'] and not wants_creative:
        return parsed

    api_key = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    if not api_key or not raw:
        if wants_creative and not parsed['actions']:
            lanes = _find_lanes(raw.lower()) or ['bass']
            return {
                'event': 'voice.prompt',
                'ts': round(time.time(), 2),
                'transcript': raw,
                'quantize': 'next_bar',
                'actions': [{'action': 'mutate_lane', 'lane': l} for l in lanes],
                'summary': f"Generated fresh variation on {', '.join(lanes)}",
                'engine': 'rules',
            }
        return parsed

    sys_prompt = (
        'You are a surgical, musical electronic composer controlling a 6-lane 16-step sequencer.\n'
        'STRICT RULES:\n'
        '1. ONLY modify the exact lane(s) or parameter(s) the user explicitly asked for. '
        'NEVER turn on or alter unrequested lanes (e.g. if user says "add a bassline", ONLY touch "bass", NEVER touch chords/arp/drums/perc). '
        'NEVER emit set_genre unless the user explicitly asks to switch genres.\n'
        '2. To avoid generic canned loops, compose a genuinely musical, syncopated 16-step pattern using "steps" (16 ints: 0=rest, 1=hit, 2=accent/kick, 3=kick+clap) '
        'and "notes" (16 semitone offsets from the key root, e.g. minor scale [0,2,3,5,7,8,10,12,15] or Phrygian flamenco [0,1,4,5,7,8,10,12]) plus a short "label".\n'
        'Return ONLY valid JSON: {"quantize":"next_bar"|"immediate","summary":"short string","actions":[...]}.\n'
        'Allowed actions:\n'
        '- {"action":"set_lane","lane":"drums"|"bass"|"chords"|"arp"|"perc"|"fx","active":true|false,"timbre":"synth"|"flamenco"|"oud"|"piano"|"rhodes"|"strings"|"brass","label":"Syncopated Sub","steps":[16 ints],"notes":[16 ints]}\n'
        '- {"action":"set_genre","genre":"deep_house"|"disco"|"afrohouse"|"organic_house"|"techno"}\n'
        '- {"action":"set_bpm","bpm":85..155}\n'
        '- {"action":"set_key","key":"Am"|"Fm"|"Dm"|"Cm"}\n'
        '- {"action":"solo_lanes","lanes":[...]}\n'
        '- {"action":"breakdown","bars":2..8}\n'
        '- {"action":"drop"}\n'
        '- {"action":"set_filter","cutoff":250..18000}\n'
        '- {"action":"set_reverb","wet":0.0..0.85}\n'
        '- {"action":"set_world","world":"obsidian"|"disco"|"minimal"}'
    )
    payload = {
        'model': os.environ.get('DEEPSEEK_MODEL', 'deepseek-chat'),
        'temperature': 0.55 if wants_creative else 0.15,
        'max_tokens': 420,
        'response_format': {'type': 'json_object'},
        'messages': [
            {'role': 'system', 'content': sys_prompt},
            {'role': 'user', 'content': f'Current state: {json.dumps(state or {})}\nCommand: {raw}'},
        ],
    }
    try:
        req = urllib.request.Request(
            'https://api.deepseek.com/chat/completions',
            data=json.dumps(payload).encode('utf-8'),
            headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        content = data['choices'][0]['message']['content']
        llm = json.loads(content)
        raw_acts = llm.get('actions')
        if isinstance(raw_acts, list) and raw_acts:
            acts = [a for a in (_sanitize_custom_action(x) for x in raw_acts[:6]) if a]
            if acts:
                return {
                    'event': 'voice.prompt',
                    'ts': round(time.time(), 2),
                    'transcript': raw,
                    'quantize': llm.get('quantize', 'next_bar'),
                    'actions': acts,
                    'summary': str(llm.get('summary') or 'AI conductor cue queued')[:140],
                    'engine': 'deepseek',
                }
    except Exception:
        pass
    return parsed
