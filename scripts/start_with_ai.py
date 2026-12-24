"""Prompt for DeepSeek credentials (SDU primary -> official fallback) and launch LabGuard."""

import getpass
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from labguard.ai_provider import ProviderError, completion_url
from labguard.deepseek_vision import (
    OFFICIAL_DEFAULT_MODEL,
    OFFICIAL_DEFAULT_URL,
    SDU_DEFAULT_MODEL,
    SDU_DEFAULT_URL,
)


def main() -> int:
    sdu_url = input(f"Primary SDU API address [{SDU_DEFAULT_URL}]: ").strip() or SDU_DEFAULT_URL
    try:
        sdu_url = completion_url(sdu_url)
    except ProviderError:
        print("Invalid SDU API address. Enter an HTTPS Chat Completions address.")
        return 1
    sdu_model = input(f"Primary SDU model [{SDU_DEFAULT_MODEL}]: ").strip() or SDU_DEFAULT_MODEL
    sdu_key = getpass.getpass("Primary SDU API key (hidden, Enter to skip): ").strip()

    official_url = (
        input(f"Fallback official API address [{OFFICIAL_DEFAULT_URL}]: ").strip()
        or OFFICIAL_DEFAULT_URL
    )
    try:
        official_url = completion_url(official_url)
    except ProviderError:
        print("Invalid official API address. Enter an HTTPS Chat Completions address.")
        return 1
    official_model = (
        input(f"Fallback official model [{OFFICIAL_DEFAULT_MODEL}]: ").strip()
        or OFFICIAL_DEFAULT_MODEL
    )
    official_key = getpass.getpass("Fallback official API key (hidden, Enter to skip): ").strip()

    if not sdu_key and not official_key:
        print("At least one API key (SDU or official) is required for DeepSeek vision.")
        return 1

    env = dict(
        os.environ,
        LABGUARD_VISION_BACKEND="deepseek",
        DEEPSEEK_VISION_PROVIDERS="sdu,official",
        DEEPSEEK_SDU_API_URL=sdu_url,
        DEEPSEEK_SDU_MODEL=sdu_model,
        DEEPSEEK_SDU_API_KEY=sdu_key,
        DEEPSEEK_OFFICIAL_API_URL=official_url,
        DEEPSEEK_OFFICIAL_MODEL=official_model,
        DEEPSEEK_OFFICIAL_API_KEY=official_key,
    )
    return subprocess.call(
        [env.get("COMSPEC", "cmd.exe"), "/d", "/c", "02_start_demo.cmd"], cwd=ROOT, env=env,
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit(1)
