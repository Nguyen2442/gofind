.PHONY: help up down logs restart test test-docker lint build-ui eval dev clean

PORT ?= 8000

help: ## Show available commands
	@echo "GoFind AI Assistant — Senior DevEx & Judge Commands"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "Quick Live Launch Examples:"
	@echo "  make up                                   # Start in Mock Mode (enter key in UI)"
	@echo "  GEMINI_API_KEY=AIza... make up            # Start LIVE with Gemini (RAM-only)"
	@echo "  OPENAI_API_KEY=sk-... PORT=8080 make up   # Start LIVE with OpenAI on port 8080"

up: ## Build & start fullstack Docker app and wait until healthy
	PORT=$(PORT) docker compose up -d --build --wait
	@echo "GoFind is live at http://localhost:$(PORT)"

down: ## Stop and remove running Docker containers
	docker compose down

logs: ## Follow Docker container logs
	docker compose logs -f app

restart: ## Rebuild and restart container cleanly
	PORT=$(PORT) docker compose up -d --build --force-recreate --wait

test: ## Run all 140+ backend unit, security, E2E & Clean Architecture AST tests locally
	PYTHONPATH=backend backend/.venv/bin/pytest backend/tests -v

test-docker: ## Run all 140+ automated tests inside the production Linux Docker image
	docker compose run --rm app pytest -v

build-ui: ## Type-check & build React + TypeScript frontend
	cd frontend && npm run build

lint: build-ui ## Run frontend typecheck + Clean Architecture AST invariant checks
	PYTHONPATH=backend backend/.venv/bin/pytest backend/tests/test_architecture_invariants.py backend/tests/test_keyleak.py -v

eval: ## Run automated T1-T5 judge evaluation suite against running server (URL=http://localhost:8000)
	python3 scripts/eval_runner.py --base-url $${URL:-http://localhost:$(PORT)}

dev: ## Start backend locally with hot reload (port 8000)
	cd backend && .venv/bin/uvicorn app.main:app --reload --port $(PORT)

clean: ## Remove local build/cache artifacts (preserves data & git)
	rm -rf backend/.pytest_cache backend/var frontend/dist
	find backend -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
