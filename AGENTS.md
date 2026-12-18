# Repository Guidelines

## Project Structure

`deploy.py` manages dedicated VMs via `infrastructure/{aws,gcp,azure}`,
`registry.json` and `scripts/`. Keep state, plans and private files out of
Git. Validate each changed Terraform root with `terraform fmt -check`,
`terraform init -backend=false` and `terraform validate`. Keep cloud tests
separate from offline unit tests. Record cleanup after live tests.

`compose.colibri.yaml` builds the CPU engine from `colibri/Dockerfile`
on the target VM. Keep its key and host paths out of version control.
`benchmark.py` measures live streams separately from offline tests.

`compose.sglang.yaml` runs separately on AMX-capable Xeon hosts. Use a
dedicated Compose project and keep its endpoint on loopback.
`compose.yaml` defines the CPU-only Ollama service. The `Makefile` coordinates
startup and model caching. `check_config.py` validates the resolved configuration
and `client.py` exercises the chat API. Keep tests under `tests/` and deployment
and API guidance under `docs/`. Model weights belong in the Docker volume.

## Development Commands

Use Python 3.10+, GNU Make, Docker Engine 28+ and Compose 2.30+.

- `make check` validates the selected configuration without starting Docker.
- `make test` checks Compose profiles and runs standard-library unit tests.
- `make up` starts the service and downloads a missing model.
- `make smoke` requests a real completion. Use the small laptop defaults.
- `make down` stops the stack and preserves cached models.

## Coding and Tests

Use four spaces, snake_case names and type hints for Python functions.
Use tabs for Make recipes and two spaces for YAML. No formatter is mandated.
Name test files `test_*.py` and use `unittest`. Keep automated tests offline.
Use a loopback server on an ephemeral port for HTTP tests. Cover error
handling as well as successful requests. There is no coverage threshold.

## Resource and Access Limits

Keep the laptop profile at 1 GB container RAM. AWS tests and deployments
must use only r8i.2xlarge (8 vCPUs, 64 GiB RAM). Google Cloud uses N4
with 12 vCPUs, 250 GiB and 500 GiB Hyperdisk Balanced. Keep Azure within
12 vCPUs and 200 GB RAM. Publish runners only on loopback. External
traffic goes through the [HTTPS gateway](docs/nginx.md). Test changes
with `sh tests/nginx.sh`. Never commit `nginx/private/`, `.env`,
credentials, downloaded models or local machine files.

## Commits and Pull Requests

Follow the initial commit’s imperative style, for example `Add CPU profile`.
Review `git diff --cached --check` and the staged patch. Update `CHANGELOG.md`
and affected guides with behavior changes. Describe the rationale, linked
issues, validation commands and any untested environments in the pull request.
