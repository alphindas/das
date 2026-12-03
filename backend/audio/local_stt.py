"""Offline speech-to-text: faster-whisper "small" on the CPU. ENGLISH ONLY.

The model can recognise which language it hears, and that is used for one thing: if the
audio is probably not English (for example Malayalam), DAS says it cannot understand it
instead of writing down a guess.
"""

import importlib.util
import threading
from datetime import datetime

import numpy as np
import soundfile as sf

from backend import config
from backend.audio.local_models import WHISPER_DIR

MIN_ENGLISH = 0.3          # detected another language AND English below this: not English
MIN_ENGLISH_ANSWER = 0.8   # a spoken yes/no can approve an action, so it must be CLEARLY English
MIN_LOGPROB = -1.0         # lower than this on average: the words are guesses
MAX_NO_SPEECH = 0.6
MAX_REPETITION = 2.4       # compression ratio: higher means the same words over and over
KEEP_RECORDINGS = 5        # DAS_STT_DEBUG=1: how many refused recordings are kept

_model = None
_lock = threading.Lock()


class OfflineEnglishOnly(Exception):
    """The audio could not be understood offline (not English, or garbled)."""


def is_installed():
    return (WHISPER_DIR / "model.bin").exists() and importlib.util.find_spec("faster_whisper") is not None


def _load():
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel
            print("[DAS] Loading the offline speech model...")
            _model = WhisperModel(str(WHISPER_DIR), device="cpu", compute_type="int8")
        return _model


def transcribe(audio, short_answer=False):
    """16 kHz int16 audio -> English text. Raises OfflineEnglishOnly rather than guess.

    short_answer: a spoken yes/no. Forced to write English, Whisper invents words for short
    foreign audio (a Malayalam "venda" came out as "Bye now."), and it could invent "Okay".
    So an answer counts only if the audio is clearly English; refusing is safe, because
    "unclear" never approves anything and the buttons still work.

    Every call prints one line of numbers (never the words), so a refusal can be explained."""
    english, malayalam, language, result = _recognise(audio)
    facts = f"{_sound(audio)}, language {language} (en {english:.2f}, ml {malayalam:.2f})"
    if short_answer:
        foreign = language != "en" or english < MIN_ENGLISH_ANSWER
    else:
        foreign = language == "ml" or (language != "en" and english < MIN_ENGLISH)
    if foreign:
        _refuse("not English", facts, audio)
    text, avg_logprob, no_speech, repetition = result()
    facts += (f", no_speech {no_speech:.2f}, logprob {avg_logprob:.2f}, repetition {repetition:.1f}, "
              f"{len(text)} characters")
    # Silence and noise come out as words such as "you", with a high no_speech: that check is
    # what stops them, so it is kept even though a real voice in noise can trip it too.
    if not text:
        _refuse("no words", facts, audio)
    if no_speech > MAX_NO_SPEECH:
        _refuse("sounds like no speech", facts, audio)
    if avg_logprob < MIN_LOGPROB or repetition > MAX_REPETITION:
        _refuse("garbled", facts, audio)
    print(f"[DAS] Offline STT: {facts} -> accepted")
    return text


def _sound(audio):
    """Length and loudness: the loud parts (the voice) against the quiet parts (the room),
    in dB below full scale. A small gap between them means the voice is buried in noise."""
    samples = np.asarray(audio, dtype=np.float32).reshape(-1) / 32768.0
    seconds = len(samples) / config.SAMPLE_RATE
    block = config.SAMPLE_RATE // 10
    blocks = samples[:len(samples) // block * block].reshape(-1, block)
    if not len(blocks):
        return f"{seconds:.1f} s of audio"
    level = 20 * np.log10(np.sqrt((blocks ** 2).mean(axis=1)) + 1e-6)
    return (f"{seconds:.1f} s of audio, loud {np.percentile(level, 95):.0f} dB, "
            f"quiet {np.percentile(level, 10):.0f} dB")


def _refuse(why, facts, audio):
    print(f"[DAS] Offline STT: {facts} -> refused ({why})")
    if config.STT_DEBUG:
        _keep(audio)
    raise OfflineEnglishOnly(why)


def _keep(audio):
    """DAS_STT_DEBUG=1 only: save a refused recording to logs/offline_stt/ so it can be
    listened to. This is your voice: off unless you ask, and only the newest few are kept."""
    folder = config.LOG_DIR / "offline_stt"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"refused-{datetime.now():%Y%m%d-%H%M%S-%f}.wav"
        sf.write(path, np.asarray(audio, dtype=np.int16), config.SAMPLE_RATE)
        for old in sorted(folder.glob("refused-*.wav"))[:-KEEP_RECORDINGS]:
            old.unlink()
        print(f"[DAS] Saved that recording to {path} (DAS_STT_DEBUG=1).")
    except (OSError, RuntimeError) as e:
        print(f"[DAS] Could not save the recording: {e}")


def _recognise(audio):
    """Run the slow part (the encoder, about 10 s on a laptop CPU) ONCE and use it twice:
    which language is this, and what are the English words. WhisperModel.transcribe() would
    run it once for each. Commands are at most 12 s, well inside Whisper's 30 s window.

    Returns (chance_english, chance_malayalam, most_likely_language, words), where words()
    gives (text, average log probability, chance of no speech, repetition)."""
    from faster_whisper.audio import pad_or_trim
    from faster_whisper.tokenizer import Tokenizer
    from faster_whisper.transcribe import get_compression_ratio

    model = _load()
    samples = np.asarray(audio, dtype=np.float32).reshape(-1) / 32768.0
    encoded = model.encode(pad_or_trim(model.feature_extractor(samples)))
    # [("<|en|>", 0.9), ...], most likely first
    chances = [(token[2:-2], chance) for token, chance in model.model.detect_language(encoded)[0]]
    table = dict(chances)

    def words():
        tokenizer = Tokenizer(model.hf_tokenizer, True, task="transcribe", language="en")
        prompt = list(tokenizer.sot_sequence) + [tokenizer.no_timestamps]
        result = model.model.generate(encoded, [prompt], beam_size=1, max_length=224,
                                      return_scores=True, return_no_speech_prob=True)[0]
        tokens = result.sequences_ids[0]
        text = tokenizer.decode(tokens).strip()
        avg_logprob = result.scores[0] * len(tokens) / (len(tokens) + 1)
        return text, avg_logprob, result.no_speech_prob, get_compression_ratio(text)

    return table.get("en", 0.0), table.get("ml", 0.0), chances[0][0], words
