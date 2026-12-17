# Changelog

## Unreleased

- Added a separate Xeon CPU deployment for SGLang with a configurable
  Hugging Face model, persistent cache and private chat endpoint on port 30000.

- Added a CPU-only Docker Compose inference service with cached models,
  loopback access and resource validation.
- Added M4 Pro smoke-test defaults and an example Linux VM profile.
- Added a Python chat client, offline tests and live inference checks.
- Documented the architecture, REST API, OpenCode setup and VM operations
  for Google Compute Engine, AWS EC2 and Azure.
