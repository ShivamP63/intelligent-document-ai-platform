"""Download the pinned embedding model files and check their SHA-256 (used at image build time).

    python -m app.embeddings.download [directory]
"""
import sys
import urllib.request
from pathlib import Path

from app.embeddings.files import MODEL_FILES, REPOSITORY, REVISION, model_dir, sha256


def download(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, expected in MODEL_FILES.items():
        target = directory / Path(name).name
        if target.exists() and sha256(target) == expected:
            continue
        url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}"
        partial = target.with_suffix(target.suffix + ".part")
        with urllib.request.urlopen(url, timeout=120) as response, open(partial, "wb") as out:
            while block := response.read(1 << 20):
                out.write(block)
        if sha256(partial) != expected:
            partial.unlink()
            sys.exit(f"{name}: SHA-256 mismatch; refusing to use it")
        partial.replace(target)
        print(f"{name}: ok")


if __name__ == "__main__":
    download(Path(sys.argv[1]) if len(sys.argv) > 1 else model_dir())
