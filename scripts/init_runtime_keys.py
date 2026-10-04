"""Bootstrap local service keys using standard Python, before Docker startup."""

import os
import re
import secrets
from pathlib import Path

directory = Path(__file__).resolve().parents[1] / "data/runtime/keys"
directory.mkdir(parents=True, exist_ok=True)
for name in ("privacy", "delegation"):
    path = directory / (name + ".token")
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if not re.fullmatch(r"[a-f0-9]{64}", path.read_text().strip()):
            raise ValueError("Existing service key is invalid; replace it before startup.")
        os.chmod(path, 0o600)
        continue
    with os.fdopen(descriptor, "w") as file:
        file.write(secrets.token_hex(32))
print("Local integration keys ready in data/runtime/keys (contents not displayed).")
