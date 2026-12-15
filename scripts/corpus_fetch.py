"""Restore missing public PDFs from a frozen corpus manifest; never replace changed files."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def fetch(corpus):
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    for document in manifest["documents"]:
        destination = (corpus / document["path"]).resolve()
        if not destination.is_relative_to(corpus.resolve()):
            raise ValueError("Document path escapes corpus")
        expected = document["sha256"]
        if destination.exists():
            if hashlib.sha256(destination.read_bytes()).hexdigest() != expected:
                raise ValueError("Existing PDF changed: " + document["id"])
            print(document["id"], "verified")
            continue
        url = urlsplit(document["url"])
        if url.scheme != "https" or url.hostname not in {"www.vsrf.ru", "vsrf.ru"}:
            raise ValueError("This corpus downloader permits official HTTPS sources only")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
            temporary = Path(directory) / "download.pdf"
            subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                            "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "15",
                            "--max-time", "60", "--max-filesize", "20000000", "-A", "Mozilla/5.0",
                            "--output", str(temporary), document["url"]], check=True)
            data = temporary.read_bytes()
            if not data.startswith(b"%PDF") or hashlib.sha256(data).hexdigest() != expected:
                raise ValueError("Published bytes differ from frozen PDF: " + document["id"])
            temporary.replace(destination)
        print(document["id"], "downloaded and verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    fetch(parser.parse_args().corpus)
