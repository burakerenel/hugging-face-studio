"""Well-known publishers on Hugging Face. Their models are marked as trusted and shown with the publisher's logo."""

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from . import paths

# Account on Hugging Face -> name to show. Only accounts of the companies and institutes themselves.
TRUSTED = {
    "google": "Google", "google-bert": "Google BERT", "microsoft": "Microsoft", "facebook": "Meta",
    "FacebookAI": "Meta AI", "meta-llama": "Meta Llama", "openai": "OpenAI", "nvidia": "NVIDIA", "apple": "Apple",
    "amazon": "Amazon", "ibm-granite": "IBM", "Qwen": "Alibaba Qwen", "Wan-AI": "Alibaba Wan",
    "Tongyi-MAI": "Alibaba Tongyi", "ByteDance": "ByteDance", "tencent": "Tencent", "deepseek-ai": "DeepSeek",
    "mistralai": "Mistral", "stabilityai": "Stability AI", "black-forest-labs": "Black Forest Labs",
    "Lightricks": "Lightricks", "Salesforce": "Salesforce", "MIT": "MIT", "HuggingFaceTB": "Hugging Face",
}
_lock = threading.Lock()


def name(owner: str) -> str:
    return TRUSTED.get(owner, owner)


def trusted(owner: str) -> bool:
    return owner in TRUSTED


def _folder() -> Path:
    path = paths.home() / "logos"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logo(owner: str) -> Path | None:
    path = _folder() / f"{owner}.img"
    return path if path.is_file() and path.stat().st_size else None


def fetch(owners) -> bool:
    """Download missing logos of trusted publishers from their Hugging Face profile. True when there are new ones."""
    missing = [o for o in sorted(set(owners)) if trusted(o) and not logo(o)]
    if not missing:
        return False

    def one(owner: str) -> bool:
        try:
            with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": "hugging-face-studio"}) as web:
                page = web.get(f"https://huggingface.co/api/organizations/{owner}/overview").raise_for_status()
                picture = web.get(page.json()["avatarUrl"]).raise_for_status()
            if len(picture.content) < 3_000_000:
                (_folder() / f"{owner}.img").write_bytes(picture.content)
                return True
        except (httpx.HTTPError, KeyError, ValueError, OSError):
            pass  # the letter avatar stays
        return False

    with _lock, ThreadPoolExecutor(8) as pool:
        return any(list(pool.map(one, missing)))
