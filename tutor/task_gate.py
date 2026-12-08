"""全局任务闸门：同一时间只允许**一类**任务在跑。

用户要求：**禁止两个一起用** —— 不能又跑问答服务又跑归档。

三类任务：
    chat     问答（主功能）。跨平台仍可并发（项目特性），但与其它类互斥。
    archive  归档（一个 session 一个 session 抓，导出 JSONL）
    inspect  登录检测 / Cookie 面板等同步浏览器操作

设计要点：
- **不等待，直接明确报错**。不排队、不静默降级——闸门拒绝时给出原因。
  （等待会引入跨事件循环的同步原语问题，且用户明确要"禁止同时"而非"排队"）
- 纯属性 + GIL 保护，无锁无等待 → 不会死锁。
- 闸门管的是**任务类别**，不是浏览器进程。浏览器进程层面另有一道约束：
  同一个 profile 目录同时只能有一个 Chrome（见 tutor/hub.py / browser.py 的注释）。
"""

from __future__ import annotations


class TaskGateError(RuntimeError):
    """闸门拒绝：当前有别的任务在跑。"""


class TaskGate:
    def __init__(self) -> None:
        self._chat_active = 0
        self._archive_job = ""
        self._inspect_count = 0

    # -- 状态 ------------------------------------------------------------

    @property
    def chat_active(self) -> int:
        return self._chat_active

    @property
    def archive_job(self) -> str:
        return self._archive_job

    @property
    def inspect_active(self) -> bool:
        return self._inspect_count > 0

    def status(self) -> dict:
        if self._archive_job:
            busy = "archive"
        elif self._inspect_count:
            busy = "inspect"
        elif self._chat_active:
            busy = "chat"
        else:
            busy = "idle"
        return {"busy": busy, "chat_active": self._chat_active,
                "archive_job": self._archive_job, "inspect_active": self._inspect_count > 0}

    def _reject(self, want: str) -> None:
        st = self.status()
        if st["busy"] == "archive":
            raise TaskGateError(
                f"归档任务进行中（job={self._archive_job}），{want}暂不可用。"
                f"请等归档结束，或先停止归档。")
        if st["busy"] == "inspect":
            raise TaskGateError(f"登录检测/Cookie 操作进行中，{want}暂不可用。")
        if st["busy"] == "chat":
            raise TaskGateError(
                f"当前有 {self._chat_active} 个问答进行中，{want}暂不可用。"
                f"请等问答结束后再试。")

    # -- chat ------------------------------------------------------------

    def acquire_chat(self) -> None:
        # 问答之间**可以**并发（跨平台并发是项目特性），只排斥其它类别
        if self._archive_job or self._inspect_count:
            self._reject("问答")
        self._chat_active += 1

    def release_chat(self) -> None:
        if self._chat_active > 0:
            self._chat_active -= 1

    # -- archive ---------------------------------------------------------

    def acquire_archive(self, job_id: str) -> None:
        self._reject("归档")
        self._archive_job = job_id

    def release_archive(self) -> None:
        self._archive_job = ""

    # -- inspect ---------------------------------------------------------

    def acquire_inspect(self) -> None:
        # 计数而非布尔：允许嵌套（cookies 内部函数互调不会自锁）
        if self._archive_job or self._chat_active:
            self._reject("登录检测/Cookie 操作")
        self._inspect_count += 1

    def release_inspect(self) -> None:
        if self._inspect_count > 0:
            self._inspect_count -= 1


#: 全局闸门（单例）
gate = TaskGate()
