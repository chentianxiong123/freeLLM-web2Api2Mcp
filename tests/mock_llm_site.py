"""mock LLM 网站：仿 DeepSeek 界面 + 秘塔思考区/引用来源（测试用，不打真上游）。

对着真实界面实现：
  · 左侧会话栏（按「昨天 / 7 天内 / 更早」分组）+ ⊕ 开启新对话
  · 底部个人头像 + 邮箱 = 登录态（logged_in_selector）；未登录变体给登录按钮 + 验证码
  · 对话区：用户消息气泡 + AI 回答
  · **思考区**（AI 消息内，默认折叠「思考了 N 秒 ▾」，点开展开）：
      搜索 "问题"
      搜索到N条结果。……
      完成
  · **引用来源侧栏**（常驻，每条：域名 + 标题链接 + 摘要 + 日期）
  · 聊天框「给 DeepSeek 发送消息」+ 模式标签 + ↑ 发送按钮
  · 会话 URL /ds/a/chat/s/{uuid}

变体：
  /ds/         已登录 + 快速
  /ds2/        已登录 + 慢速（生成中 1.5s）
  /ds3/anon/   未登录（无头像，登录按钮 + 验证码）
  ?captcha=1   第 2 次提问后弹验证码

driver 配置对齐：input_selector / send_selector / message_list_selector /
generating_selector / thinking_selector / sources_selector /
models.selector / conversation_id_pattern / logged_in_selector
"""

from __future__ import annotations

import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>DeepSeek</title>
<style>
:root{--bg:#161618;--side:#212123;--card:#2b2b2e;--fg:#ececec;--muted:#8b8b90;--line:#333}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font-family:-apple-system,"PingFang SC",sans-serif}
#app{display:flex;height:100vh}
#sidebar{width:280px;min-width:280px;background:var(--side);display:flex;flex-direction:column;padding:14px 12px}
.logo{font-weight:700;font-size:18px;color:#4c7df0;padding:0 6px 10px}
#new-chat{width:100%;background:#2f2f33;border:none;color:var(--fg);border-radius:10px;
  padding:11px 0;cursor:pointer;font-size:14px}
#new-chat:hover{background:#3a3a3f}
#session-list{flex:1;overflow:auto;margin:14px 0}
.group{color:var(--muted);font-size:12px;margin:12px 6px 4px}
.session-item{padding:9px 10px;border-radius:9px;cursor:pointer;color:#c9c9cd;font-size:13.5px;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.session-item:hover,.session-item.active{background:#333;color:#fff}
#user-bar{display:flex;align-items:center;gap:9px;padding:6px 4px}
#avatar{width:28px;height:28px;border-radius:50%;background:#5b6f94;display:inline-flex;
  align-items:center;justify-content:center;font-size:12px;color:#fff}
#user-email{font-size:13px;color:#c9c9cd}
#login-btn{background:#4c7df0;border:none;color:#fff;border-radius:9px;padding:9px 16px;
  cursor:pointer;font-size:13.5px}
#main-col{flex:1;display:flex;flex-direction:column}
#content-row{flex:1;display:flex;overflow:hidden}
#messages{flex:1;overflow:auto;padding:26px 40px}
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
    <div class="logo">deepseek</div>
    <button id="new-chat">⊕ 开启新对话</button>
    <nav id="session-list"></nav>
    <div id="user-bar"><span id="avatar">Q</span><span id="user-email">203******67@qq.com</span></div>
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
const path = location.pathname;
const BASE = path.indexOf('/ds2/') >= 0 ? '/ds2/' : (path.indexOf('/ds3/anon/') >= 0 ? '/ds3/anon/' : '/ds/');
const SLOW = path.indexOf('/ds2/') >= 0;
const ANON = path.indexOf('/ds3/anon/') >= 0;
const V = {delay: SLOW ? 1500 : 0, anon: ANON};
let uuid = (path.match(/chat\\/s\\/([0-9a-f-]+)/)||[])[1];

function rid(){
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g,c=>{
    const r=Math.random()*16|0; return (c==='x'?r:(r&3|8)).toString(16);
  });
}
const STORE='ds_sessions';
function all(){ try{ return JSON.parse(localStorage.getItem(STORE)||'{}'); }catch(e){ return {}; } }
function cur(){ if(!uuid) return null; const d=all(); return d[uuid] || null; }
function save(d){ localStorage.setItem(STORE, JSON.stringify(d)); }

if (V.anon) {
  document.getElementById('user-bar').style.display='none';
  document.getElementById('anon-bar').style.display='block';
}
document.getElementById('login-btn').onclick = () => {
  let c = document.getElementById('captcha');
  if (!c) { c=document.createElement('div'); c.id='captcha'; c.textContent='⚠ 安全验证：请拖动滑块完成验证';
    document.getElementById('main-col').insertBefore(c, document.getElementById('composer')); }
};

function renderList(){
  const data=all();
  const items=Object.entries(data).map(([u,v])=>({u, title:v.title||'新对话', ts:v.ts||0}));
  const now=Date.now();
  const g=[
    {name:'昨天', test:t=>now-t<86400000},
    {name:'7 天内', test:t=>now-t>=86400000 && now-t<604800000},
    {name:'更早', test:t=>now-t>=604800000},
  ];
  let h='';
  for(const k of g){
    const list=items.filter(i=>k.test(i.ts));
    if(!list.length) continue;
    h+='<div class="group">'+k.name+'</div>';
    for(const i of list)
      h+='<div class="session-item'+(i.u===uuid?' active':'')+'" data-uuid="'+i.u+'">'+i.title+'</div>';
  }
  const el=document.getElementById('session-list');
  el.innerHTML=h;
  el.querySelectorAll('.session-item').forEach(e=>{
    e.onclick=()=>{ location.href=BASE+'a/chat/s/'+e.dataset.uuid; };
  });
}

// 渲染思考区 + 结果区 + 引用来源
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

  // 结果区（回答正文）
  const p=document.createElement('div'); p.className='answer-text'; p.textContent=msg.answer;
  d.appendChild(p);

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

// 生成 mock 引用来源（模拟搜索到的 N 条结果）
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

let askCount = 0;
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
  history.pushState(null,'',BASE+'a/chat/s/'+uuid);
  renderList();
  render();
  askCount++;
  if (askCount>=2 && location.search.indexOf('captcha=1')>=0) {
    let c=document.getElementById('captcha');
    if(!c){ c=document.createElement('div'); c.id='captcha'; c.textContent='⚠ 安全验证：请拖动滑块完成验证';
      document.getElementById('main-col').insertBefore(c, document.getElementById('composer')); }
  }
  const n = 5 + (text.length % 11);           // 搜索到的条数
  const sources = genSources(text, n);
  const thinking = '搜索到'+n+'条结果。'+text+' 的核心是系统与环境相互作用后，' +
                  '特性慢慢消失，变成日常看到的经典状态，这个过程是理解两者的关键。';

  const done=()=>{
    // 移除“正在思考”提示（用 class 找，避免 id 重复时拿错元素）
    document.querySelectorAll('#loading, .typing').forEach(n=>n.remove());
    const d=all();
    const s=d[uuid];
    if(s){
      s.msgs.push({role:'ai', thinking, answer:'mock回答：'+text+' [模式：'+currentMode+']',
                    query:text, sourcesLen:n});
      s.sources=sources;
      save(d); render();
    }
  };
  if (V.delay){
    const l=document.createElement('div'); l.id='loading'; l.className='typing';
    l.textContent='DeepSeek 正在思考…';
    document.getElementById('main-col').insertBefore(l, document.getElementById('composer'));
    setTimeout(done, V.delay);
  } else setTimeout(done, 0);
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


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server 命名约定
        if self.path.startswith("/favicon"):
            self.send_response(204)
            self.end_headers()
            return
        body = HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # 静音
        pass


def serve(port: int = 8899) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    httpd.serve_forever()


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8899)