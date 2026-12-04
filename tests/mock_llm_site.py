"""极简 mock LLM 网站：本地 HTTP 服务器，模拟网页版 LLM 的输入/回答/会话。

测试用——自己打自己，不打真上游。覆盖真实网页 LLM 的全部特征（URL query 切换）：
  ?input=textarea|contenteditable   输入框类型（pick_largest_input / input_selector）
  ?send=enter|button                发送方式（send_enter / send_selector）
  ?gen=1                            生成中状态（generating_selector：先 loading 再出回答）
  ?tabs=1                           模式 tab（models.selector：切模式，回答带 [模式:X]）
  ?captcha=1                        偶发验证码（_detect_captcha：第 2 次提问后弹出）
  ?delay=毫秒                       回答延迟（模拟慢速平台）

对齐 AsyncWebDriver 的期望：
  input_selector / send_selector / message_list_selector / generating_selector /
  conversation_id_pattern / conversation_url_fmt / new_chat_button_text /
  fallback_stable_rounds / exclude_selectors / anchor_normalize
会话：URL ?cid=XXXX，localStorage 按 cid 存消息（同浏览器 context 内多轮续接）。
"""

from __future__ import annotations

import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Mock LLM</title>
<style>
body{font-family:sans-serif;max-width:640px;margin:20px auto}
.markdown-body{min-height:120px;border:1px solid #ddd;border-radius:6px;padding:12px;margin-bottom:10px}
.user-msg{color:#333;margin:6px 0}.ai-msg{color:#064;margin:6px 0}
#input[contenteditable]{border:1px solid #999;min-height:40px;padding:6px}
.meta-model-tab button{border:1px solid #ccc;margin-right:6px}
.meta-model-tab button.active{background:#4a6;color:#fff}
#loading{color:#a60}
#captcha{border:1px solid #c33;color:#c33;padding:8px;margin:8px 0}
.suggest,.recommend{color:#ccc;font-size:12px}
textarea{width:100%;box-sizing:border-box}
</style></head><body>
<h3>Mock LLM（本地测试）</h3>
<div class="meta-model-tab" id="model-tabs" style="display:none">
  <button data-model="快速">快速</button>
  <button data-model="深入" class="active">深入</button>
  <button data-model="深度研究">深度研究</button>
</div>
<div id="model-state">当前模式：深入</div>
<button id="new-chat">新对话</button>
<div class="markdown-body" id="messages"></div>
<div class="suggest" id="suggest" style="display:none">建议干扰</div>
<div class="recommend" id="recommend" style="display:none">推荐干扰</div>
<div id="loading" class="loading-spinner" style="display:none">生成中...</div>
<div id="input-wrap"></div>
<button id="send" style="display:none">发送</button>
<script>
const variant = (location.pathname.match(/v\/([a-z-]+)/)||[])[1] || 'basic';
const VARIANTS = {
  basic: {input:'textarea', send:'enter'},
  rich: {input:'contenteditable', send:'button', gen:true, tabs:true, distract:true},
  slow: {gen:true, delay:1500},
};
const V = Object.assign(
  {input:'textarea', send:'enter', gen:false, tabs:false, captcha:false, delay:0, distract:false},
  VARIANTS[variant] || {}
);
const P = new URLSearchParams(location.search);
if (P.get('captcha')==='1') V.captcha=true;
if (P.get('delay')) V.delay=Number(P.get('delay'));
let cid = P.get('cid');
if (!cid) { cid = String(Math.floor(Math.random()*1e9)); history.replaceState(null,'','?cid='+cid); }
const KEY = 'mock_'+cid;
const box = document.getElementById('messages');
let currentMode = '深入';
let askCount = 0;

function render(){
  box.innerHTML='';
  for(const [role,text] of JSON.parse(localStorage.getItem(KEY)||'[]')){
    const d=document.createElement('div');
    d.className = role==='user' ? 'user-msg' : 'ai-msg';
    d.textContent=text;
    box.appendChild(d);
  }
}
render();

// 输入框
const wrap = document.getElementById('input-wrap');
let input;
if (V.input === 'contenteditable') {
  input = document.createElement('div');
  input.id='input'; input.contentEditable='true'; input.setAttribute('contenteditable','true');
} else {
  input = document.createElement('textarea');
  input.id='input'; input.rows=3; input.placeholder='输入问题...';
}
wrap.appendChild(input);

// 模式 tab
if (V.tabs) {
  document.getElementById('model-tabs').style.display='block';
  document.querySelectorAll('.meta-model-tab button').forEach(b=>{
    b.onclick=()=>{
      currentMode=b.dataset.model;
      document.querySelectorAll('.meta-model-tab button').forEach(x=>x.classList.toggle('active',x===b));
      document.getElementById('model-state').textContent='当前模式：'+currentMode;
    };
  });
}
if (V.distract) { document.getElementById('suggest').style.display='block'; document.getElementById('recommend').style.display='block'; }
if (V.send==='button') document.getElementById('send').style.display='inline-block';

function submit(){
  let text;
  if (V.input==='contenteditable') { text=input.textContent; input.textContent=''; }
  else { text=input.value; input.value=''; }
  if(!text) return;
  askCount++;
  // 验证码：第 2 次提问后动态创建（captcha=1）——对齐真实平台：触发才出现
  if (V.captcha && askCount>=2) {
    let c = document.getElementById('captcha');
    if (!c) {
      c = document.createElement('div');
      c.id='captcha'; c.textContent='⚠ 安全验证';
      document.body.insertBefore(c, document.getElementById('input-wrap'));
    }
  }
  const done = () => {
    const load = document.getElementById('loading');
    if (load) load.remove();   // 完成即移除（对齐真实平台：生成中渲染、完成移除）
    const list=JSON.parse(localStorage.getItem(KEY)||'[]');
    list.push(['user',text]);
    const answer = 'mock回答：'+text + (V.tabs ? ' [模式：'+currentMode+']' : '');
    list.push(['ai',answer]);
    localStorage.setItem(KEY,JSON.stringify(list));
    render();
  };
  if (V.gen) {
    document.getElementById('loading').style.display='block';
    setTimeout(done, V.delay || 600);
  } else {
    setTimeout(done, V.delay || 0);
  }
}

document.getElementById('send').onclick=submit;
input.addEventListener('keydown',(e)=>{
  if(e.key==='Enter'&&!e.shiftKey){ e.preventDefault(); submit(); }
});
document.getElementById('new-chat').onclick=()=>{
  const ncid=String(Math.floor(Math.random()*1e9));
  history.pushState(null,'','?cid='+ncid);
  location.reload();
};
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