.PHONY: install run test clean docker-build docker-run deploy

VENV ?= ~/.hermes/hermes-agent/venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
PORT := 8000

install:
	$(PIP) install -r requirements.txt

run:
	$(PYTHON) -m uvicorn main:app --reload --host 0.0.0.0 --port $(PORT)

run-prod:
	$(PYTHON) -m uvicorn main:app --host 0.0.0.0 --port $(PORT) --workers 2

test:
	$(PYTHON) -c "from main import app; print('✅ App imports OK')"
	@echo "Testing health endpoint..."
	@curl -s http://localhost:$(PORT)/health | $(PYTHON) -m json.tool || echo "⚠️  Server not running — start with 'make run'"

test-endpoints:
	@echo "=== Testing all API endpoints ==="
	@echo "--- Root ---"
	@curl -s http://localhost:$(PORT)/ | $(PYTHON) -m json.tool
	@echo "--- Health ---"
	@curl -s http://localhost:$(PORT)/health | $(PYTHON) -m json.tool
	@echo "--- Stock Quote (600036) ---"
	@curl -s http://localhost:$(PORT)/api/v1/stock/600036 | $(PYTHON) -m json.tool
	@echo "--- Stock History (600036) ---"
	@curl -s "http://localhost:$(PORT)/api/v1/stock/600036/history?days=10" | $(PYTHON) -m json.tool
	@echo "--- Technical Analysis (600036) ---"
	@curl -s http://localhost:$(PORT)/api/v1/stock/600036/analysis | $(PYTHON) -m json.tool
	@echo "--- Market Overview ---"
	@curl -s http://localhost:$(PORT)/api/v1/market/overview | $(PYTHON) -m json.tool
	@echo "--- Sector Scan (bank) ---"
	@curl -s http://localhost:$(PORT)/api/v1/sector/bank | $(PYTHON) -m json.tool
	@echo "--- AI Sector Scan ---"
	@curl -s http://localhost:$(PORT)/api/v1/ai/scan | $(PYTHON) -m json.tool
	@echo "--- AI Recommend ---"
	@curl -s "http://localhost:$(PORT)/api/v1/ai/recommend?limit=5&direction=buy" | $(PYTHON) -m json.tool

docker-build:
	docker build -t stock-api .

docker-run:
	docker run -p $(PORT):8000 stock-api

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	rm -f *.pyc

deploy:
	@echo "To deploy to Render.com:"
	@echo "1. Push this repo to GitHub"
	@echo "2. Go to https://dashboard.render.com"
	@echo "3. Click 'New' → 'Web Service'"
	@echo "4. Connect your GitHub repo"
	@echo "5. Render will auto-detect render.yaml"
	@echo "6. Click 'Apply' to deploy"
