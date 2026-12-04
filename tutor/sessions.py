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
        platform: str = "", name: str = "", *, count: bool = True,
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
                "calls": prev.get("calls", 0) + (1 if count else 0),  # 仅真实调用计数
                "name": name or prev.get("name", ""),
            }
            self._save()
            return dict(self._m[k], key=k)

    def unbind_consumer(self, consumer: str) -> int:
        """解绑一个 token：删掉它所有会话槽（平台绑定是 token 级的）。"""
        with self._lock:
            keys = [k for k, v in self._m.items() if v.get("consumer") == consumer]
            for k in keys:
                del self._m[k]
            if keys:
                self._save()
            return len(keys)

    def clear(self) -> int:
        with self._lock:
            n = len(self._m)
            self._m.clear()
            self._save()
            return n

    def size(self) -> int:
        with self._lock:
            return len(self._m)

    def consumers(self) -> set[str]:
        """现存绑定的 token 集合（孤儿 history 清理用）。"""
        with self._lock:
            return {v.get("consumer") for v in self._m.values()}

    # ---- 平台绑定（一次握手绑死）----
    def reserve(self, consumer: str, session: str, platform: str) -> None:
        """握手时预留：把平台写到这个会话槽（会话内容稍后填充）。

        platform 更新（重绑时统一新平台），但已有会话（cid/url/calls）不动——
        只在还没会话时才初始化空条目。
        """
        with self._lock:
            k = _key(consumer, session)
            if k not in self._m:
                self._m[k] = {
                    "consumer": consumer,
                    "session": session,
                    "platform": platform,
                    "cid": "",
                    "url": "",
                    "created_at": time.time(),
                    "last_used": time.time(),
                    "calls": 0,
                    "name": "",
                }
            else:
                self._m[k]["platform"] = platform
            self._save()

    def platform_of(self, consumer: str) -> str | None:
        """按 token 找绑定平台（纯靠 token，不管底下是什么）。"""
        with self._lock:
            for v in self._m.values():
                if v.get("consumer") == consumer and v.get("platform"):
                    return v["platform"]
        return None

    def reserve_platform(
        self, consumer: str, platform: str,
        sessions: tuple[str, ...] = ("search", "research"),
    ) -> None:
        """握手时给每个服务槽都预留同一个平台（搜索/研究各开各的会话）。"""
        for s in sessions:
            self.reserve(consumer, s, platform)

    def touch(self, consumer: str, session: str) -> None:
        with self._lock:
            k = _key(consumer, session)
            if k in self._m:
                self._m[k]["last_used"] = time.time()
                self._save()


# 全局池
pool = SessionPool()
