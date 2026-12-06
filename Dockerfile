# Web2MCP Docker 镜像（Linux only）
#
# 说明：本镜像仅用于 Linux 部署。Windows 不支持本项目的种子/symlink profile 策略，
# 已降级为「不管 profile」的直连模式（见 docs/profile-seed-architecture.md）。
# 本文件为「假写」草稿——尚未构建、未测试，仅记录部署形态。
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
    FREELLM_DATA_DIR=/app/data

# 启动：Xvfb 提供虚拟屏（有头 Chrome，真 GPU 指纹），浏览器窗口移到屏幕外
CMD ["sh", "-c", "Xvfb :99 -screen 0 1920x1080x24 & exec python -u ui_server.py --host 0.0.0.0 --port 8789"]
