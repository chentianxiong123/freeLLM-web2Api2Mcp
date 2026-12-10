"""选择器驱动：用平台配置的选择器操作页面（提问 / 等回答 / 续聊 / 登录检测）。

所有选择器/行为差异都来自 Provider（配置数据），代码通用。
行为特殊平台可继承覆写（注册表在 ask 里按 key 挂载）。
"""

from __future__ import annotations

import random
import re
import threading
import time

from playwright.sync_api import Locator, Page

from core.platform import IS_MACOS

from core.config import Provider


class SelectorError(RuntimeError):
    """配了选择器但抓不到——明确报错，不静默返回空。"""


class LoginExpiredError(RuntimeError):
    """上游登录态失效——明确报错，不静默超时。"""


class SessionLostError(RuntimeError):
    """token 绑定的上游会话已失效（被用户删/过期）——明确报错，不静默 new_chat 丢上下文。"""


TYPING_MAX_LEN = 40  # 短于此逐字符输入（拟人），超过 fill（模拟粘贴）
TYPING_DELAY = (30, 80)  # 逐字符延迟范围（毫秒）
STABLE_ROUNDS = 1  # 生成信号消失后需连续稳定轮数
FALLBACK_STABLE = 6  # 从未观测到生成信号时的稳定轮数（12s 兜底）
CAPTCHA_SELECTORS = (
    'iframe[src*="captcha" i]',
    'iframe[src*="verify" i]',
    'iframe[src*="geetest" i]',
    '[class*="captcha" i]',
    "text=安全验证",
    "text=拖动滑块",
    "text=请完成验证",
)
CAPTCHA_WAIT = 60  # 检测到验证码后额外等待秒数（供人工处理）

# 全局 input 锁：CDP 鼠标是浏览器级全局状态（详见 _human_click 注释）
_input_lock = threading.Lock()


class CaptchaError(RuntimeError):
    """检测到安全验证（headless 下无法人工通过）。"""


class WebDriver:
    def __init__(self, page: Page, provider: Provider, headless: bool = False) -> None:
        self.page = page
        self.p = provider
        self.headless = headless

    # -- 输入框 --------------------------------------------------------

    def pick_input(self) -> Locator | None:
        """选输入框：优先平台配置，其次通用回退；多选时按面积取最大。"""
        sels = [s for s in (self.p.input_selector, '[contenteditable="true"]',
                            '[role="textbox"]', "textarea") if s]
        seen: set[str] = set()
        for sel in sels:
            if sel in seen:
                continue
            seen.add(sel)
            loc = self.page.locator(sel)
            count = loc.count()
            if count == 0:
                continue
            # 优先可见候选（跳过隐藏/错误元素，如 appkey 注入的 textarea）
            for i in range(min(count, 15)):
                c = loc.nth(i)
                try:
                    if c.is_visible():
                        return c
                except Exception:  # noqa: BLE001 - 元素可能已 detach
                    continue
            if self.p.pick_largest_input and count > 1:
                return self._largest(loc)
            return loc.first
        return None

    def _largest(self, loc: Locator) -> Locator:
        best, area = 0, -1
        for i in range(loc.count()):
            box = loc.nth(i).evaluate(
                "el => {const r = el.getBoundingClientRect(); return r.width * r.height}"
            )
            if box > area:
                best, area = i, box
        return loc.nth(best)

    # -- 会话操作 ------------------------------------------------------

    def new_chat(self) -> None:
        """开启新会话：优先点「新对话」，失败用快捷键。"""
        if not self.p.open_new_chat:
            return
        wait_ms = 0 if self.p.fast_mode else 2000
        try:
            btn = self.page.get_by_text(self.p.new_chat_button_text, exact=True).first
            if btn.count() > 0:
                btn.click()
                if wait_ms:
                    self.page.wait_for_timeout(wait_ms)
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            shortcut = self.p.new_chat_shortcut
            if IS_MACOS and shortcut.startswith("Control+"):
                shortcut = "Meta+" + shortcut[len("Control+"):]
            self.page.keyboard.press(shortcut)
            if wait_ms:
                self.page.wait_for_timeout(wait_ms)
        except Exception:  # noqa: BLE001
            pass

    def _human_click(self, box: Locator) -> None:
        """拟人点击：先用 CDP 插一串带缓动+微抖的 mousemove 轨迹，再点。

        纯合成事件（注入页面，不碰系统鼠标），不干扰用户操作。

        **必须全局串行**：CDP 输入走浏览器级管道，鼠标位置是全局状态，
        且后台 tab 的输入事件会被挂起（实测轨迹段从 0.2s 拖到 12.6s）。
        锁只覆盖这一小段（~0.3s），不影响跨平台并发。
        """
        with _input_lock:
            try:
                self.page.bring_to_front()
                bb = box.bounding_box()
                if not bb:
                    box.click()
                    return
                tx = bb["x"] + bb["width"] / 2
                ty = bb["y"] + bb["height"] / 2
                cdp = self.page.context.new_cdp_session(self.page)
                x, y = tx + random.randint(-120, 120), ty + random.randint(-80, 80)
                steps = random.randint(12, 22)
                for i in range(1, steps + 1):
                    t = i / steps
                    ease = 1 - (1 - t) ** 3  # ease-out cubic
                    cx = x + (tx - x) * ease + random.uniform(-1.5, 1.5)
                    cy = y + (ty - y) * ease + random.uniform(-1.5, 1.5)
                    cdp.send("Input.dispatchMouseEvent", {
                        "type": "mouseMoved", "x": cx, "y": cy})
                    time.sleep(random.uniform(0.008, 0.02))
                cdp.send("Input.dispatchMouseEvent", {
                    "type": "mouseMoved", "x": tx, "y": ty})
            except Exception:  # noqa: BLE001 - 轨迹失败回退普通点击
                pass
            box.click()

    def send(self, text: str) -> None:
        """填框并发送（有发送按钮则点，否则回车）。短文本逐字符（拟人），长文本 fill。"""
        box = self.pick_input()
        if box is None:
            raise RuntimeError("未找到聊天输入框（请确认已登录/页面已就绪）")
        try:
            box.wait_for(state="visible", timeout=15000)
            box.wait_for(state="enabled", timeout=10000)
        except Exception:  # noqa: BLE001 - 不可见也尝试点击（回退）
            pass
        if self.p.fast_mode:
            box.click()
            box.fill(text)
            if self.p.send_selector:
                self.page.locator(self.p.send_selector).first.click()
            else:
                self.page.keyboard.press("Enter")
            return
        self._human_click(box)
        if len(text) <= TYPING_MAX_LEN:
            box.press_sequentially(text, delay=random.randint(*TYPING_DELAY))
        else:
            box.fill(text)
        if self.p.send_selector:
            btn = self.page.locator(self.p.send_selector).first
            self._human_click(btn)
        else:
            self.page.keyboard.press("Enter")

    def resume(self, cid: str) -> None:
        """续聊：跳到会话 URL 并等就绪。"""
        url = self.p.conversation_url_fmt.format(base=self.p.url.rstrip("/"), id=cid)
        self.goto_session(url)

    def goto_session(self, url: str) -> None:
        """直接跳到会话真实 URL（持久化池命中时用，不靠模板反推）。"""
        self.page.goto(url, wait_until="domcontentloaded")
        if self.p.ready_selector:
            try:
                self.page.locator(self.p.ready_selector).first.wait_for(
                    state="visible", timeout=20000
                )
            except Exception:  # noqa: BLE001
                pass
        self.page.wait_for_timeout(3000)

    def current_cid(self) -> str:
        """从当前 URL 提取会话 id（站点格式不同，长轮询兜底）。"""
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            m = re.search(self.p.conversation_id_pattern, self.page.url)
            if m:
                return m.group(1)
            time.sleep(0.5)
        return ""

    # -- 完成判定 ------------------------------------------------------

    def _generating(self) -> bool:
        """生成中：存在**可见**的生成元素。

        不能只看 `.first`：页面里常有常驻隐藏的 loading 元素排在前面，
        真生成中的那个在后面。必须“任一匹配元素可见”才算。
        """
        if not self.p.generating_selector:
            return False
        try:
            locs = self.page.locator(self.p.generating_selector)
            for i in range(locs.count()):
                try:
                    if locs.nth(i).is_visible():
                        return True
                except Exception:  # noqa: BLE001
                    continue
            return False
        except Exception:  # noqa: BLE001
            return False

    def _messages_text(self) -> str:
        """取消息区文本；配了选择器却抓不到 → SelectorError（不静默返回空）。"""
        if not self.p.message_list_selector:
            return ""
        els = self.page.locator(self.p.message_list_selector)
        n = els.count()
        if n == 0:
            raise SelectorError(
                f"消息区选择器配了却没命中: {self.p.message_list_selector!r}"
                f"（平台 {self.p.key}，可能改版了）")
        start = n - 1 if self.p.last_message_only else 0
        excludes = list(self.p.exclude_selectors or [])
        txt = ""
        for i in range(start, n):
            part = els.nth(i).evaluate(
                "(el, ex) => { const c = el.cloneNode(true); "
                "ex.forEach(s => c.querySelectorAll(s).forEach(n => n.remove())); "
                "return c.innerText; }",
                excludes,
            )
            txt += (part or "") + "\n"
        return self._normalize(txt)

    def _normalize(self, text: str) -> str:
        if self.p.anchor_normalize:
            text = re.sub(r"\s+", " ", text).strip()
        # 清掉空括号（秘塔引用角标被清空后的残留）
        text = re.sub(r"[（(]\s*[)）]", "", text)
        return text

    def _detect_captcha(self) -> bool:
        """安全验证：出现且可见才算（常驻隐藏元素不误判）。

        与 _generating 同理：不能只看 `.first`，要“任一匹配元素可见”。
        """
        for sel in CAPTCHA_SELECTORS:
            try:
                locs = self.page.locator(sel)
                for i in range(locs.count()):
                    try:
                        if locs.nth(i).is_visible():
                            return True
                    except Exception:  # noqa: BLE001
                        continue
            except Exception:  # noqa: BLE001
                continue
        return False

    def _wait_captcha(self, deadline: float) -> None:
        """检测到验证码：headless 直接报错；可见模式延长时间等人工处理。"""
        if self._detect_captcha():
            if self.headless:
                raise CaptchaError("检测到安全验证（headless 模式无法人工通过）")
            # 可见模式：把等待时限再往后推 CAPTCHA_WAIT，让人工处理
            time.sleep(CAPTCHA_WAIT)

    def _extract_answer(self, text: str, prompt: str) -> str:
        """从消息列表剔除本次提问（锚点截取），保留模型回答。"""
        norm_prompt = self._normalize(prompt)
        # 回答 = 提问之后的部分（若提问仍保留在列表里）
        idx = text.find(norm_prompt)
        ans = text[idx + len(norm_prompt):] if idx >= 0 else text
        ans = ans.strip()
        if len(ans) > self.p.answer_max_len:
            ans = ans[: self.p.answer_max_len]
        return ans or text

    def _answer_text(self) -> str:
        """配了 answer_selector 时直接取结果区（思考区/toggle/工具栏都不混进来）。"""
        sel = self.p.answer_selector
        if not sel:
            return ""
        loc = self.page.locator(sel)
        if loc.count() == 0:
            raise SelectorError(
                f"结果区选择器配了却没命中: {sel!r}（平台 {self.p.key}）")
        return self._normalize(loc.last.inner_text())

    # -- 思考区 / 引用来源（对齐 OpenAI reasoning + 检索注入）-----------

    def get_thinking(self) -> str:
        """抓思考区文本（OpenAI `completion_tokens_details.reasoning_tokens`）。

        两种形态：
        ① 思考内容就在 `thinking_selector` 里（秘塔：div.reasoning）
        ② `thinking_body_selector` 另指内容容器，需先点 toggle 展开
        """
        if not self.p.thinking_selector:
            return ""
        toggle_sel = self.p.thinking_toggle_selector or ""
        body_sel = self.p.thinking_body_selector or ""
        # 秘塔形态：思考内容容器折叠时不在 DOM 里，先点页面级 toggle
        if toggle_sel and not body_sel:
            tg = self.page.locator(toggle_sel).last
            if tg.count() and tg.is_visible():
                if self.page.locator(self.p.thinking_selector).count() == 0:
                    tg.click()
                    self.page.wait_for_timeout(300)
        boxes = self.page.locator(self.p.thinking_selector)
        if boxes.count() == 0:
            raise SelectorError(
                f"思考区选择器配了却没命中: {self.p.thinking_selector!r}"
                f"（平台 {self.p.key}，可能改版了）")
        box = boxes.last
        if body_sel and toggle_sel:
            body = box.locator(body_sel).first
            if body.count() and not body.is_visible():
                tg = box.locator(toggle_sel).first
                if tg.count():
                    tg.click()
                    self.page.wait_for_timeout(200)
        loc = box.locator(body_sel).first if body_sel else box
        if loc.count() == 0:
            raise SelectorError(
                f"思考内容选择器配了却没命中: {body_sel!r}（平台 {self.p.key}）")
        return self._normalize(loc.inner_text())

    def get_sources(self) -> list[dict]:
        """抓引用来源（url/title/snippet/date）。

        来源不参与回答正文；用途：
        回调给调用方，供下游核验事实（用量统计在归档时做，运行时不估算 token）

        很多平台把来源收在抽屉里（如 DeepSeek 答案下方的「N 个网页」），
        配了 `sources_trigger_selector` 且没抓到条目时，先点开再抓。
        """
        if not self.p.sources_item_selector:
            return []
        fields = self.p.source_fields or {}
        out: list[dict] = []
        items = self.page.locator(self.p.sources_item_selector)
        n = items.count()
        # 先等异步渲染的条目出现，等不到再点 trigger 展开抽屉
        if n == 0:
            try:
                self.page.wait_for_function(
                    "sel => document.querySelectorAll(sel).length > 0",
                    arg=self.p.sources_item_selector, timeout=3000, polling=100)
                n = items.count()
            except Exception:  # noqa: BLE001
                pass
        if n == 0 and self.p.sources_trigger_selector:
            trig = self.page.locator(self.p.sources_trigger_selector).last
            if trig.count():
                trig.click()
                self.page.wait_for_function(
                    "sel => document.querySelectorAll(sel).length > 0",
                    arg=self.p.sources_item_selector, timeout=5000, polling=100)
                items = self.page.locator(self.p.sources_item_selector)
                n = items.count()
        if n == 0:
            raise SelectorError(
                f"来源选择器配了却没命中: {self.p.sources_item_selector!r}"
                f"（平台 {self.p.key}，可能改版了）")
        for i in range(n):
            it = items.nth(i)
            rec: dict = {}
            for field, sel in fields.items():
                if not sel:
                    continue
                sub = it.locator(sel).first
                if sub.count() == 0:
                    continue
                if field == "title":
                    a = it.locator(f"{sel} a, a").first
                    if a.count():
                        rec["url"] = a.get_attribute("href") or ""
                        rec["title"] = a.inner_text().strip()
                    else:
                        rec["title"] = sub.inner_text()
                else:
                    rec[field] = sub.inner_text()
            if rec:
                out.append(rec)
        if not out:
            raise SelectorError(
                f"来源条数>0 但字段全没抓到: {self.p.source_fields}（平台 {self.p.key}）")
        return out

    def wait_answer(self, prompt: str, timeout: float = 90.0) -> str:
        """等回答完成；**空闲超时**：有动作就重置计时。

        timeout 是「连续无动作」的时长，不是绝对总时长。
        生成中（Stop 可见）或回答文本在变 = 有动作 → 重置计时；
        完全无响应才到点超时。
        """
        deadline = time.monotonic() + timeout
        last, stable, saw_gen = "", 0, False
        while time.monotonic() < deadline:
            self._wait_captcha(deadline)
            txt = self._messages_text()
            if txt:
                gen = self._generating()
                if gen:
                    # 生成中 = 有动作 → 重置空闲计时
                    saw_gen = True
                    deadline = time.monotonic() + timeout
                    last = txt
                    continue
                if txt != last:
                    # 回答文本在变 = 有动作 → 重置空闲计时
                    deadline = time.monotonic() + timeout
                    stable, last = 0, txt
                else:
                    stable += 1
                need = STABLE_ROUNDS if saw_gen else (
                    self.p.fallback_stable_rounds or FALLBACK_STABLE
                )
                if stable >= need:
                    # 有结果区选择器时直接返回它（不做 prompt 切分）
                    direct = self._answer_text()
                    if direct:
                        return direct[: self.p.answer_max_len]
                    return self._extract_answer(txt, prompt)
            time.sleep(2.0)
        raise TimeoutError("等待回答超时")

    # -- 登录检测 ------------------------------------------------------

    def check_logged_in(self) -> bool:
        """用平台配置的选择器判断是否已登录（只看可见性，不吞异常）。"""
        if self.p.logged_in_selector:
            loc = self.page.locator(self.p.logged_in_selector).first
            return loc.count() > 0 and loc.is_visible()
        if self.p.logged_out_selector:
            loc = self.page.locator(self.p.logged_out_selector).first
            return not (loc.count() > 0 and loc.is_visible())
        raise SelectorError(
            f"平台 {self.p.key} 没配任何登录态选择器，无法判断是否掉登录")
