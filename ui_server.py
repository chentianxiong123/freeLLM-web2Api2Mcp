"""自建 Web 后台 —— AIweb2mcp 控制台（网页版 LLM → MCP 控制面）。

基于 WebLLMRelay 核心层（webllmrelay 包）重建的简洁 UI，自己控制：

- 查看平台（列表 / 登录态 / 已验证 / 可用浏览器）
- 登录平台（起 login_worker 弹「系统 Chrome」登录窗口，人工登录）
- 检测登录态 / 测试调用（复用核心层 providers）
- 切换浏览器（chrome / msedge，均复用本机不下载）

用法：
    python ui_server.py                 # 默认 0.0.0.0:8789
    python ui_server.py --port 8789     # 单端口：/mcp 给 MCP 下游，/ 给管理台
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core import ask
from core import archive as tutor_archive
from core import cookies
from core import login as tutor_login
from core.login_gate import login_active
from core import sessions
from core import tasks
from core.task_gate import TaskGateError
from core.scheduler import scheduler
from core.config import (
    ROOT,
    drop_platform_model,
    get_browser,
    get_cdp_url,
    get_interval,
    get_mode,
    get_headless,
    get_timeout,
    get_host,
    get_port,
    get_notify,
    get_notify_flags,
    set_notify_flags,
    get_max_log,
    get_theme,
    get_language,
    _settings,
    _save_settings,
    platform_models,
    rename_platform_model,
    save_platform_models,
    set_browser,
    set_cdp_url,
    set_headless,
    set_interval,
    set_timeout,
    set_mode,
    set_notify,
    set_notify_flags,
    set_max_log,
    set_theme,
    set_language,
    get_password,
    set_password,
    get_ip_whitelist,
    set_ip_whitelist,
    load_providers,
)

app = FastAPI(title="AIweb2mcp 控制台")

# 单端口双功能：/mcp 给 MCP 下游（跨机可用），其余给管理台
# 避免多开端口（8787/8788/8789 会撞），MCP 与 UI 共享同一进程/hub/会话
from contextlib import asynccontextmanager  # noqa: E402

from core.mcp import mcp as mcp_server  # noqa: E402

_mcp_app = mcp_server.streamable_http_app(
    streamable_http_path="/", stateless_http=False
)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # MCP session manager 的 task group 靠 lifespan 初始化（mount 子 app 不会自动跑）
    async with _mcp_app.router.lifespan_context(_mcp_app):
        # 种子 → 工作副本（登录态软链回种子；垃圾留在副本，用完即删）
        from core.profile_seed import prepare_work
        w = prepare_work()
        print(f"[profile] 工作副本就绪: {w}（登录态软链回种子）", flush=True)
        yield
        # 服务关闭时删工作副本
        from core.profile_seed import discard_work
        discard_work()
        print("[profile] 工作副本已删，种子保留登录态", flush=True)


app = FastAPI(title="AIweb2mcp 控制台", lifespan=_lifespan)
app.mount("/mcp", _mcp_app, name="mcp")


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    """访问密码：settings.password 非空时，/api/* 和 /mcp/* 需 Bearer 密码。

    静态资源（/assets/*、/）和 /api/login 放行，否则页面都打不开。
    """
    from core.config import get_password
    password = get_password()
    path = request.url.path
    if password and (path.startswith("/api/") or path.startswith("/mcp/")) \
            and path != "/api/login":
        auth = request.headers.get("authorization", "")
        supplied = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if supplied != password:
            return JSONResponse({"error": "需要访问密码（Authorization: Bearer <password>）"},
                                status_code=401)
    return await call_next(request)


@app.post("/api/login")
def api_login(req: dict) -> dict:
    """校验密码；成功返回 ok，前端存 localStorage。"""
    from core.config import get_password
    password = get_password()
    if not password or req.get("password") == password:
        return {"ok": True}
    return JSONResponse({"ok": False}, status_code=401)


@app.middleware("http")
async def log_mcp_session(request: Request, call_next):
    """记录 MCP 请求的 session-id + token。

    用途：确认客户端多个对话窗口是否各自独立 initialize（session-id 各不同）。
    这决定能否用 (token, session-id) 双层键隔离对话；若所有窗口共享一个
    session-id，就隔离不了。
    """
    if request.url.path.startswith("/mcp"):
        sid = request.headers.get("mcp-session-id", "-")
        auth = request.headers.get("authorization", "-")
        name = request.headers.get("x-consumer", "-")
        print(
            f"[mcp] {request.method} {request.url.path} "
            f"session={sid} token={auth[:24]} name={name}",
            flush=True,
        )
    return await call_next(request)

# 前端：优先托管 React 构建产物（web/dist），存在则 SPA；否则回退内置 HTML
WEB_DIST = ROOT / "web" / "dist"
_web_assets = WEB_DIST / "assets"
if _web_assets.exists():
    app.mount("/assets", StaticFiles(directory=str(_web_assets)), name="assets")

# ---------------------------------------------------------------------------
# 模型
# ---------------------------------------------------------------------------


class AskReq(BaseModel):
    platform: str
    prompt: str
    conversation_id: str = ""
    consumer: str = ""


class EnabledReq(BaseModel):
    platform: str
    enabled: bool


class SubmitReq(BaseModel):
    platform: str
    prompt: str
    conversation_id: str = ""
    consumer: str = ""


class BrowserReq(BaseModel):
    value: str


class SettingsReq(BaseModel):
    mode: str = ""
    cdp: str = ""
    min_interval: float | None = None
    max_interval: float | None = None
    timeout: float | None = None
    host: str = ""
    port: int | None = None
    notify: bool | None = None
    notify_flags: dict | None = None
    max_log: int | None = None
    theme: str = ""
    language: str = ""
    password: str | None = None
    ip_whitelist: str | None = None
    headless: bool | None = None


# ---------------------------------------------------------------------------
# 页面
# ---------------------------------------------------------------------------

HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AIweb2mcp 控制台</title>
<style>
  :root { --bg:#0f1115; --card:#171a21; --line:#2a2f3a; --tx:#e6e8ee; --mut:#8b93a3;
          --ok:#2fbf71; --warn:#e6a23c; --err:#e35d5d; --acc:#4a8cff; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:ui-sans-serif,system-ui,"Segoe UI",sans-serif; background:var(--bg); color:var(--tx); }
  header { padding:20px 28px; border-bottom:1px solid var(--line); display:flex; align-items:center; gap:16px; }
  header h1 { font-size:18px; margin:0; }
  header .sub { color:var(--mut); font-size:13px; }
  main { max-width:1100px; margin:24px auto; padding:0 20px; }
  .bar { display:flex; align-items:center; gap:12px; flex-wrap:wrap; margin-bottom:18px; }
  .bar select, .bar button { background:var(--card); color:var(--tx); border:1px solid var(--line);
          border-radius:8px; padding:8px 14px; font-size:14px; cursor:pointer; }
  .bar button:hover { border-color:var(--acc); }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(320px,1fr)); gap:16px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:16px; }
  .card h3 { margin:0 0 4px; font-size:16px; }
  .card .url { color:var(--mut); font-size:12px; word-break:break-all; margin-bottom:10px; }
  .badges { display:flex; gap:8px; margin-bottom:12px; flex-wrap:wrap; }
  .badge { font-size:12px; padding:3px 10px; border-radius:99px; }
  .badge.ok { background:rgba(47,191,113,.15); color:var(--ok); }
  .badge.no { background:rgba(139,147,163,.15); color:var(--mut); }
  .badge.warn { background:rgba(230,162,60,.15); color:var(--warn); }
  .ops { display:flex; gap:8px; flex-wrap:wrap; }
  .ops button { background:var(--card); color:var(--tx); border:1px solid var(--line);
          border-radius:8px; padding:7px 12px; font-size:13px; cursor:pointer; }
  .ops button:hover { border-color:var(--acc); }
  .ask { margin-top:14px; border-top:1px solid var(--line); padding-top:12px; }
  .ask textarea { width:100%; min-height:56px; background:var(--bg); color:var(--tx);
          border:1px solid var(--line); border-radius:8px; padding:8px; font-size:13px; resize:vertical; }
  .ask .row { display:flex; gap:8px; margin-top:8px; align-items:center; }
  .ask .row input { flex:1; background:var(--bg); color:var(--tx); border:1px solid var(--line);
          border-radius:8px; padding:7px 10px; font-size:13px; }
  .ask .ans { margin-top:8px; background:var(--bg); border:1px solid var(--line); border-radius:8px;
          padding:10px; font-size:13px; white-space:pre-wrap; max-height:180px; overflow:auto; color:var(--mut); }
  .ask .ans.show { color:var(--tx); }
  .log { margin-top:10px; font-size:12px; color:var(--mut); }
  footer { text-align:center; color:var(--mut); font-size:12px; padding:24px; }
</style>
</head>
<body>
<header>
  <h1>🧑‍🏫 AIweb2mcp 控制台</h1>
  <span class="sub">核心层 = WebLLMRelay（AGPL-3.0）· 浏览器复用本机不下载</span>
</header>
<main>
  <div class="bar">
    <label style="font-size:14px;color:var(--mut)">浏览器</label>
    <select id="browser"></select>
    <button onclick="setBrowser()">切换</button>
    <span id="browserInfo" style="font-size:13px;color:var(--mut)"></span>
  </div>
  <div class="card" style="margin-bottom:18px">
    <h3 style="font-size:14px;margin:0 0 10px">⚙️ 运行模式（风控）</h3>
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
      <select id="mode">
        <option value="persistent">persistent（自带profile，登录一次复用）</option>
        <option value="cdp">cdp（连真浏览器，风控最小）</option>
      </select>
      <input id="cdp" placeholder="CDP地址 http://127.0.0.1:9222" style="width:230px;background:var(--bg);color:var(--tx);border:1px solid var(--line);border-radius:8px;padding:7px 10px;font-size:13px">
      <input id="minInt" type="number" step="0.5" style="width:68px;background:var(--bg);color:var(--tx);border:1px solid var(--line);border-radius:8px;padding:7px;font-size:13px" title="最小间隔秒">
      <span style="color:var(--mut);font-size:12px">~</span>
      <input id="maxInt" type="number" step="0.5" style="width:68px;background:var(--bg);color:var(--tx);border:1px solid var(--line);border-radius:8px;padding:7px;font-size:13px" title="最大间隔秒">
      <span style="color:var(--mut);font-size:12px">秒(提问间隔)</span>
      <button onclick="saveSettings()">保存</button>
      <button onclick="exportState()">导出登录态</button>
      <button onclick="importState()">导入登录态</button>
      <button onclick="runHealthCheck()">🔎 一键健康检查</button>
    </div>
  </div>
  <div class="grid" id="grid"><div class="card">加载中…</div></div>
</main>
<footer>AIweb2mcp 控制台 · MCP 控制面 · 仅管理不承载对话</footer>

<script>
let PLATS = [];
async function j(url, opt) {
  const r = await fetch(url, opt);
  if (!r.ok) throw new Error((await r.text()).slice(0,200) || r.status);
  return r.json();
}
async function toggleEnabled(key, btn) {
  const on = btn.textContent.includes('启用');
  await j('/api/enabled', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({platform:key, enabled:on})});
  refresh();
}
async function refresh() {
  const d = await j('/api/platforms');
  PLATS = d;
  const grid = document.getElementById('grid');
  grid.innerHTML = d.map(p => `
    <div class="card">
      <h3>${p.name} <span style="color:var(--mut);font-size:12px">${p.key}</span></h3>
      <div class="url">${p.url}</div>
      <div class="badges">
        <span class="badge ${p.enabled ? 'ok' : 'no'}">${p.enabled ? '🟢 启用' : '🔴 停用'}</span>
        <span class="badge ${p.logged_in ? 'ok' : 'no'}">${p.logged_in ? '✅ 已登录' : '⬜ 未登录'}</span>
      </div>
      <div class="ops">
        <button onclick="toggleEnabled('${p.key}',this)">${p.enabled ? '⏸ 停用' : '▶ 启用'}</button>
        <button onclick="login('${p.key}')">🔑 登录</button>
        <button onclick="check('${p.key}',this)">🔍 检测</button>
      </div>
      <div class="ask">
        <textarea placeholder="测试提示词，如：帮我搜一下最近的大模型新闻"></textarea>
        <div class="row">
          <input placeholder="conversation_id（续聊，可空）">
          <button onclick="ask('${p.key}',this)">▶ 提问</button>
        </div>
        <div class="ans"></div>
      </div>
      <div class="log"></div>
    </div>`).join('');
  await loadBrowser();
  await loadSettings();
}
async function loadBrowser() {
  const b = await j('/api/browser');
  const sel = document.getElementById('browser');
  sel.innerHTML = b.available.map(v => `<option value="${v}" ${v===b.current?'selected':''}>${v}</option>`).join('');
  document.getElementById('browserInfo').textContent = '当前: ' + b.current;
}
async function setBrowser() {
  const v = document.getElementById('browser').value;
  await j('/api/browser', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({value:v})});
  await loadBrowser();
  alert('已切换浏览器为 ' + v + '（复用本机，不下载）');
}
async function loadSettings() {
  const s = await j('/api/settings');
  document.getElementById('mode').value = s.mode;
  document.getElementById('cdp').value = s.cdp || '';
  document.getElementById('minInt').value = s.min_interval;
  document.getElementById('maxInt').value = s.max_interval;
}
async function saveSettings() {
  const body = {
    mode: document.getElementById('mode').value,
    cdp: document.getElementById('cdp').value.trim(),
    min_interval: parseFloat(document.getElementById('minInt').value),
    max_interval: parseFloat(document.getElementById('maxInt').value)
  };
  const s = await j('/api/settings', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  alert('已保存：模式=' + s.mode + ' 间隔=' + s.min_interval + '~' + s.max_interval + 's');
}
async function exportState() {
  try {
    const r = await j('/api/state/export', {method:'POST'});
    alert('登录态已导出: ' + r.path);
  } catch(e) { alert('导出失败: ' + e.message); }
}
async function importState() {
  try {
    const r = await j('/api/state/import', {method:'POST'});
    alert('已注入 ' + r.count + ' 个 cookie');
  } catch(e) { alert('导入失败: ' + e.message); }
}
async function runHealthCheck() {
  if (!confirm('全自动健康检查：连浏览器检测所有平台登录态（约30-60s）？')) return;
  try {
    const r = await j('/api/check_all', {method:'POST'});
    const ok = r.ok.map(x => x.name).join('、') || '无';
    const need = r.need.map(x => x.name).join('、') || '无';
    alert('✅ 已登录: ' + ok + '\\n⬜ 需登录: ' + need);
  } catch(e) { alert('检查失败: ' + e.message); }
  refresh();
}
async function login(key) {
  await j('/api/login/start?key=' + key, {method:'POST'});
  alert('已打开 ' + key + ' 登录窗口（系统 Chrome）。登录完关闭窗口，再点「检测」。');
}
async function check(key, btn) {
  btn.disabled = true; btn.textContent = '检测中…';
  try {
    const r = await j('/api/login/check?key=' + key, {method:'POST'});
    alert(r.logged_in ? key + ' 已登录 ✅' : key + ' 未登录 ⬜');
  } catch(e) { alert('检测失败: ' + e.message); }
  btn.disabled = false; btn.textContent = '🔍 检测';
  refresh();
}
async function ask(key, btn) {
  const card = btn.closest('.card');
  const prompt = card.querySelector('textarea').value.trim();
  const cid = card.querySelector('input').value.trim();
  const ans = card.querySelector('.ans');
  const log = card.querySelector('.log');
  if (!prompt) { alert('先填测试提示词'); return; }
  btn.disabled = true; btn.textContent = '提问中…'; ans.textContent = '⏳ 提交…'; ans.classList.remove('show');
  try {
    // 并发靠轮询：提交返回 task_id，客户端轮询结果（服务端严格串行）
    const r = await j('/api/ask/submit', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({platform:key, prompt, conversation_id:cid})});
    const tid = r.task_id;
    for (let i=0; i<120; i++) {
      await new Promise(res=>setTimeout(res,2000));
      const t = await j('/api/task/'+tid);
      if (t.status==='done') {
        ans.textContent = t.result?.answer || '(空)'; ans.classList.add('show');
        log.textContent = '平台: ' + (t.result?.platform||'-') + ' · cid: ' + (t.result?.conversation_id||'-') + ' · 完成';
        break;
      }
      if (t.status==='error') { ans.textContent = '❌ ' + t.error; ans.classList.add('show'); log.textContent='失败'; break; }
      ans.textContent = '⏳ ' + t.status + '…';
    }
  } catch(e) {
    ans.textContent = '❌ ' + e.message; ans.classList.add('show');
  }
  btn.disabled = false; btn.textContent = '▶ 提问';
}
refresh();
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    # 若 React 构建产物存在，托管 dist/index.html（SPA）；否则回退内置 HTML
    idx = WEB_DIST / "index.html"
    if idx.exists():
        return idx.read_text(encoding="utf-8")
    return HTML


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@app.post("/api/enabled")
def api_set_enabled(req: EnabledReq) -> dict:
    """供应商启停开关。"""
    return ask.set_enabled(req.platform, req.enabled)


@app.get("/api/platforms")
def api_platforms() -> list[dict]:
    return ask.list_llms()


@app.get("/api/platforms/models")
def api_platform_models() -> dict:
    """所有平台支持的模式（模型）清单：{平台key: [模式名, ...]}。"""
    return {k: platform_models(k)["list"] for k in load_providers()}


@app.get("/api/platforms/{key}/models")
def api_get_models(key: str) -> dict:
    """某平台支持的模式（模型）配置。"""
    try:
        return platform_models(key)
    except KeyError as e:
        raise HTTPException(404, str(e))


class ModelsReq(BaseModel):
    # 字段名不能叫 list（会遮蔽内置类型），用 alias 保持前端 wire 格式 {"list": [...]}
    models_list: list[str] = Field(default_factory=list, alias="list")
    default: str = ""
    meta: dict = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


@app.post("/api/platforms/{key}/models")
def api_save_models(key: str, req: ModelsReq) -> dict:
    """保存某平台支持的模式（模型）配置。"""
    try:
        return save_platform_models(key, {"list": req.models_list, "default": req.default,
                                          "meta": req.meta})
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


class RenameModelReq(BaseModel):
    old: str
    new: str


@app.post("/api/platforms/{key}/models/rename")
def api_rename_model(key: str, req: RenameModelReq) -> dict:
    """重命名模式（同步修好引用它的服务绑定）。"""
    try:
        return rename_platform_model(key, req.old, req.new)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/platforms/{key}/models/{name}")
def api_drop_model(key: str, name: str) -> dict:
    """删除模式（正被服务引用时，引用改到该平台 default）。"""
    try:
        return drop_platform_model(key, name)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


AVAILABLE_BROWSERS = ["chrome", "msedge"]  # 系统浏览器（复用本机，不下载）


@app.get("/api/browser")
def api_browser() -> dict:
    return {"current": get_browser(), "available": AVAILABLE_BROWSERS}


@app.post("/api/browser")
def api_set_browser(req: BrowserReq) -> dict:
    set_browser(req.value)
    return {"current": get_browser(), "available": AVAILABLE_BROWSERS}


@app.get("/api/settings")
def api_settings() -> dict:
    lo, hi = get_interval()
    return {
        "mode": get_mode(),
        "browser": get_browser(),
        "cdp": get_cdp_url(),
        "min_interval": lo,
        "max_interval": hi,
        "timeout": get_timeout(),
        "headless": get_headless(),
        "host": get_host(),
        "port": get_port(),
        "notify": get_notify(),
        "notify_flags": get_notify_flags(),
        "max_log": get_max_log(),
        "theme": get_theme(),
        "language": get_language(),
        "password_set": bool(get_password()),  # 不回传明文，只回传是否已设置
        "ip_whitelist": ",".join(get_ip_whitelist()),
    }


@app.post("/api/settings")
def api_set_settings(req: SettingsReq) -> dict:
    if req.mode:
        set_mode(req.mode)
    if req.cdp != "":
        set_cdp_url(req.cdp)
    if req.min_interval is not None and req.max_interval is not None:
        set_interval(req.min_interval, req.max_interval)
    if req.timeout is not None:
        set_timeout(req.timeout)
    if req.headless is not None:
        set_headless(req.headless)
    if req.host:
        s = _settings(); s["host"] = req.host; _save_settings(s)
    if req.port is not None:
        s = _settings(); s["port"] = int(req.port); _save_settings(s)
    if req.notify is not None:
        set_notify(req.notify)
    if req.notify_flags is not None:
        set_notify_flags(req.notify_flags)
    if req.max_log is not None:
        set_max_log(req.max_log)
    if req.theme:
        set_theme(req.theme)
    if req.language:
        set_language(req.language)
    if req.password is not None:
        set_password(req.password)
    if req.ip_whitelist is not None:
        set_ip_whitelist(req.ip_whitelist)
    return api_settings()


@app.post("/api/state/export")
def api_export_state() -> dict:
    p = cookies.export_state()
    return {"ok": True, "path": p}


@app.post("/api/state/import")
def api_import_state() -> dict:
    n = cookies.import_state(str(cookies.DEFAULT_EXPORT))
    return {"ok": True, "count": n}


# ---------- 细颗粒度：per-platform 登录态面板 ----------


@app.get("/api/state/platforms")
def api_state_platforms() -> dict:
    """按平台归类当前 cookie（面板列表数据）。"""
    return {"ok": True, "platforms": list(cookies.platform_cookie_map().values())}


@app.post("/api/state/export-platform")
def api_export_platform(key: str) -> dict:
    return cookies.export_platform(key)


@app.post("/api/state/import-platform")
def api_import_platform(key: str) -> dict:
    try:
        n = cookies.import_platform(key)
        return {"ok": True, "count": n}
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}


class CookieDeleteReq(BaseModel):
    key: str
    name: str
    domain: str


@app.post("/api/state/cookie/delete")
def api_cookie_delete(req: CookieDeleteReq) -> dict:
    cookies.delete_cookie(req.key, req.name, req.domain)
    return {"ok": True}


class CookieAddReq(BaseModel):
    key: str
    name: str
    value: str
    domain: str
    path: str = "/"


@app.post("/api/state/cookie/add")
def api_cookie_add(req: CookieAddReq) -> dict:
    cookies.add_cookie(req.key, req.name, req.value, req.domain, req.path)
    return {"ok": True}


# ---------- Cookie 保险箱：单平台多账号命名快照 + 替换式切换 ----------


class VaultReq(BaseModel):
    key: str
    name: str
    ok: bool = True


@app.post("/api/state/vault/save")
def api_vault_save(req: VaultReq) -> dict:
    return cookies.vault_save(req.key, req.name)


@app.get("/api/state/vault/list")
def api_vault_list(key: str) -> dict:
    return cookies.vault_list(key)


@app.post("/api/state/vault/switch")
def api_vault_switch(req: VaultReq) -> dict:
    try:
        return cookies.vault_switch(req.key, req.name)
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}


@app.post("/api/state/vault/delete")
def api_vault_delete(req: VaultReq) -> dict:
    try:
        return cookies.vault_delete(req.key, req.name)
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}


@app.post("/api/login/start")
def api_login_start(key: str, mode: str = "login") -> dict:
    """起 login_worker 子进程，弹「系统 Chrome」登录窗口。

    服务浏览器活着 → 409 拒绝：两个 Chrome 抢同一个 profile 会互杀。
    用户须先关服务浏览器（面板上的「关闭浏览器」按钮）。
    """
    from core.hub import BrowserHub
    from core.task_gate import TaskGateError
    st = BrowserHub.instance().status()
    if st["running"]:
        raise HTTPException(
            status_code=409,
            detail="服务浏览器正在运行，禁止开登录窗口（两者用同一个 profile，会互杀）。"
                  "请先在面板右上角点「关闭浏览器」。",
        )
    if login_active():
        raise HTTPException(status_code=409, detail="登录窗口已开着。")
    return tutor_login.start_login(key, mode)


@app.post("/api/login/check")
async def api_login_check(key: str) -> dict:
    """登录态检测（inspect 类任务）。

    改走 hub（复用常驻浏览器 + 独立辅助页 login:<key>），不再起同步
    BrowserSession 另开 Chrome 抢 profile。必须 async def：与 hub 同 event
    loop（sync def 会另开 loop，撞 asyncio.Lock 的 loop 绑定）。
    闸门：与问答/归档互斥——同一时间只允许一类任务。冲突时返回 409 + 原因。
    """
    from core.hub import BrowserHub
    from core.task_gate import TaskGateError, gate
    try:
        gate.acquire_inspect()
    except TaskGateError as e:
        raise HTTPException(status_code=409, detail=str(e))
    try:
        r = await BrowserHub.instance().check_login(key)
    except TaskGateError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:  # noqa: BLE001 - 单平台检测失败不 500，返回未登录
        return {"key": key, "logged_in": False,
                "name": get_provider(key).name, "error": str(e)[:120]}
    finally:
        gate.release_inspect()
    # 持久化登录态
    s = ask._state()
    s["login"][key] = r["logged_in"]
    ask._save(s)
    return r


@app.post("/api/ask")
def api_ask(req: AskReq) -> dict:
    return ask.ask_llm(req.platform, req.prompt, req.conversation_id)


@app.post("/api/ask/submit")
def api_ask_submit(req: SubmitReq) -> dict:
    """提交提问任务：立即返回 task_id，后台串行执行，客户端轮询。"""
    return {"task_id": tasks.submit(req.platform, req.prompt, req.consumer)}


@app.get("/api/task/{tid}")
def api_task(tid: str) -> dict:
    """轮询任务状态：{status: pending/running/done/error, result, error}。"""
    t = tasks.get_task(tid)
    if t is None:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    return t


@app.post("/api/check_all")
async def api_check_all() -> dict:
    """全自动健康检查：遍历所有平台检测登录态（串行，逐个走闸门）。

    改走 hub（同 login/check）。async def 与 hub 同 loop。
    """
    from core.hub import BrowserHub
    from core.task_gate import TaskGateError, gate
    hub = BrowserHub.instance()
    results = []
    for key, p in load_providers().items():
        try:
            gate.acquire_inspect()
        except TaskGateError as e:
            results.append({"key": key, "name": p.name, "url": p.url,
                            "logged_in": False, "error": str(e)[:120]})
            continue
        try:
            r = await hub.check_login(key)
            logged = bool(r.get("logged_in"))
            s = ask._state()
            s["login"][key] = logged
            ask._save(s)
            results.append({"key": key, "name": p.name, "url": p.url,
                            "logged_in": logged})
        except Exception as e:  # noqa: BLE001 - 单平台失败不中断巡检
            results.append({"key": key, "name": p.name, "url": p.url,
                            "logged_in": False, "error": str(e)[:120]})
        finally:
            gate.release_inspect()
    return {
        "results": results,
        "ok": [r for r in results if r.get("logged_in")],
        "need": [r for r in results if not r.get("logged_in")],
    }


# ---------------------------------------------------------------------------
# 管理控制台 API：会话池 / 调度状态 / 任务日志
# ---------------------------------------------------------------------------


class SessionReq(BaseModel):
    consumer: str


# 后台打开任务引用集：create_task 返回的 task 若不被强引用，可能被 GC 提前回收
_OPEN_TASKS: set = set()


def _spawn_open(url: str, platform: str) -> None:
    """后台跑打开任务（不阻塞请求）；保留 task 引用防 GC。"""
    t = asyncio.get_running_loop().create_task(_open_session_bg(url, platform))
    _OPEN_TASKS.add(t)
    t.add_done_callback(lambda _t: _OPEN_TASKS.discard(_t))


@app.get("/api/sessions")
def api_sessions() -> list[dict]:
    """会话池列表（管理面板）。"""
    return sessions.pool.list()


@app.post("/api/sessions/delete")
def api_session_delete(req: SessionReq) -> dict:
    """删除一个会话（按 token）。只删会话池条目，账是历史事实不删。"""
    ok = sessions.pool.delete(req.consumer)
    return {"ok": ok}


@app.post("/api/sessions/open")
async def api_session_open(req: SessionReq) -> dict:
    """在浏览器里真正打开该会话。

    **试探性操作，不阻塞请求**：和探测登录一样，立即返回 202，
    导航在后台 task 里跑（goto 最长 45s 不能挂住 API，也不能破坏主线程）。
    async def：必须与 BrowserHub 同 event loop（sync def 会另开 loop，撞 asyncio.Lock 的 loop 绑定）。
    """
    entry = sessions.pool.get(req.consumer)
    url = (entry or {}).get("url") or ""
    if not url:
        raise HTTPException(status_code=404, detail="该会话没有存过 URL")

    _spawn_open(url, (entry or {}).get("platform") or "")
    return {"accepted": True, "url": url}


async def _open_session_bg(url: str, platform: str) -> None:
    """后台真正执行打开（失败只通知，不影响主流程）。"""
    try:
        from core.hub import BrowserHub

        await BrowserHub.instance().open_session(url)
    except Exception:  # noqa: BLE001 - 试探性操作，失败不阻断
        sysapi.notify(platform, False)


@app.get("/api/scheduler/status")
def api_scheduler_status() -> dict:
    """调度运行态：冷却中平台 + 会话规模 + 队列忙闲。"""
    st = scheduler.status()
    # 补上各平台登录态（面板用）
    plats = {p["key"]: p for p in ask.list_llms()}
    cooling = {}
    for k, v in st["cooling"].items():
        cooling[k] = {"remain": v, "name": plats.get(k, {}).get("name", k)}
    return {"cooling": cooling, "sessions": st["sessions"]}


@app.get("/api/tasks")
def api_tasks() -> list[dict]:
    """最近任务日志（管理面板）。"""
    return tasks.task_log()


# ---------------------------------------------------------------------------
# AIchat 归档（一个 session 一个 session 抓，导出 JSONL，含搜索记录）
# ---------------------------------------------------------------------------


class ArchiveStartReq(BaseModel):
    platform: str = ""
    tier: str = "human"      # human / normal / fast（节奏档位）
    limit: int = 0           # 0 = 不限


@app.exception_handler(TaskGateError)
async def _gate_error_handler(request: Request, exc: TaskGateError) -> JSONResponse:
    """闸门冲突统一返回 409 + 明确原因（不落到 500）。"""
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.post("/api/browser/stop")
async def api_browser_stop() -> dict:
    """关闭服务浏览器（用户要开登录窗口前先关它）。懒启动：下次用时自动再起。"""
    from core.hub import BrowserHub
    await BrowserHub.instance().close()
    return {"ok": True, "running": BrowserHub.instance().status()["running"]}


@app.get("/api/browser/status")
def api_browser_status() -> dict:
    """工作浏览器状态：是否在跑、模式、各平台页面 URL。"""
    from core.hub import BrowserHub
    return BrowserHub.instance().status()


@app.get("/api/gate/status")
def api_gate_status() -> dict:
    """全局任务闸门状态：idle / chat / archive / inspect。

    同一时间只允许一类任务（问答 / 归档 / 登录检测）——禁止两个一起用。
    """
    from core.task_gate import gate
    return gate.status()


@app.get("/api/archive/platforms")
def api_archive_platforms() -> dict:
    """已适配归档的平台 + 可用节奏档位。

    mock 平台（key 以 mock 开头）懒注册——遍历配置里的平台，mock 开头的
    触发 get_adapter 注册，这样归档面板能选到它们（不碰真上游）。
    """
    plats = list(tutor_archive.supported_platforms())
    for key in load_providers():
        if key.startswith("mock"):
            try:
                tutor_archive.get_adapter(key)  # 触发懒注册
                if key not in plats:
                    plats.append(key)
            except Exception:
                pass
    return {"platforms": plats, "tiers": list(tutor_archive.TIERS)}


@app.post("/api/archive/start")
async def api_archive_start(req: ArchiveStartReq) -> dict:
    """启动归档（后台任务，立即返回 job_id）。

    闸门：归档与问答/登录检测互斥——有别的任务在跑就直接报错，不排队。
    """
    from core.task_gate import TaskGateError
    try:
        return tutor_archive.archive_start(req.platform, req.tier, req.limit)
    except TaskGateError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/archive/status")
def api_archive_status(job_id: str = "") -> dict:
    """归档进度。"""
    return tutor_archive.archive_status(job_id)


@app.get("/api/archive/records")
def api_archive_records(platform: str = "", limit: int = 200, q: str = "") -> list[dict]:
    """归档记录列表（最新在前）。"""
    return tutor_archive.read_records(platform=platform or None, limit=limit, query=q)


@app.get("/api/archive/export")
def api_archive_export(platform: str = "", format: str = "jsonl") -> str:
    """导出归档（jsonl / json）。"""
    return tutor_archive.archive_export(platform=platform, fmt=format)


@app.get("/api/usage")
def api_usage() -> dict:
    """累计用量：调用数 / 字符数 / token 估算（按平台 + 总账）。"""
    return tasks.usage_stats()


# ---------------------------------------------------------------------------
# SPA fallback（前端 URL 路由：/sessions 等深链返回 index.html，由前端路由接管）
# ---------------------------------------------------------------------------


@app.get("/favicon.svg", include_in_schema=False)
def favicon_svg() -> FileResponse:
    """页签图标 SVG（现代浏览器）。"""
    f = WEB_DIST / "favicon.svg"
    if not f.exists():
        raise HTTPException(status_code=404)
    return FileResponse(f, media_type="image/svg+xml")


@app.get("/favicon.ico", include_in_schema=False)
def favicon_ico() -> FileResponse:
    """页签图标 ICO（老浏览器兜底）。"""
    f = WEB_DIST / "favicon.ico"
    if not f.exists():
        raise HTTPException(status_code=404)
    return FileResponse(f, media_type="image/x-icon")


@app.get("/{full_path:path}", response_class=HTMLResponse)
def spa_fallback(full_path: str) -> HTMLResponse:
    """前端 URL 路由的深链 fallback。

    已定义的 /api/*、/mcp、/assets 按注册顺序先匹配，这里只接前端路由深链。
    """
    if full_path.startswith(("api", "mcp", "assets")):
        raise HTTPException(status_code=404)
    idx = WEB_DIST / "index.html"
    if not idx.exists():
        raise HTTPException(status_code=404)
    return HTMLResponse(idx.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def main() -> None:
    import uvicorn

    from core.config import get_host, get_port
    parser = argparse.ArgumentParser(description="AIweb2mcp 控制台")
    parser.add_argument("--host", default=None, help="监听地址（默认读 settings.host）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认读 settings.port）")
    args = parser.parse_args()
    host = args.host or get_host()
    port = args.port or get_port()
    print(f"[AIweb2mcp] 监听 http://{host}:{port}  (mcp: /mcp/)", flush=True)
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
