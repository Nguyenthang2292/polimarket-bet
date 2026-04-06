from __future__ import annotations


def parse_key_string(key_string: str) -> list[str]:
    return [item.strip() for item in str(key_string or "").split(",") if item.strip()]


def mask_key(key: str) -> str:
    token = str(key or "").strip()
    if len(token) <= 8:
        return token
    return f"{token[:4]}...{token[-4:]}"


class KeyPool:
    def __init__(self, keys: list[str]) -> None:
        unique: list[str] = []
        for key in keys:
            item = key.strip()
            if not item or item in unique:
                continue
            unique.append(item)
        if not unique:
            raise ValueError("KeyPool requires at least one key")
        self._keys = tuple(unique)

    def keys(self) -> tuple[str, ...]:
        return self._keys

    def __len__(self) -> int:
        return len(self._keys)
