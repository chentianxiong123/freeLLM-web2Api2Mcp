"""async 版选择器驱动：同 driver.py 逻辑，但配合 async page（BrowserHub 用）。

与 driver.py 一一对应，区别仅在 await。用于常驻浏览器多 page 并发场景。
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import time

from playwright.async_api import Locator, Page

from core.platform import IS_MACOS

from core.config import Provider, selector_candidates
from core import sysapi
from core.driver import (
    CAPTCHA_SELECTORS,
    CAPTCHA_WAIT,
    CaptchaError,
    FALLBACK_STABLE,
    SelectorError,
    SessionLostError,
    STABLE_ROUNDS,
    TYPING_DELAY,
    TYPING_MAX_LEN,
)

# 事件驱动等待：wait_for_function 默认按 rAF（~16ms）在浏览器内推进状态机。
# 不用 MutationObserver：它只在 DOM 变化时触发，最后一次回答写入后无更多变化，
# 稳定计数会卡在 0（实测超时 60s）。
_OBSERVER_INIT_JS = r"""([msgSel, genSel, needStable, excludeSel, prompt,
                           captchaCss, captchaTexts]) => {
  window.__wait_cfg = {msgSel, genSel, needStable, excludeSel, prompt,
                       captchaCss, captchaTexts};
  window.__wait_state = {last: '', stable: 0, sawGen: false, done: false, sig: ''};
}"""

_OBSERVER_TICK_JS = r"""() => {
  const c = window.__wait_cfg, st = window.__wait_state;
  if (!c || !st) return false;
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  // 验证码优先：命中就立刻返回，让 Python 侧处理（抛错/通知人工）
  const visible = e => { const s = getComputedStyle(e);
    return s.display !== 'none' && s.visibility !== 'hidden' && e.offsetParent !== null; };
  if (c.captchaCss) {
    for (const e of document.querySelectorAll(c.captchaCss)) {
      if (visible(e)) return 'captcha';
    }
  }
  if (c.captchaTexts && c.captchaTexts.length) {
    const body = norm(document.body ? document.body.innerText : '');
    if (c.captchaTexts.some(t => body.includes(t))) return 'captcha';
  }
  // msgSel 为空（平台未配 message_list_selector）时不查询：querySelectorAll("") 会抛
  // SyntaxError。返回 false 让上层按「配置缺失」明确报错，而不是 JS 崩。
  if (!c.msgSel) return false;
  const nodes = [...document.querySelectorAll(c.msgSel)];
  const lastNode = nodes[nodes.length - 1];
  let parts = [];
  nodes.forEach(n => {
    const x = n.cloneNode(true);
    if (c.excludeSel) x.querySelectorAll(c.excludeSel).forEach(e => e.remove());
    parts.push(norm(x.innerText));
  });
  const t = parts.join(' | ');
  // 必须以「最后一个消息节点」为准（与 _messages_text/last_message_only 一致）。
  // 多轮续接时页面有旧答案+新答案，拼接全部会让旧答案稳定就误判完成，
  // 而最后节点其实是空的 → _messages_text 拿到空文本。
  const lastText = lastNode ? norm((() => { const x = lastNode.cloneNode(true);
    if (c.excludeSel) x.querySelectorAll(c.excludeSel).forEach(e => e.remove());
    return x.innerText; })()) : '';
  if (t && norm(t) === norm(c.prompt)) return false;
  if (!lastText) return false;  // 最后节点空 = 新回答还没出来
  let gen = false;
  if (c.genSel) {
    for (const e of document.querySelectorAll(c.genSel)) {
      const s = getComputedStyle(e);
      if (s.display !== 'none' && s.visibility !== 'hidden' && e.offsetParent !== null) { gen = true; break; }
    }
  }
  if (gen) { st.sawGen = true; st.stable = 0; st.last = lastText; return false; }
  if (lastText === st.last && lastText) st.stable++; else { st.stable = 0; st.last = lastText; }
  const need = st.sawGen ? 1 : c.needStable;
  if (lastText && st.stable >= need) st.done = true;
  return st.done ? 'done' : false;
}"""

# MutationObserver + debounce：只在 DOM 变化时重算，安静后判定完成。
# 长上下文友好：流式 chunk 期间每次变化读一次（必要），安静后只读一次确认，
# 不再是 Python 每 50ms 空转读全量文本。
# tickSrc：把 tick 函数源码传进来，Promise 内重建它。
_WAIT_PROMISE_JS = r"""([timeoutMs, tickSrc, needStable]) => new Promise((resolve) => {
  const c = window.__wait_cfg, st = window.__wait_state;
  if (!c || !st) { resolve('timeout'); return; }
  const tick = eval('(' + tickSrc + ')');
  let debounce = null, quiet = null, finished = false, idleTimer = null;
  const finish = (v) => { if (finished) return; finished = true;
    if (debounce) clearTimeout(debounce);
    if (quiet) clearTimeout(quiet);
    if (idleTimer) clearTimeout(idleTimer);
    obs.disconnect(); resolve(v); };
  // 空闲超时：**有动作（DOM 真实变化）就重置计时**，连续无动作超过
  // timeoutMs 才判超时。模型生成慢但只要还在输出（DOM 变化）就不被绝对
  // 超时卡死；完全无响应（页面死/模型卡）才到点超时。
  const resetIdle = () => {
    if (idleTimer) clearTimeout(idleTimer);
    idleTimer = setTimeout(() => finish('timeout'), timeoutMs);
  };
  // 安静窗口：debounce 后再等 needStable×120ms 无新变化 → 重读一次确认完成
  const onQuiet = () => {
    // 安静后连 tick needStable 次，推进 tick 内部的稳定计数（文本未变则累加）
    let s = false;
    for (let i = 0; i < needStable; i++) { s = tick(); if (s === 'captcha') break; }
    if (s === 'captcha') finish('captcha');
    else if (s === 'done') finish('done');
    // 注意：onQuiet 的重读**不是真实动作**，不重置空闲计时——
    // 否则安静窗口会永远续命，永远不超时。
  };
  const onChange = () => {
    if (debounce) clearTimeout(debounce);
    if (quiet) clearTimeout(quiet);
    // 先 tick 一次（captcha 优先 + 更新状态）
    const s = tick();
    if (s === 'captcha') { finish('captcha'); return; }
    if (s === 'done') { finish('done'); return; }
    // DOM 真实变化 = 有动作 → 重置空闲超时（生成还在进行）
    resetIdle();
    // DOM 还在变 → 重新排安静窗口
    debounce = setTimeout(() => {
      quiet = setTimeout(onQuiet, Math.max(120, needStable * 120));
    }, 120);
  };
  const obs = new MutationObserver(onChange);
  obs.observe(document.body || document.documentElement,
              {subtree: true, childList: true, characterData: true});
  onChange();  // 立即判一次（可能已完成）
  resetIdle();  // 启动空闲计时（之后每次 DOM 变化重置）
});
"""

# ---- 全局输入锁（跨页面的鼠标/键盘是浏览器全局状态）----
# CDP `Input.dispatchMouseEvent` 走的是**浏览器级**输入管道：
#   ① 鼠标位置是全局的 → 两个页面同时发会互相覆盖
#   ② 后台 tab 的输入事件会被挂起（实测轨迹段从 0.2s 拖到 12.6s）
# 所以：模拟点击必须**全局串行**，且期间把目标页 bring_to_front。
# 只锁「拟人点击」这一小段（~0.3s），其余（等回答/打字/抓思考区）照常并发。
class _ReentrantLock:
    """可重入 asyncio 锁：同一 task 内多次进入不互斥（send 外层包锁 +
    _human_click 内层也锁，不嵌套死锁）。跨 task 真互斥——秘塔/商汤
    并发时，浏览器级输入（CDP 鼠标/键盘）全局串行，防互相覆盖坐标。"""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._owner = None
        self._count = 0

    async def __aenter__(self) -> "_ReentrantLock":
        if self._owner is asyncio.current_task():
            self._count += 1
            return self
        await self._lock.acquire()
        self._owner = asyncio.current_task()
        self._count = 1
        return self

    async def __aexit__(self, *exc) -> None:
        if self._owner is asyncio.current_task():
            self._count -= 1
            if self._count == 0:
                self._owner = None
                self._lock.release()


_input_lock: _ReentrantLock | None = None


def _input_guard() -> _ReentrantLock:
    """惰性创建可重入 input 锁（避免 import 时绑定到别的 event loop）。"""
    global _input_lock
    if _input_lock is None:
        _input_lock = _ReentrantLock()
    return _input_lock


class AsyncWebDriver:
    #: 该平台的会话能否用 URL 定位（URL 带会话 id）。
    #: 为 False 的平台（如商汤：URL 恒为根路径、无 id）改由 cid 承载会话标识
    #: （商汤 cid = 侧边栏会话标题），主流程不特例。
    session_by_url: bool = True

    def __init__(self, page: Page, provider: Provider, headless: bool = False) -> None:
        self.page = page
        self.p = provider
        self.headless = headless

    # -- 输入框 --------------------------------------------------------

    async def pick_input(self) -> Locator | None:
        sels = selector_candidates(self.p.input_selector) + [
            '[contenteditable="true"]', '[role="textbox"]', "textarea"]
        seen: set[str] = set()
        for sel in sels:
            if sel in seen:
                continue
            seen.add(sel)
            loc = self.page.locator(sel)
            count = await loc.count()
            if count == 0:
                continue
            for i in range(min(count, 15)):
                c = loc.nth(i)
                try:
                    if await c.is_visible():
                        return c
                except Exception:  # noqa: BLE001 - 元素可能已 detach
                    continue
            if self.p.pick_largest_input and count > 1:
                return await self._largest(loc)
            return loc.first
        return None

    async def _largest(self, loc: Locator) -> Locator:
        best, area = 0, -1
        for i in range(await loc.count()):
            box = await loc.nth(i).evaluate(
                "el => {const r = el.getBoundingClientRect(); return r.width * r.height}"
            )
            if box > area:
                best, area = i, box
        return loc.nth(best)

    async def _first_present(self, selectors: list[str]):
        """逐个试候选 selector，返回第一个可见命中的 Locator（都不中返回 None）。

        抗平台改版：配置可给多个候选（数组/分号分隔），一个变体挂了退下一个。
        """
        for sel in selectors:
            loc = self.page.locator(sel)
            try:
                count = await loc.count()
            except Exception:  # noqa: BLE001 - 非法 selector 跳过
                continue
            if count == 0:
                continue
            c = loc.first
            try:
                if await c.is_visible():
                    return c
            except Exception:  # noqa: BLE001
                continue
        return None

    # -- 会话操作 ------------------------------------------------------

    async def new_chat(self) -> None:
        if not self.p.open_new_chat:
            return
        try:
            # 商汤等平台按钮带图标/空格，exact=True 匹配不到（→ fallback 到空 shortcut，
            #   新对话没开、读到旧回答）。改包含匹配，命中「发起新对话」即可。
            btn = self.page.get_by_text(self.p.new_chat_button_text, exact=False).first
            if await btn.count() > 0:
                await btn.click()
                await self._wait_input_ready()
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            # macOS 的 Command 键在 Playwright 里是 Meta；配置里统一写 Control
            shortcut = self.p.new_chat_shortcut
            if IS_MACOS and shortcut.startswith("Control+"):
                shortcut = "Meta+" + shortcut[len("Control+"):]
            await self.page.keyboard.press(shortcut)
            await self._wait_input_ready()
        except Exception:  # noqa: BLE001
            pass

    async def _wait_input_ready(self) -> None:
        """新对话页就绪的**事件驱动**等待：等聊天输入框重新可见可输入。

        取代旧的固定 wait_for_timeout(2000)——那是猜时间，网慢不够/网快浪费。
        输入框可见+可输入 = 新对话页就绪的可靠特征，与网速无关。
        """
        try:
            box = await self.pick_input()
            if box is not None:
                await box.wait_for(state="visible", timeout=10000)
                await box.wait_for(state="enabled", timeout=5000)
        except Exception:  # noqa: BLE001 - 等不到就交由 send() 再等/报错，不在这崩
            pass

    async def _human_click(self, box: Locator) -> None:
        """拟人点击：CDP 缓动+微抖轨迹（纯合成，不碰系统鼠标）。

        **必须全局串行**：CDP 输入走浏览器级管道，鼠标位置是全局状态，
        且后台 tab 的输入事件会被挂起。所以：
          ① 拿全局 input 锁（跨平台也只有一把）
          ② 把目标页 bring_to_front（否则自己的输入事件也会被挂起）
          ③ 发完轨迹再普通点击
        锁只覆盖这一小段（~0.3s），不影响跨平台并发。
        """
        async with _input_guard():
            try:
                await self.page.bring_to_front()
                bb = await box.bounding_box()
                if not bb:
                    await box.click()
                    return
                tx = bb["x"] + bb["width"] / 2
                ty = bb["y"] + bb["height"] / 2
                cdp = await self.page.context.new_cdp_session(self.page)
                x, y = tx + random.randint(-120, 120), ty + random.randint(-80, 80)
                steps = random.randint(12, 22)
                for i in range(1, steps + 1):
                    t = i / steps
                    ease = 1 - (1 - t) ** 3
                    cx = x + (tx - x) * ease + random.uniform(-1.5, 1.5)
                    cy = y + (ty - y) * ease + random.uniform(-1.5, 1.5)
                    await cdp.send("Input.dispatchMouseEvent", {
                        "type": "mouseMoved", "x": cx, "y": cy})
                    await asyncio.sleep(random.uniform(0.008, 0.02))
                await cdp.send("Input.dispatchMouseEvent", {
                    "type": "mouseMoved", "x": tx, "y": ty})
            except Exception:  # noqa: BLE001 - 轨迹失败回退普通点击
                pass
            await box.click()

    async def set_model(self, model: str | None) -> None:
        """切换平台模型/模式（秘塔：简洁/深入；无配置则跳过）。"""
        if not model:
            return
        models = self.p.models
        if not models:
            return
        selector = models.get("selector", "").format(model=model)
        if not selector:
            return
        # 事件驱动等模型选择器出现（页面渲染），不再立即 count 猜（会误判）
        try:
            await self.page.wait_for_selector(selector, timeout=8000)
        except Exception as exc:  # noqa: BLE001 - 模型选择器没出现 → 明确报错
            raise SelectorError(
                f"平台 {self.p.key} 未找到模型「{model}」的切换元素: {selector!r}"
            ) from exc
        tab = self.page.locator(selector).first
        # 浏览器级点击 → 全局串行（跨平台并发不打架）
        async with _input_guard():
            await tab.click()
        await self.page.wait_for_timeout(600)

    async def set_options(self, options: dict | None) -> None:
        """切换平台选项开关（默认空实现：无选项的平台直接跳过）。

        选项 = 叠加在模型上的开关/范围（秘塔搜索范围、商汤深度思考/联网）。
        options: {选项名: 目标值}。不传/空 = 用页面默认（不切换）。
        """
        if not options:
            return

    async def send(self, text: str) -> None:
        box = await self.pick_input()
        if box is None:
            raise RuntimeError("未找到聊天输入框（请确认已登录/页面已就绪）")
        try:
            await box.wait_for(state="visible", timeout=15000)
            await box.wait_for(state="enabled", timeout=10000)
        except Exception:  # noqa: BLE001 - 不可见也尝试点击（回退）
            pass
        # 整个输入序列（点击输入框/打字/按发送）都是浏览器级输入 → 全局串行。
        # 可重入锁：_human_click 内部还会再进锁（不嵌套死锁）。
        async with _input_guard():
            await self._send_locked(text, box)

    async def _send_locked(self, text: str, box) -> None:
        if self.p.fast_mode:
            # 后台 tab 输入事件会被挂起 → 仍需 bring_to_front（窗口已在屏幕外，无感）
            await self.page.bring_to_front()
            await box.click()
            await box.fill(text)
            if self.p.send_selector:
                await self.page.locator(self.p.send_selector).first.click()
            else:
                await self.page.keyboard.press("Enter")
            return
        await self._human_click(box)
        if len(text) <= TYPING_MAX_LEN:
            await box.press_sequentially(text, delay=random.randint(*TYPING_DELAY))
        else:
            await box.fill(text)
        if self.p.send_selector:
            btn = self.page.locator(self.p.send_selector).first
            await self._human_click(btn)
        else:
            await self.page.keyboard.press("Enter")

    async def resume(self, cid: str) -> None:
        url = self.p.conversation_url_fmt.format(base=self.p.url.rstrip("/"), id=cid)
        await self.goto_session(url)

    async def goto_session(self, url: str) -> None:
        await self.page.goto(url, wait_until="domcontentloaded")
        ready = selector_candidates(self.p.ready_selector)
        if ready:
            try:
                await self.page.wait_for_selector(
                    " | ".join(f"{s} >> visible=true" for s in ready),
                    state="visible", timeout=20000)
            except Exception:  # noqa: BLE001 - 都没出现不阻塞（后续自己报错）
                pass
        # 删掉旧的固定 wait_for_timeout(3000)：ready_selector 已事件驱动等过页面就绪，
        # 这 3 秒是猜时间冗余（ready 出现就浪费，没出现也救不了）。

    async def current_cid(self) -> str:
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            m = re.search(self.p.conversation_id_pattern, self.page.url)
            if m:
                return m.group(1)
            await asyncio.sleep(0.5)
        return ""

    async def session_alive(self) -> bool:
        """已导航到某会话后，判断该会话是否还活着（消息区有历史内容）。

        用于「token 绑定的会话被用户删了」检测：goto_session 不会报错/重定向
        （平台对失效会话静默降级），唯一可靠信号是**消息区是否渲染出历史消息**。
        被删会话 → 消息区空 → False。
        """
        if not self.p.message_list_selector:
            return True  # 没配消息区选择器 → 无从判断，不拦（保持旧行为）
        # 消息区渲染是异步的（并发/跨平台时更慢），**不能立即判空**——
        # 立即查会偶发误判「会话失效」（实际只是渲染没完）。事件驱动等多渲染。
        deadline = time.monotonic() + 4.0
        while True:
            els = self.page.locator(self.p.message_list_selector)
            n = await els.count()
            if n > 0:
                for i in range(n):
                    txt = await els.nth(i).inner_text()
                    if txt and txt.strip():
                        return True
            if time.monotonic() >= deadline:
                return False  # 等多久了仍空 → 真失效
            await asyncio.sleep(0.5)

    # -- 完成判定 ------------------------------------------------------

    async def _generating(self) -> bool:
        """生成中：存在**可见**的生成元素。

        不能只看 `.first`：页面里常有常驻隐藏的 loading 元素排在前面，
        真生成中的那个在后面。必须“任一匹配元素可见”才算。
        """
        if not self.p.generating_selector:
            return False
        try:
            locs = self.page.locator(self.p.generating_selector)
            for i in range(await locs.count()):
                try:
                    if await locs.nth(i).is_visible():
                        return True
                except Exception:  # noqa: BLE001 - 元素可能已 detach
                    continue
            return False
        except Exception:  # noqa: BLE001
            return False

    async def _messages_text(self) -> str:
        """取消息区文本；exclude_selectors 里的噪声元素先剔除。

        所有平台都配了 message_list_selector，抓不到 = 配置过期/改版 → 抛错。
        """
        if not self.p.message_list_selector:
            return ""
        els = self.page.locator(self.p.message_list_selector)
        n = await els.count()
        if n == 0:
            raise SelectorError(
                f"消息区选择器配了却没命中: {self.p.message_list_selector!r}"
                f"（平台 {self.p.key}，可能改版了）")
        start = n - 1 if self.p.last_message_only else 0
        excludes = list(self.p.exclude_selectors or [])
        txt = ""
        for i in range(start, n):
            part = await els.nth(i).evaluate(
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
        text = re.sub(r"[（(]\s*[)）]", "", text)
        return text

    # -- 思考区 / 引用来源（对齐 OpenAI reasoning + 检索注入）-----------

    async def get_thinking(self) -> str:
        """抓思考区文本（对齐 OpenAI `completion_tokens_details.reasoning_tokens`）。

        两种形态：
        ① 思考内容就在 `thinking_selector` 里（秘塔：div.reasoning）
        ② `thinking_body_selector` 另指内容容器，需先点 toggle 展开
        """
        if not self.p.thinking_selector:
            return ""
        toggle_sel = self.p.thinking_toggle_selector or ""
        body_sel = self.p.thinking_body_selector or ""
        # 秘塔形态：思考内容容器（div.reasoning）折叠时**不在 DOM 里**，
        # 必须先点页面级 toggle 它才存在。所以先点，再找内容。
        if toggle_sel and not body_sel:
            tg = self.page.locator(toggle_sel).last
            if await tg.count() and await tg.is_visible():
                # 只在该 toggle 还没展开时点（怎么判断？内容容器不存在 = 没展开）
                if await self.page.locator(self.p.thinking_selector).count() == 0:
                    await tg.click()
                    await self.page.wait_for_timeout(300)
        boxes = self.page.locator(self.p.thinking_selector)
        if await boxes.count() == 0:
            raise SelectorError(
                f"思考区选择器配了却没命中: {self.p.thinking_selector!r}"
                f"（平台 {self.p.key}，可能改版了）")
        box = boxes.last
        # 形态②：另指内容容器；先展开再读
        if body_sel and toggle_sel:
            body = box.locator(body_sel).first
            if await body.count() and not await body.is_visible():
                tg = box.locator(toggle_sel).first
                if await tg.count():
                    await tg.click()
                    await self.page.wait_for_timeout(200)
        loc = box.locator(body_sel).first if body_sel else box
        if await loc.count() == 0:
            raise SelectorError(
                f"思考内容选择器配了却没命中: {body_sel!r}（平台 {self.p.key}）")
        return self._normalize(await loc.inner_text())

    async def get_sources(self) -> list[dict]:
        """抓引用来源（url/title/snippet/date）。

        来源不参与回答正文（避免上下文膨胀）；用途：
        回调给调用方，供下游核验事实（用量统计在归档时做，运行时不估算 token）

        很多平台把来源收在抽屉里（如 DeepSeek 答案下方的「N 个网页」），
        配了 `sources_trigger_selector` 且没抓到条目时，先点开再抓。
        """
        if not self.p.sources_item_selector:
            return []
        fields = self.p.source_fields or {}
        out: list[dict] = []
        items = self.page.locator(self.p.sources_item_selector)
        n = await items.count()
        # 来源面板通常是异步渲染的：先等条目出现（不点任何东西）。
        # 等不到再尝试点 trigger 展开（抽屉型平台）。
        if n == 0:
            try:
                await self.page.wait_for_function(
                    "sel => document.querySelectorAll(sel).length > 0",
                    arg=self.p.sources_item_selector, timeout=3000, polling=100)
                n = await items.count()
            except Exception:  # noqa: BLE001 - 等不到，下面尝试点开
                pass
        if n == 0 and self.p.sources_trigger_selector:
            trig = self.page.locator(self.p.sources_trigger_selector).last
            if await trig.count():
                try:
                    await trig.click()  # Playwright 默认 auto-wait（元素可交互才点）
                except Exception as exc:  # noqa: BLE001 - 转成明确错误，不抛原始 timeout
                    raise SelectorError(
                        f"来源展开触发器点不动: {self.p.sources_trigger_selector!r}"
                        f"（平台 {self.p.key}）") from exc
                try:
                    await self.page.wait_for_function(
                        "sel => document.querySelectorAll(sel).length > 0",
                        arg=self.p.sources_item_selector, timeout=5000, polling=100)
                except Exception as exc:  # noqa: BLE001
                    raise SelectorError(
                        f"点开来源后条目仍没出现: {self.p.sources_item_selector!r}"
                        f"（平台 {self.p.key}）") from exc
                items = self.page.locator(self.p.sources_item_selector)
                n = await items.count()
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
                if await sub.count() == 0:
                    continue
                if field == "title":
                    a = it.locator(f"{sel} a, a").first
                    if await a.count():
                        rec["url"] = await a.get_attribute("href") or ""
                        rec["title"] = (await a.inner_text()).strip()
                    else:
                        rec["title"] = await sub.inner_text()
                else:
                    rec[field] = await sub.inner_text()
            if rec:
                out.append(rec)
        if not out:
            raise SelectorError(
                f"来源条数>0 但字段全没抓到: {self.p.source_fields}（平台 {self.p.key}）")
        return out

    async def _answer_text(self) -> str:
        """配了 answer_selector 时直接取结果区（思考区/toggle/工具栏都不混进来）。

        不配则回退到「从消息区切 prompt」的老逻辑。
        """
        sel = self.p.answer_selector
        if not sel:
            return ""
        loc = self.page.locator(sel)
        # 流式回答：消息区(content_msg-container)先出文本、markdown 容器(MarkdownTextV2)
        # 稍后挂上。这里短暂重试等它出现（最多 ~3s），避免判定完成后立即读 → SELECTOR_MISS。
        try:
            await loc.first.wait_for(state="attached", timeout=3000)
        except Exception:  # noqa: BLE001 - 等不到就按配置缺失报错
            pass
        if await loc.count() == 0:
            raise SelectorError(
                f"结果区选择器配了却没命中: {sel!r}（平台 {self.p.key}）")
        return self._normalize(await loc.last.inner_text())

    def _extract_answer(self, text: str, prompt: str) -> str:
        norm_prompt = self._normalize(prompt)
        idx = text.find(norm_prompt)
        ans = text[idx + len(norm_prompt):] if idx >= 0 else text
        ans = ans.strip()
        if len(ans) > self.p.answer_max_len:
            ans = ans[: self.p.answer_max_len]
        return ans or text

    async def wait_answer(self, prompt: str, timeout: float = 90.0) -> str:
        """等回答完成：浏览器内 MutationObserver + Promise，Python 零轮询。

        长上下文友好：只在 DOM 真变化时重算（debounce），不在 Python 侧
        每 50ms 把整段回答 clone+normalize 一遍。

        不用 wait_for_function：它在 goto_session 导航后 context 变化时
        即使 tick 已 done 也不 resolve（实测）。这里在 goto 之后才装 observer，
        且用 evaluate 返回的 Promise（Playwright 自动 await）。
        失败就抛错，不藏。
        """
        deadline = time.monotonic() + timeout
        gen_sel = self.p.generating_selector or ""
        need_stable = STABLE_ROUNDS if gen_sel else (
            self.p.fallback_stable_rounds or FALLBACK_STABLE)
        exclude = (self.p.exclude_selectors or ())
        captcha_css = ",".join(s for s in CAPTCHA_SELECTORS if not s.startswith("text="))
        captcha_texts = [s[5:] for s in CAPTCHA_SELECTORS if s.startswith("text=")]
        cfg = [self.p.message_list_selector, gen_sel, need_stable,
               exclude[0] if exclude else "", prompt, captcha_css, captcha_texts]

        # 装 observer 的 Promise：DOM 变化 → debounce → tick → done/captcha 时 resolve
        await self.page.evaluate(_OBSERVER_INIT_JS, cfg)
        state = await self.page.evaluate(_WAIT_PROMISE_JS,
                                         [timeout * 1000, _OBSERVER_TICK_JS, need_stable])

        if state == 'captcha':
            if self.headless:
                raise CaptchaError("检测到安全验证（headless 模式无法人工通过）")
            sysapi.handle_captcha(self.p.key)
            # 等人工处理：再挂一次 Promise（验证码消失后继续等回答）
            state = await self.page.evaluate(_WAIT_PROMISE_JS,
                                             [CAPTCHA_WAIT * 1000, _OBSERVER_TICK_JS, need_stable])
            if state == 'captcha':
                raise CaptchaError("验证码人工处理超时")
        if state != 'done':
            raise TimeoutError("等待回答超时")
        txt = await self._messages_text()
        if not txt:
            raise TimeoutError("等待回答超时（回答区为空）")
        direct = await self._answer_text()
        return (direct or self._extract_answer(txt, prompt))[: self.p.answer_max_len]

    async def wait_login_state(self, timeout: float = 10.0) -> None:
        """事件驱动等登录态渲染：轮询到 logged_in/logged_out 任一选择器出现。

        取代旧的固定 wait_for_timeout(2000)——那是猜渲染时间，网慢误判、网快浪费。
        至少一个登录态选择器出现 = 页面就绪，与网速无关。有界（timeout）。
        """
        in_sels = selector_candidates(self.p.logged_in_selector)
        out_sels = selector_candidates(self.p.logged_out_selector)
        if not in_sels and not out_sels:
            return  # 没配登录态选择器，无从等，交由 check_logged_in 报错
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if in_sels and await self._first_present(in_sels) is not None:
                return
            if out_sels and await self._first_present(out_sels) is not None:
                return
            await asyncio.sleep(0.2)

    async def check_logged_in(self) -> bool:
        """用平台配置判断登录态。

        只看可见性：常驻隐藏元素不算。两个都没配 → 无法判断，抛 SelectorError。
        明确检查，不吞异常（吞了就会把「掉登录」藏成后面的超时）。
        """
        in_sels = selector_candidates(self.p.logged_in_selector)
        if in_sels:
            loc = await self._first_present(in_sels)
            return loc is not None
        out_sels = selector_candidates(self.p.logged_out_selector)
        if out_sels:
            loc = await self._first_present(out_sels)
            return loc is None
        raise SelectorError(
            f"平台 {self.p.key} 没配任何登录态选择器，无法判断是否掉登录")


class SenseTimeDriver(AsyncWebDriver):
    """商汤专属驱动：会话续接走**侧边栏标题**，不走 URL。

    商汤 URL 恒为 https://chat.sensetime.com/（无会话 id），conversation_url_fmt
    无效（resume(goto) 会导航到假 URL）。真实会话标识在**侧边栏项标题**里
    （= 该会话首条用户提问文本），且侧边栏是虚拟滚动（DOM count 含占位元素）。

    为不破坏标准契约（resume(cid) / current_cid() / pool.bind(...,cid,url)），
    这里把「cid」就当作「侧边栏标题」用：
      - current_cid()   → 当前活动会话的标题（可见项去重后，取最新/活动项）
      - resume(title)   → 点侧边栏标题匹配的项（不导航 URL）
    主循环、MCP 工具、sessions 池全部无感。
    """

    session_by_url = False  # 商汤 URL 无会话 id；会话标识 = 侧边栏标题（见本类文档）

    _USER_MSG = '[class*="PopUser_question-text"]'  # 商汤 user 消息（= 会话标题来源）

    _HIST = '[class*="chat-history-item"]'
    _STOP = '[class*="Stop_container"], [class*="Stop_mask"], [class*="stop-container" i], [class*="Stop_right"]'

    async def _ensure_side_open(self) -> None:
        """确保侧边栏展开且**历史列表加载完成**（事件驱动，不猜时间）。

        商汤历史列表是异步加载 + 虚拟滚动：打开页面后约 6s 才渲染出项
        （DOM=0 → 84），且只渲染可见区（可见≈4）。若不等加载完成直接读，
        _visible_titles 会拿空 → current_cid 空 → 续接失败。
        加载完成信号：出现**至少一个可见非空标题**（比 loading 图标可靠）。
        """
        for _ in range(2):
            try:
                if await self._has_visible_title():
                    return
            except Exception:  # noqa: BLE001
                pass
            # 侧边栏收起时点展开按钮
            for sel in ('button[aria-label*="展开侧边栏"]',
                        '[class*="sidebar"][class*="toggle"]',
                        'button[aria-label*="菜单"]', '[class*="menu"][class*="collapse"]'):
                try:
                    b = self.page.locator(sel).first
                    if await b.count() > 0 and await b.is_visible():
                        await b.click()
                        break
                except Exception:  # noqa: BLE001
                    continue
            # 等历史加载完成（可见标题出现）
            for _ in range(12):  # 最多 ~12s
                try:
                    if await self._has_visible_title():
                        return
                except Exception:  # noqa: BLE001
                    pass
                await asyncio.sleep(1.0)

    async def _has_visible_title(self) -> bool:
        """侧边栏是否已有可见非空标题（历史加载完成的信号）。"""
        items = self.page.locator(self._HIST)
        n = await items.count()
        for i in range(min(n, 20)):
            try:
                el = items.nth(i)
                if not await el.is_visible():
                    continue
                if (await el.inner_text()).strip():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    async def _visible_titles(self) -> list[str]:
        """侧边栏**可见项**的标题，按文本去重（虚拟滚动会重复渲染 + 有占位）。

        只取可见 + 非空 + 去重 → 真实会话列表（标题 = 首条提问）。
        """
        await self._ensure_side_open()
        items = self.page.locator(self._HIST)
        n = await items.count()
        out: list[str] = []
        seen: set[str] = set()
        for i in range(n):
            try:
                el = items.nth(i)
                if not await el.is_visible():
                    continue
                txt = (await el.inner_text()).strip()
            except Exception:  # noqa: BLE001 - 元素可能已 detach
                continue
            if not txt or txt in seen:
                continue
            seen.add(txt)
            out.append(txt)
        return out

    async def _click_title(self, title: str) -> bool:
        """点侧边栏标题匹配的项；等生成信号消失（事件驱动）。

        侧边栏是虚拟滚动：目标标题可能因刷新/滚动未渲染出来，需等它出现
        （事件驱动：轮询标题列表，最多 ~8s）。
        """
        await self._ensure_side_open()
        for _ in range(8):
            titles = await self._visible_titles()
            if title in titles:
                break
            await asyncio.sleep(1.0)
        items = self.page.locator(self._HIST)
        n = await items.count()
        for i in range(n):
            try:
                el = items.nth(i)
                if not await el.is_visible():
                    continue
                txt = (await el.inner_text()).strip()
            except Exception:  # noqa: BLE001
                continue
            if txt == title:
                await el.click()
                try:
                    await self.page.wait_for_selector(self._STOP, state="hidden",
                                                      timeout=30000)
                except Exception:  # noqa: BLE001 - Stop 没出现（非生成中）→ 直接读
                    pass
                return True
        return False

    async def resume(self, cid: str) -> None:
        """按标题点侧边栏项（不走 URL）。找不到 → 明确报错（会话失效）。

        点完等消息区渲染出历史（会话切换是异步的），否则紧接着的
        session_alive() 会读到空 → 误判 SESSION_LOST。
        """
        # 优先：当前页面本就停在该会话（hub 常驻页一直停在会话里）→ 直接续接。
        # 不点侧边栏是因为商汤历史列表是**懒加载 + 窗口 off-screen 时不渲染**
        # （hub 把窗口移出屏幕），点击侧边栏会等不到目标标题 → 超时。
        try:
            if await self._current_title() == cid:
                return
        except Exception:  # noqa: BLE001 - 读不到就落到侧边栏路径
            pass
        if not await self._click_title(cid):
            raise SessionLostError(
                f"商汤侧边栏找不到会话「{cid[:30]}」——可能被删了/被滚出视野，"
                f"请重新握手。")
        await self._wait_history_rendered()

    async def _current_title(self) -> str:
        """当前会话标题 = 消息区首条 user 消息（商汤会话标题 = 首条提问）。

        读的是**当前已渲染的消息区**（同步渲染，不依赖侧边栏懒加载），
        所以窗口 off-screen 也能拿到。
        """
        els = self.page.locator(self._USER_MSG)
        n = await els.count()
        if n == 0:
            return ""
        return (await els.first.inner_text()).strip()

    async def _wait_history_rendered(self) -> None:
        """等会话切换后消息区渲染出内容（事件驱动，不猜时间）。"""
        sel = self.p.message_list_selector
        if not sel:
            return
        els = self.page.locator(sel)
        for _ in range(10):  # 最多 ~10s
            n = await els.count()
            if n > 0:
                for i in range(min(n, 10)):
                    try:
                        txt = await els.nth(i).inner_text()
                        if txt and txt.strip():
                            return
                    except Exception:  # noqa: BLE001
                        continue
            await asyncio.sleep(1.0)

    #: 首条提问文本 = 商汤会话标题（平台行为：侧边栏标题 = 首条用户提问）。
    #: 不靠侧边栏读标题（要等 ~6s 加载），直接用提问文本当会话标识。
    _first_prompt: str = ""

    async def set_model(self, model: str | None) -> None:
        """商汤模型切换：**两步**（点开下拉 → 选模型项），不是 tab 单步。

        商汤模型在顶部下拉（SenseNova-V6.5-Pro），通用 set_model 只点一次
        定位不到（下拉没开）。这里先点开 models.selector，再点 item_selector 项。
        """
        if not model:
            return
        mcfg = self.p.models or {}
        if not mcfg:
            return
        # 已是目标模型就跳过：点开下拉会干扰当前会话（商汤切换模型会重置会话视图）
        cur = self.page.locator('[class*="ModelSelector_text__"]').first
        if await cur.count() > 0 and model in (await cur.inner_text()):
            return
        # ① 点开下拉
        drop_sel = mcfg.get("selector", "")
        drop = self.page.locator(drop_sel).first
        if await drop.count() == 0:
            raise SelectorError(
                f"平台 {self.p.key} 模型下拉未出现: {drop_sel!r}")
        # 点开 → 选模型项，连续点击不能被别的平台的点击插断（坐标覆盖）
        async with _input_guard():
            await drop.click()
            await self.page.wait_for_timeout(400)
            # ② 点模型项（文本匹配，含 "SenseNova-V6.5-Pro"）
            item_sel = mcfg.get("item_selector", "")
            if not item_sel:
                raise SelectorError(
                    f"平台 {self.p.key} 没配模型项选择器 item_selector")
            item = self.page.locator(f"{item_sel}:has-text('{model}')").first
            if await item.count() == 0:
                raise SelectorError(
                    f"平台 {self.p.key} 未找到模型项「{model}」: {item_sel!r}")
            await item.click()
            await self.page.wait_for_timeout(600)

    async def set_options(self, options: dict | None) -> None:
        """商汤选项开关（深度思考/联网）：点 `[class*='chatTypeSelector']` 对应项。

        选项是页面级 toggle，不是会话级。默认状态 = 页面默认（关），
        options 传空就跳过（用默认）。未维护的选项（视频理解）已在 mcp 层报错，到不了这里。
        """
        if not options:
            return
        opt_cfg = self.p.options or {}
        for name, val in options.items():
            if str(val) != "开":
                continue  # 商汤页面默认是「关」，目标「关」无需动作
            cfg = opt_cfg.get(name) or {}
            sel = cfg.get("selector") or ""
            if not sel:
                continue  # 未维护/无 selector（视频理解）→ 跳过
            loc = self.page.locator(sel).first
            if await loc.count() == 0:
                raise SelectorError(
                    f"平台 {self.p.key} 选项「{name}」开关未出现: {sel!r}")
            async with _input_guard():
                await loc.click()  # 默认关 → 点一次 = 开
            await self.page.wait_for_timeout(400)
            # 商汤「联网」点击会弹出说明浮层（ant-popover-open），
            # 不关会挡住后续交互（续接点侧边栏被浮层挡 → 超时）。Esc 关闭。
            try:
                await self.page.keyboard.press("Escape")
                await self.page.wait_for_timeout(200)
            except Exception:  # noqa: BLE001 - Esc 关浮层失败不阻断
                pass

    async def new_chat(self) -> None:
        await super().new_chat()
        self._first_prompt = ""
        # 商汤新会话是异步清空消息区：等它清空（旧消息消失），
        # 否则偶发下 wait_answer 读到旧会话内容 → 返回旧回答。
        await self._wait_new_chat_empty()

    async def _wait_new_chat_empty(self, timeout: float = 10.0) -> None:
        """等新会话消息区清空（商汤 new_chat 后旧消息异步移除）。"""
        sel = self.p.message_list_selector or "[class*=\"content_msg-container\"]"
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            n = await self.page.locator(sel).count()
            # 消息区项数 <= 1（只剩占位/空）视为新会话
            if n <= 1:
                txt = await self.page.evaluate(f"() => {{ const e=document.querySelector({json.dumps(sel)}); return e? (e.innerText||'').trim():''; }}")
                if not txt:
                    return
            await asyncio.sleep(0.5)

    async def send(self, prompt: str) -> None:
        if not self._first_prompt:
            self._first_prompt = (prompt or "").strip()
        await super().send(prompt)

    async def current_cid(self) -> str:
        """会话标识 = 首条提问文本（= 侧边栏标题）。秒出，不等侧边栏加载。"""
        if self._first_prompt:
            return self._first_prompt
        # 未通过本驱动提问（如直接 resume 进来）→ 读侧边栏顶部标题
        titles = await self._visible_titles()
        return titles[0] if titles else ""

    async def goto_session(self, url: str) -> None:
        # 商汤不认 URL 会话定位；若主流程按 url 进来，退化为找最新会话
        titles = await self._visible_titles()
        if titles:
            await self._click_title(titles[0])
