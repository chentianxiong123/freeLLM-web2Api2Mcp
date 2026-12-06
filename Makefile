# Web2MCP 常用命令（标准项目入口）
# docker-* 目标 ⚠️ 不推荐实际使用，见 docs/docker-caveats.md（草稿，未验证）。

PY := ./venv/bin/python
UI := ui_server.py

.PHONY: help run test lint build-web e2e docker-build docker-up docker-down

help:
	@echo "run         启动服务（127.0.0.1:8789）"
	@echo "test        跑 pytest 单元测试"
	@echo "build-web   构建前端（需要 pnpm）"
	@echo "e2e         跑 mock MCP 全链路（不碰真上游）"
	@echo "docker-build [草稿] 构建镜像（未验证）"
	@echo "docker-up    [草稿] docker compose up -d（未验证）"
	@echo "docker-down  [草稿] 停止容器"

run:
	$(PY) -u $(UI) --host 127.0.0.1 --port 8789

test:
	$(PY) -m pytest -q

build-web:
	cd web && pnpm build

e2e:
	$(PY) -u tests/mock_mcp_e2e.py

docker-build:
	docker build -t web2mcp:local .

docker-up:
	docker compose up -d

docker-down:
	docker compose down
