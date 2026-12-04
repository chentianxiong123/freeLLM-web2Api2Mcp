"""握手绑定表：token → 平台。一次握手绑死，落盘持久。

设计（用户定）：
- **纯靠 token**。不管底下是什么，总之按 token 找。
- 客户端自己有上下文，会一直用它拿到的那个 token。
- 绑定落盘持久：不超时、不回收、不因空闲换、重启还在。
- 只有重新握手才换绑定（用户主动要求 agent 重新握手）；
  旧 token 的绑定**保留**（按 token 找，还在表里就能用，不突然断）。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from tutor.config import DATA_DIR

BINDINGS_FILE = DATA_DIR / "bindings.json"


class Bindings:
    """token → 平台 绑定（落盘，线程安全）。"""

    def __init__(self, path: Path = BINDINGS_FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._m: dict[str, dict] = self._load()

    def _load(self) -> dict[str, dict]:
        try:
            return json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - 无文件/损坏 → 空表
            return {}

    def _save(self) -> None:
        try:
            self._path.write_text(
                json.dumps(self._m, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:  # noqa: BLE001 - 写失败不阻塞
            pass

    # ---- 绑定 ----
    def bind(self, token: str, platform: str) -> dict:
        """握手时绑定：token → 平台（同 token 重复绑定 = 覆盖，即重新调度）。"""
        with self._lock:
            prev = self._m.get(token, {})
            entry = {
                "token": token,
                "platform": platform,
                "created_at": prev.get("created_at") or time.time(),
                "last_used": time.time(),
                "calls": prev.get("calls", 0),
            }
            self._m[token] = entry
            self._save()
            return dict(entry)

    # ---- 按 token 找 ----
    def get(self, token: str) -> str | None:
        """按 token 找绑定平台。"""
        with self._lock:
            entry = self._m.get(token)
            if not entry:
                return None
            entry["last_used"] = time.time()
            self._save()
            return entry.get("platform") or None

    def touch(self, token: str) -> None:
        with self._lock:
            entry = self._m.get(token)
            if entry:
                entry["last_used"] = time.time()
                self._save()

    def list(self) -> list[dict]:
        with self._lock:
            out = [dict(v) for v in self._m.values()]
        return sorted(out, key=lambda x: x.get("last_used", 0), reverse=True)

    # ---- 管理 ----
    def unbind(self, token: str) -> bool:
        with self._lock:
            removed = self._m.pop(token, None)
            if removed is not None:
                self._save()
            return removed is not None

    def clear(self) -> int:
        with self._lock:
            n = len(self._m)
            self._m.clear()
            self._save()
            return n

    def size(self) -> int:
        with self._lock:
            return len(self._m)


# 全局绑定表
bindings = Bindings()