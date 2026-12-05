"""mock LLM 网站：仿 DeepSeek 的界面与结构（测试用，自己打自己，不打真上游）。

对着 DeepSeek 截图实现：
  · 左侧会话栏（按「昨天 / 7 天内 / 更早」分组的历史对话）+ ⊕ 开启新对话
  · 底部个人头像 + 邮箱 = 登录态（logged_in_selector）；未登录变体给登录按钮（验证码）
  · 对话区（用户消息气泡 + AI 回答 + 工具栏图标）
  · 聊天框「给 DeepSeek 发送消息」+ 模式标签（深度思考 / 智能搜索）+ ↑ 发送按钮
  · 会话 URL 形如 /ds/a/chat/s/{uuid}（conversation_id_pattern 抓 uuid）

变体（URL path）：
  /ds/         已登录 + 快速回答（主变体）
  /ds2/        已登录 + 慢速回答（模拟慢平台，1.5s 生成中）
  /ds3/anon/   未登录（无头像，给登录按钮；点登录弹验证码）
  首次打开带 ?captcha=1 → 第 2 次提问后出现验证码（模拟偶发风控）

driver 配置对齐：input_selector / send_selector / message_list_selector /
generating_selector / models.selector / new_chat_button_text /
conversation_id_pattern / conversation_url_fmt / logged_in_selector /
logged_out_selector / exclude_selectors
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
main{flex:1;display:flex;flex-direction:column;position:relative}
#messages{flex:1;overflow:auto;padding:26px 130px}
.user-msg{background:var(--card);padding:10px 15px;border-radius:14px;display:inline-block;
  margin:10px auto;max-width:76%;line-height:1.6}
.ai-msg{margin:16px 0;line-height:1.75;font-size:15px}
.ai-msg h2{margin:0 0 10px;font-size:18px}
.toolbar{color:#5c5c62;font-size:12px;letter-spacing:5px;margin-top:12px}
#loading{padding:0 130px;color:var(--muted);font-size:13px}
#captcha{margin:0 130px;border:1px solid #b3403a;color:#e66;background:#2a1513;
  border-radius:10px;padding:12px 16px}
#composer{margin:0 130px 14px;background:var(--card);border-radius:16px;padding:12px 16px 10px}
#input{min-height:46px;outline:none;font-size:14.5px;line-height:1.6;color:var(--fg)}
#input:empty:before{content:attr(data-ph);color:#76767c}
.modes{display:flex;gap:8px;margin-top:9px;align-items:center}
.mode-btn{display:inline-flex;align-items:center;gap:5px;border:1px solid #4a4a50;background:transparent;
  color:#a9a9af;border-radius:14px;padding:4px 12px;font-size:12.5px;cursor:pointer}
.mode-btn.active{color:#8ab4ff;border-color:#3f5f96}
#send-btn{margin-left:auto;width:32px;height:32px;border-radius:50%;border:none;background:#4c7df0;
  color:#fff;cursor:pointer;font-size:15px}
#send-btn:disabled{background:#3a3a40;cursor:default}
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
  <main>
    <div id="messages"></div>
    <div id="loading" class="typing" style="display:none">DeepSeek 正在思考…</div>
    <div id="composer">
      <div id="input" contenteditable="true" data-ph="给 DeepSeek 发送消息"></div>
      <div class="modes">
        <button class="mode-btn" data-model="深度思考">◎ 深度思考</button>
        <button class="mode-btn" data-model="智能搜索">🌐 智能搜索</button>
        <button id="send-btn" disabled>↑</button>
      </div>
    </div>
    <div class="disclaimer">内容由 AI 生成，请仔细甄别</div>
  </main>
</div>
<script>
const path = location.pathname;
const BASE = path.indexOf('/ds2/') >= 0 ? '/ds2/' : (path.indexOf('/ds3/anon/') >= 0 ? '/ds3/anon/' : '/ds/');
const SLOW = path.indexOf('/ds2/') >= 0;
const ANON = path.indexOf('/ds3/anon/') >= 0;
const V = {delay: SLOW ? 1500 : 0, anon: ANON};
const P = new URLSearchParams(location.search);
let uuid = (path.match(/chat\\/s\\/([0-9a-f-]+)/)||[])[1];

function rid(){
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g,c=>{
    const r=Math.random()*16|0; return (c==='x'?r:(r&3|8)).toString(16);
  });
}
const STORE='ds_sessions';
function all(){ try{ return JSON.parse(localStorage.getItem(STORE)||'{}'); }catch(e){ return {}; } }
function cur(){
  if(!uuid) return null;
  const d=all();
  return d[uuid] || null;
}
function save(d){ localStorage.setItem(STORE, JSON.stringify(d)); }

// 登录态
if (V.anon) {
  document.getElementById('user-bar').style.display='none';
  document.getElementById('anon-bar').style.display='block';
}
document.getElementById('login-btn').onclick = () => {
  let c = document.getElementById('captcha');
  if (!c) { c=document.createElement('div'); c.id='captcha'; c.textContent='⚠ 安全验证：请拖动滑块完成验证';
    document.body.insertBefore(c, document.getElementById('composer')); }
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

function render(){
  const c=cur();
  const box=document.getElementById('messages');
  box.innerHTML='';
  if(!c) return;
  for(const [role,text] of c.msgs){
    if(role==='user'){
      const d=document.createElement('div'); d.className='user-msg'; d.textContent=text;
      box.appendChild(d);
    }else{
      const d=document.createElement('div'); d.className='ai-msg';
      const p=document.createElement('div'); p.textContent=text; d.appendChild(p);
      const tb=document.createElement('div'); tb.className='toolbar';
      tb.textContent='⧉  ↻  👍  👎  🔊  ➦  📋';
      d.appendChild(tb);
      box.appendChild(d);
    }
  }
  box.parentElement.scrollTop=box.parentElement.scrollHeight;
}

const input=document.getElementById('input');
const sendBtn=document.getElementById('send-btn');
function refreshSend(){ sendBtn.disabled = !(input.textContent||'').trim(); }
input.addEventListener('input', refreshSend);

let currentMode='深度思考';
document.querySelectorAll('.mode-btn').forEach(b=>{
  b.onclick=()=>{
    document.querySelectorAll('.mode-btn').forEach(x=>x.classList.toggle('active', x===b));
    currentMode=b.dataset.model;
  };
});

function submit(){
  const text=(input.textContent||'').trim();
  if(!text) return;
  input.textContent='';
  refreshSend();
  const store=all();
  if(!uuid) uuid=rid();
  if(!store[uuid]) store[uuid]={title:text.slice(0,12), ts:Date.now(), msgs:[]};
  store[uuid].msgs.push(['user', text]);
  save(store);
  history.pushState(null,'',BASE+'a/chat/s/'+uuid);
  renderList();
  render();
  askCount++;
  if (askCount>=2 && location.search.indexOf('captcha=1')>=0) {
    let c=document.getElementById('captcha');
    if(!c){ c=document.createElement('div'); c.id='captcha'; c.textContent='⚠ 安全验证：请拖动滑块完成验证';
      document.body.insertBefore(c, document.getElementById('composer')); }
  }
  const done=()=>{
    const l=document.getElementById('loading'); if(l) l.remove();
    const d=all();
    const s=d[uuid];
    if(s){
      s.msgs.push(['ai','mock回答：'+text+' [模式：'+currentMode+']']);
      save(d); render();
    }
  };
  if (V.delay){
    const l=document.createElement('div'); l.id='loading'; l.className='typing';
    l.textContent='DeepSeek 正在思考…';
    document.getElementById('messages').parentElement.insertBefore(l, document.getElementById('composer'));
    setTimeout(done, V.delay);
  } else setTimeout(done, 0);
}
let askCount = 0;
sendBtn.onclick=submit;
input.addEventListener('keydown',e=>{
  if(e.key==='Enter' && !e.shiftKey){ e.preventDefault(); submit(); }
});
document.getElementById('new-chat').onclick=()=>{
  uuid=rid();
  location.href=BASE;
};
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