"""The offline voice models:  python -m backend.audio.local_models

Downloads them once into backend/models/ (not committed) and checks each file's SHA-256.
They must be downloaded BEFORE they are needed: Sarvam often fails exactly when there is
no internet.

  speech to text:  faster-whisper "small" (Systran, MIT), about 485 MB
  English voice:   Piper en_US-ljspeech-medium (public domain dataset), about 64 MB
  Malayalam voice: Piper voice trained on the IMaSC corpus (thennal.net, Apache 2.0), 71 MB
"""

import hashlib
import os
import tarfile

import requests

from backend import config

WHISPER_DIR = config.MODELS_DIR / "faster-whisper-small"
PIPER_DIR = config.MODELS_DIR / "piper"
EN_VOICE = PIPER_DIR / "en_US-ljspeech-medium.onnx"
ML_VOICE = PIPER_DIR / "ml-multi-low.onnx"

_WHISPER = ("https://huggingface.co/Systran/faster-whisper-small/resolve/"
            "536b0662742c02347bc0e980a01041f333bce120/")
_LJSPEECH = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/ljspeech/medium/"

# (where it goes, where it comes from, SHA-256)
FILES = [
    (WHISPER_DIR / "config.json", _WHISPER + "config.json",
     "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
    (WHISPER_DIR / "tokenizer.json", _WHISPER + "tokenizer.json",
     "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
    (WHISPER_DIR / "vocabulary.txt", _WHISPER + "vocabulary.txt",
     "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
    (WHISPER_DIR / "model.bin", _WHISPER + "model.bin",
     "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
    (EN_VOICE, _LJSPEECH + "en_US-ljspeech-medium.onnx",
     "6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22"),
    (EN_VOICE.with_name(EN_VOICE.name + ".json"), _LJSPEECH + "en_US-ljspeech-medium.onnx.json",
     "141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860"),
]
ML_ARCHIVE_URL = "https://thennal.net/assets/models/ml-multi-low.tar.gz"
ML_ARCHIVE_SHA256 = "37bd39dc5016c41cc26a49b0242a889e72b4b58038c3b4d27b6684b8845166c7"
ML_MEMBERS = ("ml-multi-low.onnx", "ml-multi-low.onnx.json")     # the only files we take out


def download(url, path, sha256):
    """Download to a temporary file, check it, and only then give it its real name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".part")
    digest = hashlib.sha256()
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(temp, "wb") as f:
            for block in r.iter_content(1 << 20):
                digest.update(block)
                f.write(block)
    if digest.hexdigest() != sha256:
        temp.unlink()
        raise RuntimeError(f"{path.name} does not match the expected file; nothing was installed.")
    os.replace(temp, path)


def extract_voice(archive, folder):
    """Take exactly the two expected files out of the archive, by name. Nothing else is
    written, so a path inside the archive cannot put files anywhere else."""
    with tarfile.open(archive, "r:gz") as tar:
        for name in ML_MEMBERS:
            member = tar.getmember(name)
            if not member.isfile():
                raise RuntimeError(f"{name} in the archive is not a normal file.")
            (folder / name).write_bytes(tar.extractfile(member).read())


def download_all():
    for path, url, sha256 in FILES:
        if not path.exists():
            print(f"[DAS] Downloading {path.name} ...", flush=True)
            download(url, path, sha256)
    if not (ML_VOICE.exists() and ML_VOICE.with_name(ML_VOICE.name + ".json").exists()):
        print("[DAS] Downloading the Malayalam voice ...", flush=True)
        archive = PIPER_DIR / "ml-multi-low.tar.gz"
        download(ML_ARCHIVE_URL, archive, ML_ARCHIVE_SHA256)
        extract_voice(archive, PIPER_DIR)
        archive.unlink()
    print("[DAS] The offline voice is ready.")


if __name__ == "__main__":
    download_all()
