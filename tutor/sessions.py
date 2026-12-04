"""持久化会话池：consumer+会话槽 → 会话（cid + 真实 URL），落盘。

「强绑定 session + 持久化」：不像 SessionAffinity（内存、TTL 自动回收、不可查），
本池把会话映射落到 data/sessions.json，重启/换进程后仍在，且可列/绑/解绑/清空。

键的第二维是**会话槽**（不是平台）：一个 token 绑一个平台，
但搜索/研究各自开各自的会话（平台会话的模式不能切，所以不能共用），
所以按槽分。实际平台存在条目里。

条目：
    {key: {consumer, session, platform, cid, url, last_used, name}}
    - cid : 会话 id（从 URL 提取）
    - url : 会话真实 URL（续接直接 goto，不靠模板反推）
    - name: 可选会话名（管理面板可见）
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from tutor.config import DATA_DIR

SESSIONS_FILE = DATA_DIR / "sessions.json"


def _key(consumer: str, session: str) -> str:
    return f"{consumer}\x1f{session}"


class SessionPool:
    """持久化会话池（落盘，线程安全）。"""

    def __init__(self, path: Path = SESSIONS_FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._m: dict[str, dict] = self._load()

    def _load(self) -> dict[str, dict]:
        try:
            m = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - 无文件/损坏 → 空池
            return {}
        # 兼容旧格式（键是 consumer+platform）：缺 session 字段时从键里取第二维填上
        for k, v in m.items():
            if not v.get("session"):
                v["session"] = k.split("\x1f", 1)[1] if "\x1f" in k else ""
                if not v.get("platform"):
                    v["platform"] = v["session"]
        return m

    def _save(self) -> None:
        try:
            self._path.write_text(
                json.dumps(self._m, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:  # noqa: BLE001 - 写失败不阻塞（内存仍可用）
            pass

    # ---- 查询 ----
    def get(self, consumer: str, session: str) -> dict | None:
        with self._lock:
            return self._m.get(_key(consumer, session))

    def list(self) -> list[dict]:
        with self._lock:
            out = []
            for k, v in self._m.items():
                item = dict(v)
                item["key"] = k
                out.append(item)
            return sorted(out, key=lambda x: x.get("last_used", 0), reverse=True)

    # ---- 写 ----
    def bind(
        self, consumer: str, session: str, cid: str, url: str = "",
        platform: str = "", name: str = "",
    ) -> dict:
        with self._lock:
            k = _key(consumer, session)
            prev = self._m.get(k, {})
            self._m[k] = {
                "consumer": consumer,
                "session": session,
                "platform": platform or prev.get("platform", ""),
                "cid": cid,
                "url": url,
                "created_at": prev.get("created_at") or time.time(),
                "last_used": time.time(),
                "calls": prev.get("calls", 0) + 1,  # 每次成功调用+1
                "name": name or prev.get("name", ""),
            }
            self._save()
            return dict(self._m[k], key=k)

    def unbind(self, consumer: str, session: str) -> bool:
        with self._lock:
            k = _key(consumer, session)
            removed = self._m.pop(k, None)
            if removed is not None:
                self._save()
            return removed is not None

    def clear(self) -> int:
        with self._lock:
            n = len(self._m)
            self._m.clear()
            self._save()
            return n

    # ---- 刷新 last_used（命中续接时）----
    def touch(self, consumer: str, session: str) -> None:
        with self._lock:
            k = _key(consumer, session)
            if k in self._m:
                self._m[k]["last_used"] = time.time()
                self._save()


# 全局池
pool = SessionPool()
