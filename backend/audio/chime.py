"""The sounds for reminders, timers, alarms and the end of a conversation, made here with numpy
(no sound files).

Timer and alarm patterns end in about a second of silence: DAS listens for the wake word
while they play, and the gap gives your voice room.
"""

import numpy as np

from backend.audio.player import OUTPUT_RATE

VOLUME = 0.35


def _tone(frequency, seconds):
    t = np.arange(int(seconds * OUTPUT_RATE)) / OUTPUT_RATE
    wave = VOLUME * np.sin(2 * np.pi * frequency * t)
    fade = min(int(0.01 * OUTPUT_RATE), len(wave) // 2)      # no clicks
    ramp = np.linspace(0.0, 1.0, fade)
    wave[:fade] *= ramp
    wave[-fade:] *= ramp[::-1]
    return wave.astype(np.float32)


def _quiet(seconds):
    return np.zeros(int(seconds * OUTPUT_RATE), dtype=np.float32)


def pattern(kind):
    """One round of the sound: [(samples, rate)], the form Player.add takes."""
    if kind == "reminder":                  # a soft two-note chime
        parts = [_tone(660, 0.18), _tone(880, 0.35), _quiet(0.2)]
    elif kind == "goodbye":                 # two soft falling notes: DAS stopped listening
        parts = [0.6 * _tone(880, 0.12), 0.6 * _tone(587, 0.22)]
    elif kind == "timer":                   # three beeps
        parts = [_tone(1000, 0.12), _quiet(0.1)] * 3 + [_quiet(1.0)]
    else:                                   # alarm: a rising chime
        parts = [_tone(523, 0.2), _tone(659, 0.2), _tone(784, 0.2), _tone(1047, 0.4), _quiet(1.2)]
    return [(np.concatenate(parts), OUTPUT_RATE)]
