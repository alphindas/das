"""Turns a sentence into 384 numbers, so that sentences about the same thing are close, also
across English and Malayalam. Runs on this PC (CPU); nothing is sent anywhere.

The e5 models want "query: " before a question and "passage: " before a stored fact.

Loading takes a few seconds, so it happens once, in the background, at start. Until it is
ready (or if it was never downloaded) vector() returns None and search falls back to plain
word matching.
"""

import threading

import numpy as np

from backend.memory import models

DIMENSIONS = 384
_NAME = "das/multilingual-e5-small"

_lock = threading.Lock()
_model = None
_failed = False


def is_installed():
    return models.is_installed()


def _load():
    from fastembed import TextEmbedding
    from fastembed.common.model_description import ModelSource, PoolingType

    if not any(m["model"] == _NAME for m in TextEmbedding.list_supported_models()):
        # fastembed does not ship the small e5, so we describe it. The files are already here
        # (specific_model_path), so nothing is downloaded by fastembed.
        TextEmbedding.add_custom_model(
            model=_NAME, pooling=PoolingType.MEAN, normalization=True,
            sources=ModelSource(hf="intfloat/multilingual-e5-small"), dim=DIMENSIONS,
            model_file=models.MODEL_FILE)
    # 4 threads: the default (all 12 cores) was five times slower (measured with the fp32 file).
    return TextEmbedding(_NAME, specific_model_path=str(models.FOLDER), threads=4)


def load():
    """Load the model now (once). Returns True if it is usable."""
    global _model, _failed
    with _lock:
        if _model is None and not _failed and is_installed():
            try:
                _model = _load()
            except Exception as e:
                _failed = True
                print(f"[DAS] The memory search model did not load ({type(e).__name__}).")
        return _model is not None


def load_in_background(then=None, failed=None):
    """then(): called when the model is ready. failed(): called if it cannot be loaded."""
    def work():
        if not load():
            if failed:
                failed()
        elif then:
            try:
                then()
            except Exception as e:
                print(f"[DAS] Could not prepare the memories ({type(e).__name__}).")

    threading.Thread(target=work, name="memory-model", daemon=True).start()


def vector(text, kind="query", wait=True):
    """kind: "query" for a question, "passage" for a stored fact. wait=False: do not stop to
    load the model. Returns 384 numbers, or None if the model cannot be used."""
    if _model is None and not (wait and load()):
        return None
    try:
        found = next(iter(_model.embed([f"{kind}: {text}"])))
    except Exception as e:
        print(f"[DAS] Memory search failed ({type(e).__name__}).")
        return None
    return np.asarray(found, dtype=np.float32)


def vectors(texts, kind="query"):
    """Many sentences at once (job scoring). A 2-D array, or None if the model cannot be used."""
    if not texts or not load():
        return None
    try:
        return np.asarray(list(_model.embed([f"{kind}: {text}" for text in texts])), dtype=np.float32)
    except Exception as e:
        print(f"[DAS] Scoring with the model failed ({type(e).__name__}).")
        return None
