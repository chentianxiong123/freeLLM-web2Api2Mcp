"""全局任务闸门：同一时间只允许**一类**任务在跑。

用户要求：**禁止两个一起用** —— 不能又跑问答服务又跑归档，登录窗口开着也不许跑服务。

四类任务：
    chat     问答（主功能）。跨平台仍可并发（项目特性），但与其它类互斥。
    archive  归档（一个 session 一个 session 抓，导出 JSONL）
    inspect  登录检测 / Cookie 面板等同步浏览器操作
    login    登录窗口（用户手动扫码，独立进程）。与上面三类互斥。

设计要点：
- **不等待，直接明确报错**。不排队、不静默降级——闸门拒绝时给出原因。
- 纯属性 + GIL 保护，无锁无等待 → 不会死锁。
- login 是独立进程（tutor/login_worker），内存字段跨进程不可见 → 用磁盘标记
  （tutor/login_gate.login_active()：标记存在且 PID 活着）。
"""

from __future__ import annotations

from tutor.login_gate import login_active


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

    @property
    def login_active(self) -> bool:
        """登录窗口开着（查跨进程标记）。"""
        return login_active()

    def status(self) -> dict:
        if self.login_active:
            busy = "login"
        elif self._archive_job:
            busy = "archive"
        elif self._inspect_count:
            busy = "inspect"
        elif self._chat_active:
            busy = "chat"
        else:
            busy = "idle"
        return {"busy": busy, "chat_active": self._chat_active,
                "archive_job": self._archive_job, "inspect_active": self._inspect_count > 0,
                "login_active": self.login_active}

    def _reject(self, want: str, *, allow_same: bool = False) -> None:
        """若有其它类别在跑则拒。allow_same=True 时同类（如 chat）不算冲突。"""
        if self.login_active:
            raise TaskGateError(f"登录浏览器开着，禁止跑{want}。请先完成登录并关闭登录窗口。")
        st = self.status()
        if st["busy"] == "archive":
            raise TaskGateError(
                f"归档任务进行中（job={self._archive_job}），{want}暂不可用。"
                f"请等归档结束，或先停止归档。")
        if st["busy"] == "inspect" and not (allow_same and want == "登录检测/Cookie 操作"):
            raise TaskGateError(f"登录检测/Cookie 操作进行中，{want}暂不可用。")
        if st["busy"] == "chat" and not (allow_same and want == "问答"):
            raise TaskGateError(
                f"当前有 {self._chat_active} 个问答进行中，{want}暂不可用。"
                f"请等问答结束后再试。")

    # -- chat ------------------------------------------------------------

    def acquire_chat(self) -> None:
        # 问答之间**可以**并发（跨平台并发是项目特性），只排斥其它类别
        self._reject("问答", allow_same=True)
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
        self._reject("登录检测/Cookie 操作", allow_same=True)
        self._inspect_count += 1

    def release_inspect(self) -> None:
        if self._inspect_count > 0:
            self._inspect_count -= 1

    # -- login -----------------------------------------------------------
    # login 由 login_worker 子进程持有磁盘标记（LoginMarker），不经闸门内存。
    # acquire_login 不在这里：点登录前由 API 层查 hub 是否活着（见 ui_server）。

    def acquire_login(self) -> None:
        """占住 login 闸门（本进程内的登录，比如未来的同进程登录路径）。"""
        self._reject("登录")


#: 全局闸门（单例）
gate = TaskGate()
