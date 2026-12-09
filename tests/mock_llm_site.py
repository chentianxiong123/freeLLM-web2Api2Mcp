"""mock LLM 网站：仿 DeepSeek 界面，可多站并存。

**为什么做成真后端**：页面加载只发生一次，光看 HTTP 请求数证明不了
「同平台串行 / 跨平台并发」。所以提问走真实的 `POST /ask`：
服务器记录每个请求的 (start, end) 和并发峰值 → 测试能**证明**并发行为，
而不是靠猜。

多站并存：
    python tests/mock_llm_site.py 8899 mock-a        # 独立端口 = 独立 origin
    python tests/mock_llm_site.py 8898 mock-b        # 独立 localStorage/cookie

每个站一个端口 → 真实不同网站的效果（cookie/localStorage 完全隔离）。
路径变体仍然保留：/ds/（快）、/ds2/（慢 1.5s）、/ds3/anon/（未登录+验证码）。

统计端点：
    GET /stats → {site, requests, max_concurrent, in_flight, history:[{start,end,q,mode}]}
"""

from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HTML = r"""<!doctype html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__SITE__</title>
<style>
:root{--bg:#0d0d0f;--side:#131316;--card:#1c1c20;--line:#26262b;--fg:#e9e9ec;
--muted:#8a8a92}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:14px/1.6 -apple-system,"Segoe UI",system-ui,"PingFang SC",sans-serif}
#app{display:flex;height:100vh}
#sidebar{width:220px;flex:none;border-right:1px solid var(--line);padding:14px;
display:flex;flex-direction:column;background:var(--side)}
.logo{font-size:17px;font-weight:700;margin-bottom:14px}
.logo .site{font-size:11px;color:var(--muted);font-weight:400;margin-left:6px}
button{font-family:inherit}
#new-chat{background:var(--card);border:1px solid var(--line);color:var(--fg);
border-radius:9px;padding:8px 10px;cursor:pointer;text-align:left}
#session-list{flex:1;overflow:auto;margin-top:12px}
.session-item{padding:7px 9px;border-radius:8px;cursor:pointer;color:#c3c3c9;font-size:13px}
.session-item.active{background:var(--card);color:#fff}
.sess-date{color:#5f5f67;font-size:11px;margin:10px 0 4px}
#user-bar{display:flex;align-items:center;gap:7px;padding-top:10px;
border-top:1px solid var(--line);font-size:12px;color:var(--muted)}
#avatar{width:24px;height:24px;border-radius:50%;background:#3a5a8c;color:#fff;
display:flex;align-items:center;justify-content:center;font-size:12px}
#anon-bar{display:none;padding-top:10px}
#login-btn{width:100%;background:var(--card);border:1px solid var(--line);
color:var(--fg);border-radius:9px;padding:8px;cursor:pointer}
#main-col{flex:1;display:flex;flex-direction:column;min-width:0}
#content-row{flex:1;display:flex;overflow:hidden}
#messages{flex:1;overflow:auto;padding:26px 40px}
.user-msg{background:var(--card);padding:10px 15px;border-radius:14px;display:inline-block;
margin:10px 0;max-width:78%;line-height:1.6}
.ai-msg{margin:16px 0;line-height:1.75;font-size:15px}
/* 思考区：默认折叠，点开展开 */
.thinking{margin:0 0 14px}
.thinking-toggle{background:none;border:none;color:#9a9aa0;cursor:pointer;font-size:13px;
display:flex;align-items:center;gap:6px;padding:2px 0}
.thinking-toggle:hover{color:#cfe0ff}
.thinking-body{display:none;border-left:2px solid #3a3a40;padding:10px 0 10px 14px;margin-top:8px}
.thinking.open .thinking-body{display:block}
.thinking-body .think-search{color:#7aa2f7;font-size:13px;margin-bottom:6px;cursor:pointer}
.thinking-body .think-summary{font-size:13.5px;color:#c9c9cd;line-height:1.6}
.thinking-body .think-done{font-size:12px;color:#6eae7e;margin-top:6px}
/* 工具栏 */
.toolbar{color:#5c5c62;font-size:12px;letter-spacing:5px;margin-top:12px}
/* 答案下方「N 个网页」chip：点击展开搜索结果抽屉 */
.sources-trigger{display:inline-flex;align-items:center;gap:6px;margin-top:14px;
border:1px solid #2e2e33;border-radius:16px;padding:5px 14px;font-size:13px;color:#c9c9cd;
cursor:pointer;background:transparent}
.sources-trigger:hover{border-color:#4a4a52;color:#fff}
.sources-trigger .cnt{font-weight:600;color:#e8e8ec}
/* 搜索结果抽屉：默认隐藏，点「N 个网页」chip 才展开（对齐 DeepSeek 右侧面板） */
#sources-panel{position:fixed;top:0;right:0;bottom:0;width:520px;max-width:46vw;z-index:40;
background:var(--side);border-left:1px solid var(--line);display:none;flex-direction:column}
#sources-panel.open{display:flex}
.sources-head{display:flex;align-items:center;justify-content:space-between;
padding:14px 18px;border-bottom:1px solid var(--line);flex:none}
.sources-head h4{margin:0;font-size:15px;font-weight:600;color:var(--fg)}
.sources-close{background:none;border:none;color:var(--muted);font-size:20px;cursor:pointer;
line-height:1;padding:0 2px}
.sources-close:hover{color:var(--fg)}
#sources-list{flex:1;overflow:auto;padding:6px 18px 24px}
.source-item{padding:14px 0 16px;border-bottom:1px solid #242428}
.source-item:last-child{border-bottom:none}
.source-meta{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--muted);margin-bottom:6px}
.source-domain{color:#8fa8c8}
.source-sep{color:#4a4a50}
.source-index{margin-left:auto;min-width:20px;height:20px;padding:0 6px;border-radius:5px;
background:#2c2c31;color:#8a8a90;font-size:11.5px;line-height:20px;text-align:center}
.source-title{font-size:15px;font-weight:600;color:var(--fg);line-height:1.45;margin-bottom:6px}
.source-title a{color:inherit;text-decoration:none}
.source-title a:hover{color:#8ab4ff;text-decoration:underline}
.source-snippet{font-size:13.5px;color:#9a9aa0;line-height:1.6;
display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
#loading{padding:0 40px;color:var(--muted);font-size:13px}
#captcha{margin:0 40px;border:1px solid #b3403a;color:#e66;background:#2a1513;
border-radius:10px;padding:12px 16px}
#composer{margin:0 40px 14px;background:var(--card);border-radius:16px;padding:12px 16px 10px}
#input{min-height:46px;outline:none;font-size:14.5px;line-height:1.6;color:var(--fg)}
#input:empty:before{content:attr(data-ph);color:#76767c}
.modes{display:flex;gap:8px;margin-top:9px;align-items:center}
.mode-btn{display:inline-flex;align-items:center;gap:5px;border:1px solid #4a4a50;background:transparent;
color:#a9a9af;border-radius:14px;padding:4px 12px;font-size:12.5px;cursor:pointer}
.mode-btn.active{color:#8ab4ff;border-color:#3f5f96}
#send-btn{margin-left:auto;width:32px;height:32px;border-radius:50%;border:none;background:#4c7df0;
color:#fff;cursor:pointer;font-size:15px}
#send-btn.on{background:#4c7df0}
.disclaimer{text-align:center;color:#5c5c62;font-size:11.5px;padding:7px}
</style></head><body>
<div id="app">
  <aside id="sidebar">
    <div class="logo">deepseek<span class="site">__SITE__</span></div>
    <button id="new-chat">⊕ 开启新对话</button>
    <nav id="session-list"></nav>
    <div id="user-bar"><span id="avatar">Q</span><span id="user-email">203******[REDACTED]</span></div>
    <div id="anon-bar" style="display:none"><button id="login-btn">登录 / 注册</button></div>
  </aside>
  <div id="main-col">
    <div id="content-row">
      <div id="messages"></div>
    </div>
    <div id="sources-panel">
      <div class="sources-head">
        <h4>搜索结果</h4>
        <button class="sources-close" id="sources-close">✕</button>
      </div>
      <div id="sources-list"></div>
    </div>
    <div id="loading" class="typing" style="display:none">DeepSeek 正在思考…</div>
    <div id="composer">
      <div id="input" contenteditable="true" data-ph="给 DeepSeek 发送消息"></div>
      <div class="modes">
        <button class="mode-btn" data-model="深度思考">◎ 深度思考</button>
        <button class="mode-btn" data-model="智能搜索">🌐 智能搜索</button>
        <button id="send-btn">↑</button>
      </div>
    </div>
    <div class="disclaimer">内容由 AI 生成，请仔细甄别</div>
  </div>
</div>
<script>
const SITE='__SITE__';
const STORE='ds_sessions_'+SITE;      // 每站独立存储（多站并存不串）
const path = location.pathname;
const BASE = path.indexOf('/ds2/') >= 0 ? '/ds2/' : (path.indexOf('/ds3/anon/') >= 0 ? '/ds3/anon/' : '/ds/');
const ANON = path.indexOf('/ds3/anon/') >= 0;
let uuid = (path.match(/chat\/s\/([0-9a-f-]+)/)||[])[1];

function rid(){
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g,c=>{
    const r=Math.random()*16|0; return (c==='x'?r:(r&3|8)).toString(16);
  });
}
function all(){ try{ return JSON.parse(localStorage.getItem(STORE)||'{}'); }catch(e){ return {}; } }
function cur(){ if(!uuid) return null; const d=all(); return d[uuid] || null; }
function save(d){ localStorage.setItem(STORE, JSON.stringify(d)); }

if (ANON) {
  document.getElementById('user-bar').style.display='none';
  document.getElementById('anon-bar').style.display='block';
}
document.getElementById('login-btn').onclick = () => {
  let c = document.getElementById('captcha');
  if (!c) { c=document.createElement('div'); c.id='captcha'; c.textContent='⚠ 安全验证：请拖动滑块完成验证';
    document.getElementById('main-col').insertBefore(c, document.getElementById('composer')); }
};

// ---- 会话栏（昨天 / 7 天内 / 更早）----
function renderList(){
  const nav=document.getElementById('session-list'); nav.innerHTML='';
  const d=all(); const items=Object.keys(d).map(k=>({k:k,ts:d[k].ts||0,title:d[k].title||'新对话'}));
  items.sort((a,b)=>b.ts-a.ts);
  const now=Date.now(), groups=[['昨天',86400000],['7 天内',7*86400000],['更早',Infinity]];
  let gi=0;
  for(const g of groups){
    const sel=items.filter(x=>{
      const age=now-x.ts;
      if(g[0]==='昨天') return age<86400000;
      if(g[0]==='7 天内') return age>=86400000 && age<7*86400000;
      return age>=7*86400000;
    });
    if(!sel.length) continue;
    const h=document.createElement('div'); h.className='sess-date'; h.textContent=g[0]; nav.appendChild(h);
    for(const it of sel){
      const e=document.createElement('div'); e.className='session-item'+(it.k===uuid?' active':'');
      e.textContent=it.title;
      e.onclick=()=>{ location.href=BASE+'a/chat/s/'+it.k; };
      nav.appendChild(e);
    }
  }
}

// ---- 引用来源（模拟搜索到的 N 条结果）----
const SRC_DOMAINS=['Cntestec','安全内参','API7.ai','shuttleai.com','知乎','CSDN','掘金','docs.python.org',
                   'github.com','stackoverflow.com','cnblogs.com','juejin.cn'];
const SRC_TITLES=[
  'loading','Preventing API Scraping and Abuse: Identity, Behavioral Signals, and Rate Controls',
  'The ShuttleAI API Abuse System','稳定运行三个月后，我们验证了这版OpenAI风控术',
  '行为检测：设备标识符与风控实现','DeepSeek 联网搜索架构解析',
  'Prefix Caching 原理与实践','How Gateway Rate Limiting Works',
];
function genSources(query, n){
  const out=[];
  for(let i=0;i<n;i++){
    const d=SRC_DOMAINS[i%SRC_DOMAINS.length];
    const y=2026, mo=String((i%9)+1).padStart(2,'0'), dd=String((i*3%27)+1).padStart(2,'0');
    out.push({
      domain: d,
      url: 'https://'+d+'/page/'+i,
      title: SRC_TITLES[i%SRC_TITLES.length] + (i? '（'+query+' 相关）':''),
      snippet: '## 行为检测 主要指账号在调用系统时的会话特征与并发模式。设备标识符 (installation_id) 异常：' +
               '在4月6日的 commit 中，引入了 installation_id 作为设备的唯一硬标识。' +
               '这一段摘要用于估算检索注入长度，用于验证 ' + query + ' 的相关资料。',
      date: y+'/'+mo+'/'+dd,
    });
  }
  return out;
}

// ---- 渲染思考区 + 结果区 + 引用来源 ----
function renderAI(box, msg){
  const d=document.createElement('div'); d.className='ai-msg';

  // 思考区（默认折叠：「思考了 N 秒 ▾」）
  const tb=document.createElement('div'); tb.className='thinking';
  const sec = 5 + (msg.thinking ? Math.min(15, msg.thinking.length%11) : 8);
  const toggle=document.createElement('button'); toggle.className='thinking-toggle';
  toggle.textContent='思考了 '+sec+' 秒 ▾';
  const body=document.createElement('div'); body.className='thinking-body';
  body.innerHTML =
    '<div class="think-search">搜索 "'+msg.query+'"</div>' +
    '<div class="think-summary">'+msg.thinking+'</div>' +
    '<div class="think-done">完成</div>';
  tb.appendChild(toggle); tb.appendChild(body);
  toggle.onclick=()=>tb.classList.toggle('open');
  d.appendChild(tb);

  // 结果区（回答正文）——用 markdown-body 包裹，模拟秘塔多轮时
  // 页面有多个独立答案节点（旧答案 + 新答案共存）的真实形态
  const p=document.createElement('div'); p.className='answer-text'; p.textContent=msg.answer;
  const md=document.createElement('div'); md.className='markdown-body'; md.appendChild(p);
  d.appendChild(md);

  // 「N 个网页」chip：点击展开右侧搜索结果抽屉（对齐 DeepSeek）
  if(msg.sourcesLen){
    const chip=document.createElement('div'); chip.className='sources-trigger';
    chip.innerHTML='<span>🔗</span><span class="cnt">'+msg.sourcesLen+'</span><span>个网页</span>';
    chip.onclick=()=>{
      const panel=document.getElementById('sources-panel');
      panel.classList.add('open');
      const c=cur();
      if(c) renderSources(c.sources);
    };
    d.appendChild(chip);
  }

  // 工具栏
  const tl=document.createElement('div'); tl.className='toolbar';
  tl.textContent='⧉  ↻  👍  👎  🔊  ➦  📋';
  d.appendChild(tl);
  box.appendChild(d);
}

function renderSources(list){
  const el=document.getElementById('sources-list');
  el.innerHTML='';
  (list||[]).forEach((s,i)=>{
    const it=document.createElement('div'); it.className='source-item';
    it.innerHTML =
      '<div class="source-meta">' +
        '<span>🔗</span>' +
        '<span class="source-domain">'+s.domain+'</span>' +
        '<span class="source-sep">|</span>' +
        '<span class="source-date">'+s.date+'</span>' +
        '<span class="source-index">'+(i+1)+'</span>' +
      '</div>' +
      '<div class="source-title"><a href="'+s.url+'">'+s.title+'</a></div>' +
      '<div class="source-snippet">'+s.snippet+'</div>';
    el.appendChild(it);
  });
}

function render(){
  const c=cur();
  const box=document.getElementById('messages');
  box.innerHTML='';
  if(!c) return;
  for(const m of c.msgs){
    if(m.role==='user'){
      const d=document.createElement('div'); d.className='user-msg'; d.textContent=m.text;
      box.appendChild(d);
    }else{
      renderAI(box, m);
    }
  }
  box.parentElement.scrollTop=box.parentElement.scrollHeight;
}

document.getElementById('sources-close').onclick = () => {
  document.getElementById('sources-panel').classList.remove('open');
};

const input=document.getElementById('input');
const sendBtn=document.getElementById('send-btn');
function refreshSend(){ sendBtn.classList.toggle('on', !!(input.textContent||'').trim()); }
input.addEventListener('input', refreshSend);

let currentMode='智能搜索';
document.querySelectorAll('.mode-btn').forEach(b=>{
  b.onclick=()=>{
    document.querySelectorAll('.mode-btn').forEach(x=>x.classList.toggle('active', x===b));
    currentMode=b.dataset.model;
  };
});

function showTyping(){
  document.querySelectorAll('#loading, .typing').forEach(n=>n.remove());
  const l=document.createElement('div'); l.id='loading'; l.className='typing';
  l.textContent='DeepSeek 正在思考…';
  document.getElementById('main-col').insertBefore(l, document.getElementById('composer'));
}
function submit(){
  const text=(input.textContent||'').trim();
  if(!text) return;
  input.textContent='';
  refreshSend();
  const store=all();
  if(!uuid) uuid=rid();
  if(!store[uuid]) store[uuid]={title:text.slice(0,12), ts:Date.now(), msgs:[], sources:[]};
  store[uuid].msgs.push({role:'user', text});
  save(store);
  const _qs = location.search || '';  // 保留 ?captcha=1 等参数（pushState 不能丢）
  history.pushState(null,'',BASE+'a/chat/s/'+uuid+_qs);
  renderList();
  render();
  // askCount 持久化：续接时页面重载会重置 JS 变量，必须从 localStorage 恢复
  let askCount = parseInt(localStorage.getItem('ds_askcount_' + SITE) || '0', 10) || 0;
  askCount++;
  localStorage.setItem('ds_askcount_' + SITE, String(askCount));
  if (askCount>=2 && location.search.indexOf('captcha=1')>=0) {
    let c=document.getElementById('captcha');
    if(!c){ c=document.createElement('div'); c.id='captcha'; c.textContent='⚠ 安全验证：请拖动滑块完成验证';
      document.getElementById('main-col').insertBefore(c, document.getElementById('composer')); }
  }
  const n = 5 + (text.length % 11);           // 搜索到的条数
  const sources = genSources(text, n);
  const thinking = '搜索到'+n+'条结果。'+text+' 的核心是系统与环境相互作用后，' +
                  '特性慢慢消失，变成日常看到的经典状态，这个过程是理解两者的关键。';

  showTyping();
  // **提问走真实后端**：服务器记录 (start,end) 与并发峰值 → 证明并发行为
  fetch('/ask', {method:'POST', headers:{'Content-Type':'application/json'},
                 body:JSON.stringify({q:text, mode:currentMode, path:location.pathname, sid:uuid})})
    .then(r=>r.json())
    .then(d=>{
      document.querySelectorAll('#loading, .typing').forEach(n=>n.remove());
      const dd=all();
      const s=dd[uuid];
      if(s){
        s.msgs.push({role:'ai', thinking:thinking, answer:d.answer,
                     query:text, sourcesLen:n});
        s.sources=sources;
        save(dd); render();
      }
    })
    .catch(()=>{
      document.querySelectorAll('#loading, .typing').forEach(n=>n.remove());
    });
}
sendBtn.onclick=submit;
input.addEventListener('keydown',e=>{
  if(e.key==='Enter' && !e.shiftKey){ e.preventDefault(); submit(); }
});
document.getElementById('new-chat').onclick=()=>{ uuid=rid(); location.href=BASE; };
if (!uuid) uuid=rid();
renderList();
render();
</script></body></html>"""




# ---- 归档：服务端会话存储（秘塔同格式）----
# 原来 sources/thinking 只在前端 localStorage，服务端 /ask 拿不到 → 归档 API 无数据。
# 现在服务端也生成一份并按 session 存，暴露秘塔同格式归档 API，
# 让 MetasoAdapter（页面内 fetch）能对 mock 跑完整归档流程。
import random as _random
import uuid as _uuid
import threading as _threading

_SRC_DOMAINS = ['Cntestec', '安全内参', 'API7.ai', 'shuttleai.com', '知乎', 'CSDN',
                '掘金', 'docs.python.org', 'github.com', 'stackoverflow.com']
_SRC_TITLES = ['loading', 'Preventing API Scraping and Abuse',
               'The ShuttleAI API Abuse System', '稳定运行三个月后我们验证了风控术',
               '行为检测：设备标识符与风控实现', 'DeepSeek 联网搜索架构解析',
               'Prefix Caching 原理与实践', 'How Gateway Rate Limiting Works']

_SESSIONS: dict[str, dict] = {}      # uuid -> metaso 格式会话
_SESS_LOCK = _threading.Lock()


def _gen_sources(query: str, n: int) -> list[dict]:
    """服务端生成引用来源（秘塔 references 结构，refer_id 从 1 开始）。"""
    out = []
    for i in range(n):
        d = _SRC_DOMAINS[i % len(_SRC_DOMAINS)]
        y, mo, dd = 2026, (i % 9) + 1, (i * 3 % 27) + 1
        out.append({
            "display": {"refer_id": i + 1},
            "title": _SRC_TITLES[i % len(_SRC_TITLES)] + (f"（{query} 相关）" if i else ""),
            "link": f"https://{d}/page/{i}",
            "matched_snippet": f"## 行为检测 设备标识符异常……用于验证 {query} 的相关资料。",
            "date": f"{y}/{mo:02d}/{dd:02d}",
            "publish_date": f"{y}-{mo:02d}-{dd:02d}",
            "author": d,
            "article_type": "web",
        })
    return out


def _gen_thinking_stages(query: str, n: int) -> list[dict]:
    """服务端生成思考流（秘塔 branched-messages 的 content.stages[].texts 结构）。"""
    text = (f"搜索到{n}条结果。{query} 的核心是系统与环境相互作用后，"
            "特性慢慢消失，变成日常看到的经典状态。")
    return [{
        "texts": [
            {"type": "action", "text": f'搜索 "{query}"', "durationMillis": 1200,
             "originReferNums": []},
            {"type": "reasoning_content", "text": text, "durationMillis": 3800,
             "originReferNums": list(range(1, n + 1))},
        ],
    }]


def _now_ms() -> str:
    import datetime as _dt
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _record_ask(sid: str, q: str, mode: str, answer: str) -> None:
    """把一次问答追加进服务端会话（秘塔格式）。sid 为空则新建。"""
    n = 5 + (len(q) % 11)
    sources = _gen_sources(q, n)
    with _SESS_LOCK:
        sess = _SESSIONS.get(sid)
        if sess is None:
            sess = {
                "id": sid,
                "question": q,
                "createTime": _now_ms(),
                "mode": mode,
                "messages": [],          # branched 用
                "answer": "",            # 最近一次答案（session 端点用）
                "references": sources,
            }
            _SESSIONS[sid] = sess
        sess["messages"].append({
            "role": "USER",
            "content": {"text": q},
            "createTime": _now_ms(),
        })
        sess["messages"].append({
            "role": "ASSISTANT",
            "content": {
                "text": answer,
                "stages": _gen_thinking_stages(q, n),
            },
            "createTime": _now_ms(),
        })
        sess["answer"] = answer
        sess["references"] = sources


class _Stats:
    """请求统计：并发峰值 + 每个请求的起止时间（证明并发/串行用）。"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.in_flight = 0
        self.max_concurrent = 0
        self.requests = 0
        self.history: list[dict] = []

    def begin(self, q: str, mode: str) -> float:
        with self.lock:
            self.in_flight += 1
            self.requests += 1
            self.max_concurrent = max(self.max_concurrent, self.in_flight)
            start = time.time()
            self.history.append({"start": start, "end": 0.0, "q": q, "mode": mode})
            return start

    def end(self, start: float) -> None:
        with self.lock:
            self.in_flight -= 1
            end = time.time()
            for h in reversed(self.history):
                if h["start"] == start and h["end"] == 0.0:
                    h["end"] = end
                    break

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "requests": self.requests,
                "in_flight": self.in_flight,
                "max_concurrent": self.max_concurrent,
                "history": list(self.history),
            }


class _Handler(BaseHTTPRequestHandler):
    stats: _Stats
    site: str
    delay: float

    def _json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - http.server 命名约定
        # ---- 归档 API（秘塔同格式，供 MetasoAdapter 页面内 fetch）----
        if self.path.startswith("/api/search-history"):
            import urllib.parse as _up
            qs = _up.parse_qs(_up.urlparse(self.path).query)
            page = int((qs.get("pageIndex") or ["0"])[0])
            size = int((qs.get("pageSize") or ["20"])[0])
            with _SESS_LOCK:
                sessions = sorted(_SESSIONS.values(),
                                  key=lambda x: x.get("createTime") or "",
                                  reverse=True)
            start = page * size
            content = [
                {"id": x["id"], "question": x["question"], "description": x["question"],
                 "createTime": x["createTime"], "mode": x.get("mode") or ""}
                for x in sessions[start:start + size]
            ]
            total = len(sessions)
            self._json({"data": {
                "content": content,
                "pageable": {"totalPages": (total + size - 1) // size if total else 1,
                             "totalElements": total},
            }})
            return

        if self.path.startswith("/api/conversation/"):
            # /api/conversation/{sid}/branched-messages
            parts = self.path.split("/")
            sid = parts[3] if len(parts) > 3 else ""
            with _SESS_LOCK:
                sess = _SESSIONS.get(sid)
            msgs = (sess or {}).get("messages") or []
            self._json({"data": {"activePathMessages": msgs}})
            return

        if "/api/session/" in self.path:
            # /api/session/{sid}?pageIndex=0&pageSize=100
            seg = self.path.split("/api/session/", 1)[1].split("?", 1)[0].split("/", 1)[0]
            with _SESS_LOCK:
                sess = _SESSIONS.get(seg)
            if sess is None:
                self._json({"data": {"results": []}})
                return
            self._json({"data": {"results": [{
                "answer": sess.get("answer") or "",
                "references": sess.get("references") or [],
                "createTime": sess.get("createTime"),
                "mode": sess.get("mode") or "",
                "model": "mock",
            }], "question": sess.get("question")}})
            return

        if self.path.startswith("/stats"):
            body = json.dumps({
                "site": self.site,
                "delay": self.delay,
                **self.stats.snapshot(),
            }, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/favicon"):
            self.send_response(204)
            self.end_headers()
            return
        body = (HTML
                .replace("__SITE__", self.site)
                ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802 - http.server 命名约定
        if not self.path.startswith("/ask"):
            self.send_response(404)
            self.end_headers()
            return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:  # noqa: BLE001
            payload = {}
        q = str(payload.get("q") or "")
        mode = str(payload.get("mode") or "")
        req_path = str(payload.get("path") or "")
        # /ds2/ 路径变体额外慢 1.5s（保留旧路径语义）
        delay = self.delay + (1.5 if "/ds2/" in req_path else 0.0)
        start = self.stats.begin(q, mode)
        try:
            if delay:
                time.sleep(delay)
        finally:
            self.stats.end(start)
        answer = f"mock回答：{q} [模式：{mode}] [站点：{self.site}]"
        sid = str(payload.get("sid") or "")
        if sid:
            _record_ask(sid, q, mode, answer)
        body = json.dumps({"answer": answer}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # 静音
        pass


def serve(port: int = 8899, site: str = "mock", delay_ms: int = 0) -> None:
    """起一个 mock 站。

    port    端口（**每站独立端口** = 独立 origin，cookie/localStorage 隔离）
    site    站名（出现在标题、localStorage key、回答里）
    delay_ms 提问延迟（模拟慢模型）
    """
    handler = type("Handler", (_Handler,), {
        "stats": _Stats(),
        "site": site,
        "delay": delay_ms / 1000.0,
    })
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(f"[mock] {site} 端口 {port} 延迟 {delay_ms}ms", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    _p = int(sys.argv[1]) if len(sys.argv) > 1 else 8899
    _s = sys.argv[2] if len(sys.argv) > 2 else "mock"
    _d = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    serve(_p, _s, _d)
