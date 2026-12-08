# ⚠️ 不推荐实际使用 —— 标准项目形态的草稿，未构建未验证。
#
# 硬伤见 docs/docker-caveats.md：Xvfb 无真 GPU（WebGL=SwiftShader 指纹暴露）、
# 登录窗口看不见要 VNC/X11 转发、通知发不出来。仓库保留此文件仅为形态完整。
# Windows/macOS 的平台差异见 docs/profile-seed-architecture.md。
#
# 用法（草稿，未验证）：
#   docker build -t web2mcp .
#   docker run -d --name web2mcp \
#     -p 8789:8789 \
#     -v ./data:/app/data \
#     -e DISPLAY=:99 \
#     web2mcp

FROM python:3.13-slim

# 系统依赖：Chrome + Xvfb + 中文字体 + notify-send + CDP 调试所需
RUN apt-get update && apt-get install -y --no-install-recommends \
    wget gnupg ca-certificates fonts-noto-cjk \
    xvfb libnss3 libatk-bridge2.0-0 libgtk-3-0 libgbm1 libasound2 \
    libxss1 libxtst6 x11-utils dbus-x11 \
    && wget -qO- https://dl.google.com/linux/linux_signing_key.pub \
       | gpg --dearmor -o /usr/share/keyrings/google-chrome.gpg \
    && echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-chrome.gpg] \
       http://dl.google.com/linux/chrome/deb/ stable main" \
       > /etc/apt/sources.list.d/google-chrome.list \
    && apt-get update && apt-get install -y --no-install-recommends google-chrome-stable \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Python 依赖
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# 数据卷：种子 profile / 登录态 / 任务日志 / 设置 都在 data/
VOLUME ["/app/data"]

ENV PYTHONUNBUFFERED=1 \
    DISPLAY=:99 \
    AIWEB2MCP_DATA_DIR=/app/data

# 启动：Xvfb 提供虚拟屏（有头 Chrome，真 GPU 指纹），浏览器窗口移到屏幕外
CMD ["sh", "-c", "Xvfb :99 -screen 0 1920x1080x24 & exec python -u ui_server.py --host 0.0.0.0 --port 8789"]
