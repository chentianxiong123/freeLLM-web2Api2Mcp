"""持久化会话池：consumer(token) → 绑定的上游会话，落盘。

**一个 token = 一个 (平台, 模式) = 一个上游会话**，握手时定死，终身复用。

键就是 consumer 本身（不再是 consumer+槽）：
    {consumer: {consumer, platform, model, cid, url, title, rounds,
                tokens_in, tokens_out, cached_tokens, thinking_tokens, retrieved_tokens,
                calls, created_at, last_used}}
    - platform : 握手时选定的上游平台（定死）
    - model    : 握手时选定的模式（定死；平台不支持模式时为 ""）
    - cid      : 上游会话 id（从 URL 提取）
    - url      : 上游会话真实 URL（续接直接 goto，不靠模板反推）
    - title    : 会话标题/简介（从首轮提问生成，可编辑）
    - rounds   : 对话轮数（每次成功提问 +1）
    - tokens_* : 该会话累计 token 账（**真统计数据，与会话同寿，不能乱删**）
    - calls    : 成功 bind 次数（兼容旧字段）

**为什么键只有 consumer**：模式在会话中途可能切不了（平台限制），
所以「平台+模式」是会话的一部分，跟 token 一起定死。
记账 key 也用 consumer:platform:model —— 与本池一一对应，不可能串账。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from tutor.config import DATA_DIR

SESSIONS_FILE = DATA_DIR / "sessions.json"


class SessionPool:
    """持久化会话池（落盘，线程安全）。键 = consumer(token)。"""

    def __init__(self, path: Path = SESSIONS_FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._m: dict[str, dict] = self._load()

    def _load(self) -> dict[str, dict]:
        try:
            m = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - 无文件/损坏 → 空池
            return {}
        return {str(k): dict(v) for k, v in m.items() if isinstance(v, dict)}

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._m, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
        except Exception:  # noqa: BLE001 - 写失败不阻塞（内存仍可用）
            pass

    # ---- 查询 ----
    def get(self, consumer: str) -> dict | None:
        with self._lock:
            return self._m.get(consumer)

    def binding(self, consumer: str) -> tuple[str, str]:
        """token 绑定的 (平台, 模式)；没绑返回 ("", "")。"""
        e = self.get(consumer) or {}
        return e.get("platform", ""), e.get("model", "")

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
        self, consumer: str, platform: str, model: str = "",
        cid: str = "", url: str = "", title: str = "",
        *, count: bool = True, usage: dict | None = None,
    ) -> dict:
        """写 token 的绑定 + 会话内容。

        platform/model 是握手时定死的；再次 bind 不会改它们。
        `usage` 是本轮账（tokens_in/out/cached/thinking/retrieved），
        累加进会话的累计字段（与会话同寿，长期持久化，不能乱删）。
        """
        with self._lock:
            prev = self._m.get(consumer, {})
            acc = {
                k: prev.get(k, 0) + int((usage or {}).get(k, 0))
                for k in ("tokens_in", "tokens_out", "cached_tokens",
                          "thinking_tokens", "retrieved_tokens", "rounds")
            }
            self._m[consumer] = {
                "consumer": consumer,
                "platform": platform or prev.get("platform", ""),
                "model": model if model else prev.get("model", ""),
                "cid": cid,
                "url": url,
                "title": title or prev.get("title", ""),
                "created_at": prev.get("created_at") or time.time(),
                "last_used": time.time(),
                "calls": prev.get("calls", 0) + (1 if count else 0),
                **acc,
            }
            self._save()
            return dict(self._m[consumer], key=consumer)

    def delete(self, consumer: str) -> bool:
        """删除一个会话（按 token）。

        只删会话池条目；usage.json 里的账是历史事实，**不删**
        （强迫症统计：真实消耗过就永远留着）。
        """
        with self._lock:
            if consumer in self._m:
                del self._m[consumer]
                self._save()
                return True
            return False

    def size(self) -> int:
        with self._lock:
            return len(self._m)

    def consumers(self) -> set[str]:
        """现存绑定的 token 集合（孤儿 history 清理用）。"""
        with self._lock:
            return set(self._m.keys())

    def touch(self, consumer: str) -> None:
        with self._lock:
            if consumer in self._m:
                self._m[consumer]["last_used"] = time.time()
                self._save()


# 全局池
pool = SessionPool()
