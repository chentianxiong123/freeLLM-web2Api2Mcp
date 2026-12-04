"""极简 mock LLM 网站：本地 HTTP 服务器，模拟网页版 LLM 的输入/回答/会话。

测试用——自己打自己，不打真上游。

行为（对齐 AsyncWebDriver 的期望）：
- textarea 输入 + 回车/「发送」按钮提问
- 回答「mock回答：{问题}」追加进 .markdown-body
- 会话：URL ?cid=XXXX，localStorage 按 cid 存消息（同浏览器 context 内多轮续接）
- 「新对话」按钮：清空 + 换新 cid（对齐 open_new_chat / new_chat_button_text）
"""

from __future__ import annotations

import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Mock LLM</title>
<style>body{font-family:sans-serif;max-width:620px;margin:20px auto}
.markdown-body{min-height:120px;border:1px solid #ddd;border-radius:6px;padding:12px;margin-bottom:10px}
.user-msg{color:#333;margin:6px 0}.ai-msg{color:#064;margin:6px 0}
textarea{width:100%;box-sizing:border-box}
button{margin-top:6px}</style>
</head><body>
<h3>Mock LLM（本地测试）</h3>
<button id="new-chat">新对话</button>
<div class="markdown-body" id="messages"></div>
<textarea id="input" placeholder="输入问题..." rows="3"></textarea>
<button id="send">发送</button>
<script>
const sp = new URLSearchParams(location.search);
let cid = sp.get('cid');
if (!cid) { cid = String(Math.floor(Math.random()*1e9)); history.replaceState(null,'','?cid='+cid); }
const KEY = 'mock_'+cid;
const box = document.getElementById('messages');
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
function ask(){
  const inp=document.getElementById('input');
  const text=inp.value; inp.value='';
  if(!text) return;
  const list=JSON.parse(localStorage.getItem(KEY)||'[]');
  list.push(['user',text]);
  list.push(['ai','mock回答：'+text]);
  localStorage.setItem(KEY,JSON.stringify(list));
  render();
}
document.getElementById('send').onclick=ask;
document.getElementById('input').addEventListener('keydown',(e)=>{
  if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();ask();}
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