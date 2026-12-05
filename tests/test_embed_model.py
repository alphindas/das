"""The real memory search model, on this PC (no network). It takes about 800 MB of memory, so
it only runs when asked:   set DAS_MODEL_TESTS=1   then   pytest tests/test_embed_model.py"""

import os

import numpy as np
import pytest

from backend.memory import embed, models

pytestmark = pytest.mark.skipif(os.getenv("DAS_MODEL_TESTS") != "1" or not models.is_installed(),
                                reason="set DAS_MODEL_TESTS=1 (and download the memory model)")


def test_a_question_finds_its_fact_across_english_and_malayalam():
    model = embed._load()                            # not embed.vector: conftest fakes that

    def vector(text):
        return np.asarray(next(iter(model.embed([text]))), dtype=np.float32)

    facts = ["My sister's name is Anu", "എന്റെ ബൈക്ക് ചുവപ്പാണ്", "I like black coffee"]
    stored = np.stack([vector(f"passage: {fact}") for fact in facts])
    for question, wanted in (("What colour is my bike?", 1), ("എന്റെ സഹോദരിയുടെ പേര് എന്താണ്?", 0)):
        scores = stored @ vector(f"query: {question}")
        assert int(scores.argmax()) == wanted and scores[wanted] >= 0.82
