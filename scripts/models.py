"""Inspect configuration or explicitly probe a model without uploading documents."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.model_client import ModelClient, ModelError  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["validate", "list", "check"])
    parser.add_argument("--config", type=Path)
    parser.add_argument("--profile")
    args = parser.parse_args()
    try:
        config = Settings.from_model_config(args.config, args.profile)
        client = ModelClient(config)
        if args.command == "validate":
            result = {
                "profile": config.model_profile,
                "model": config.model_name,
                "provider": config.model_provider,
                "configured": client.configured,
                "response_format": config.model_response_format,
                "message": "Конфиг валиден; сетевые запросы не выполнялись.",
            }
        elif args.command == "list":
            result = {"models": client.list_models()}
        else:
            result = client.check()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("available") is False:
            raise SystemExit(1)
    except (ValueError, ModelError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
