# Changelog

## Unreleased

- Added a CPU-only Docker Compose inference service with cached models,
  loopback access and resource validation.
- Added M4 Pro smoke-test defaults and an example Linux VM profile.
- Added a Python chat client, offline tests and live inference checks.
- Documented the architecture, REST API, OpenCode setup and VM operations
  for Google Compute Engine, AWS EC2 and Azure.
- Added an authenticated Caddy HTTPS gateway example that keeps Ollama on
  loopback and exposes only inference and discovery routes.
- Documented redirecting port 80 to the HTTPS gateway.
