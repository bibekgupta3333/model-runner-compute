COMPOSE = docker compose -f compose.yaml
EXEC = $(COMPOSE) exec -T ollama

.PHONY: up smoke down test check
up: check
	$(COMPOSE) up -d --wait --wait-timeout 120
	$(EXEC) sh -ec 'ollama show "$$RUNNER_MODEL" >/dev/null 2>&1 || ollama pull "$$RUNNER_MODEL"'

smoke:
	@set -e; model=$$($(EXEC) printenv RUNNER_MODEL); \
	address=$$($(COMPOSE) port ollama 11434); \
	python3 client.py --model "$$model" --port "$${address##*:}"

down:
	$(COMPOSE) down

check:
	$(COMPOSE) config --format json | python3 check_config.py

test: check
	docker compose -f compose.ec2-fast.yaml config --quiet
	docker compose -f compose.nginx.yaml config --quiet
	COLIBRI_GGUF=/tmp/example.gguf COLI_API_KEY=test docker compose -f compose.colibri.yaml config --quiet
	COLIBRI_GGUF=/tmp/example.gguf COLI_API_KEY=test docker compose -f compose.colibri.yaml -f compose.colibri.local.yaml config --quiet
	docker compose -f compose.sglang.yaml config --quiet
	$(COMPOSE) --env-file .env.vm.example config --format json | python3 check_config.py
	python3 -m unittest discover -s tests -v

CLOUD_ACTIONS = plan deploy release status logs verify benchmark stop start destroy
.PHONY: $(CLOUD_ACTIONS)
$(CLOUD_ACTIONS):
	@python3 deploy.py $@
