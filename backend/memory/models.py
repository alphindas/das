"""The memory search model:  python -m backend.memory.models

intfloat/multilingual-e5-small (MIT licence), the int8 ONNX file: about 118 MB plus a 17 MB
tokenizer. Chosen over the full-precision file (470 MB, about 790 MB of RAM against 440 MB) after
measuring both: see docs/DECISIONS.md. The "avx512_vnni" in its name is what it was tuned for;
it also runs on a CPU without AVX-512.

Downloaded once into backend/models/ (not committed), from one fixed commit, and each file's
SHA-256 is checked. After that, memory search needs no internet.
"""

from backend import config
from backend.audio.local_models import download

FOLDER = config.MODELS_DIR / "multilingual-e5-small"
MODEL_FILE = "onnx/model_qint8_avx512_vnni.onnx"

_BASE = ("https://huggingface.co/intfloat/multilingual-e5-small/resolve/"
         "614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx/")

# (where it goes, where it comes from, SHA-256)
FILES = [
    (FOLDER / "config.json", _BASE + "config.json",
     "bbb7c1333fc4b3e27fbc9cd5d2070aabcc1d4dfb99917c3633e772f97545a6b6"),
    (FOLDER / "special_tokens_map.json", _BASE + "special_tokens_map.json",
     "d05497f1da52c5e09554c0cd874037a083e1dc1b9cfd48034d1c717f1afc07a7"),
    (FOLDER / "tokenizer_config.json", _BASE + "tokenizer_config.json",
     "a1d6bc8734a6f635dc158508bef000f8e2e5a759c7d92f984b2c86e5ff53425b"),
    (FOLDER / "tokenizer.json", _BASE + "tokenizer.json",
     "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
    (FOLDER / MODEL_FILE, _BASE + "model_qint8_avx512_vnni.onnx",
     "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88"),
]


def is_installed():
    return all(path.exists() for path, _, _ in FILES)


def download_all():
    for path, url, sha256 in FILES:
        if not path.exists():
            print(f"[DAS] Downloading {path.name} ...", flush=True)
            download(url, path, sha256)
    print("[DAS] The memory search model is ready.")


if __name__ == "__main__":
    download_all()
