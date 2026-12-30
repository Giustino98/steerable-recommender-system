.PHONY: up down logs test typecheck check smoke

up:
	docker compose up --build -d --wait

down:
	docker compose down

logs:
	docker compose logs -f srs

.PHONY: lint
lint test typecheck check:
	docker compose -p srs-check run --build --rm -T \
		-e TMDB_READ_TOKEN= -e LANGFUSE_PUBLIC_KEY= -e LANGFUSE_SECRET_KEY= -e SRS_TEST_DB=yes \
		-v "$(CURDIR)/tests:/app/tests:ro" -v "$(CURDIR)/scripts:/app/scripts:ro" \
		srs sh -ec 'python -m pip install --user ".[test]" && \
			$(if $(filter lint check,$@),python -m ruff check --no-cache src tests scripts && python -m ruff format --check --no-cache src tests scripts,true) && \
			$(if $(filter typecheck check,$@),python -m mypy --cache-dir=/tmp/mypy src,true) && \
			$(if $(filter test check,$@),python -m pytest -p no:cacheprovider -q,true)'

smoke:
	docker compose exec -T srs python - < scripts/smoke.py

.PHONY: db-ui db-ui-stop
db-ui:
	docker compose up -d --wait adminer
	@echo http://127.0.0.1:8081

db-ui-stop:
	docker compose stop adminer

.PHONY: export-examples
export-examples:
	@docker compose exec -T srs python - < scripts/export_examples.py

.PHONY: test-widget
test-widget:
	docker run --rm -v "$(CURDIR):/repo:ro" -w /repo node:24-alpine sh -ec 'npm install --prefix /tmp/widget --ignore-scripts --no-audit --no-fund jsdom@31.3.0 && NODE_PATH=/tmp/widget/node_modules node --test tests/widget.cjs'
