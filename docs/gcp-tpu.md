# Deploy a dedicated TPU worker from a Mac

This is a separate Terraform stack from the N4 CPU VM. Docker builds the
Cloud Run image on your Mac. All serving and scheduling use Google Cloud.
No CI workflow, AWS credentials or local model server is involved.

## Daily availability

The TPU accepts requests daily from **8 AM until 2 AM the next day**
in New York.
The gateway uses `America/New_York` and follows daylight saving time.
One dedicated TPU VM serves the model. It stays allocated and **bills
even while idle**. In manual mode, start it once with
`python3 tpu.py warm --wait`. Chat requests cannot start it.
Use `python3 tpu.py stop` to end the session early. At closing, chat and warm return HTTP 403. The next
minute-by-minute scheduler check cancels queued starts and deletes the
worker even during a stream. Google may take several minutes to finish
deletion. Status, model discovery and manual stop remain available.
Check `python3 tpu.py status` for `open_now` and `hours`.

Keep the original randomly generated Secret Manager version 1 enabled.
The worker and compilation cache use it independently of the latest client
key. After changing the client key in Secret Manager, redeploy to refresh
Cloud Run instances and the private token file used by OpenCode.

## Before deploying

Use a billing-enabled project, Google Cloud CLI, Terraform 1.6+, Python
3.10+ and Docker Desktop with Buildx. The deploying account must be able
to enable APIs, manage IAM, networking and the resources in
`infrastructure/gcp-tpu`. Use a dedicated project if possible.

The default worker is one four-chip TPU v5e in `us-west4-a`. Check
**preemptible v5e PodSlice quota** and [Flex-start availability](https://docs.cloud.google.com/tpu/docs/request-using-flex-start).
Capacity can be delayed or unavailable. Check [per-chip prices](https://cloud.google.com/tpu/pricing)
and multiply by four. Starting a worker incurs charges. The external
gateway, scheduler, logs, storage, secrets and images may incur charges
while the TPU is off. Keep a budget alert in place.

## Deploy

From the repository root, substitute your project ID. Authenticate the
CLI and Terraform using the same account.

```sh
export PROJECT_ID=your-project-id
gcloud auth login --update-adc
python3 tpu.py models
python3 tpu.py plan --project "$PROJECT_ID"
python3 tpu.py deploy --project "$PROJECT_ID"
python3 tpu.py status
```

The first plan covers infrastructure bootstrap. Deploy applies Terraform,
initializes a random Secret Manager version outside Terraform, builds a
Linux AMD64 image, pushes to Artifact Registry and applies the Cloud Run
service and Scheduler job. Deploy applies automatically. Repeating deploy
publishes a new image. The default is manual startup.

### Optional recurring schedule

```sh
python3 tpu.py plan --scheduled
python3 tpu.py deploy --scheduled
```

This permits recurring charges every day, including weekends. The
scheduler requests one VM at 8 AM or on the next tick after deployment
during serving hours. Allow time for capacity and model loading.
The scheduler retries failed starts after a 15-minute delay. An explicit
stop pauses future starts until you run `warm` during serving hours.
To disable automatic starts, stop and run `python3 tpu.py deploy --no-scheduled`.
The setting persists across deployments. Check `scheduled` and `paused`
in `python3 tpu.py status`. Cloud Run still hosts the HTTPS gateway and
controller. All model execution runs on the dedicated TPU VM.

Protect these files and back them up securely before changing machines.

- `infrastructure/gcp-tpu/terraform.tfstate` and
  `infrastructure/gcp-tpu/mac.auto.tfvars.json` identify this deployment.
  Use one local state per project and stack. Do not run two deployments at once.
- `.deployment/gcp-tpu/client.token` grants access to chat and lifecycle
  operations. `python3 tpu.py refresh` restores the token and OpenCode
  profile from the existing state and Secret Manager.

## Use the API

```sh
python3 tpu.py warm --wait
python3 tpu.py smoke
URL=$(terraform -chdir=infrastructure/gcp-tpu output -raw url)
curl -NsS "$URL/v1/chat/completions" \
  -H "Authorization: Bearer $(cat .deployment/gcp-tpu/client.token)" \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3-coder-30b","messages":[{"role":"user","content":"Explain binary search."}],"max_tokens":96,"stream":true}'
```

The API base URL is `$URL/v1`. Use a bearer token for all public routes.
Only the scheduler or an authenticated `POST /warm` can start the TPU.
Chat returns HTTP 503 immediately when the worker is unavailable.
Poll status until ready before sending prompts.

With OpenCode installed, `ask` checks readiness
and runs a standalone question outside the workspace. This keeps repository
content out of the prompt. Both profiles share 2,048 tokens between input
and output. The agent has no tools or file access.

```sh
python3 tpu.py ask "What is 6 times 7?"
```

## Change models

One profile is active at a time. Stop before switching. The example
`qwen3-0.6b` is a compatibility candidate. It uses the same four chips
and does not reduce the hourly rate.

```sh
python3 tpu.py stop
python3 tpu.py deploy --model qwen3-0.6b
python3 tpu.py warm --wait
python3 tpu.py smoke
```

To return to 30B, stop and redeploy with `--model qwen3-coder-30b`.
Use the chosen alias in API requests and OpenCode. To add a public model,
create a manifest, review it and merge the new top-level key into
`tpu_gateway/profiles.json` before deploying.

```sh
python3 tpu_gateway/worker/profile.py my-model org/model --revision COMMIT_SHA > .deployment/candidate.json
```

Use a flat, public Hugging Face safetensors repository with a chat
template, no remote code requirement, and at most 39 GiB of staged files.
Verify the license, four-way tensor parallelism, model architecture,
precision and memory requirements against vLLM TPU. Raising
`max_model_len` increases accelerator memory requirements. Manifest
validation cannot establish runtime compatibility.

## Lifecycle and operations

Cloud Tasks and the minute-by-minute Scheduler call `POST /internal/tick`
with a Google-signed identity. Firestore transactions serialize lifecycle
changes and track in-flight requests. The worker receives a separate
credential. vLLM binds to loopback. Only the gateway subnet can reach
the authenticated relay on port 8081. Workers have an external address
for downloads, with no public ingress rule. Review access to TPU metadata
as the startup script contains service credentials.

The worker verifies weights, stages them in RAM, and populates the private
bucket. Compilation cache reuse is best effort and requires a matching
signature and runtime configuration. Five short prompts warm different
input sizes before readiness. This adds startup time. Longer inputs and
other tokenizers may still trigger compilation delays. See the
[live gateway measurements](benchmarks/tpu-v5e-4.md#flex-start-through-cloud-run).

- `--max-minutes 1140` bounds a worker session, including warm-up. It can
  interrupt active requests. Flex-start sets a provider-side deadline.
- The queued request expires after 15 minutes without capacity. Startup
  has a separate 20-minute controller deadline measured from the request.
- `--provisioning on-demand` explicitly selects the higher-priced direct
  node API. Its deadline depends on the worker timer and controller.
  There is no automatic fallback. Switch back with `--provisioning flex`.
- The stack uses Cloud Logging and default service metrics. Check
  `gcloud run services logs read runner-tpu --region us-west4 --project "$PROJECT_ID" --limit 30`
  and Scheduler job history if status stalls.

See [cleanup and recovery](gcp-tpu-cleanup.md) before removing state.

## Validate changes locally

Use Python 3.12 for the gateway. These tests use mock cloud services
and a loopback relay. Run Terraform tests in a fresh checkout without
deployment settings, using Terraform 1.7+ for provider mocks.

```sh
python3.12 -m venv .deployment/tpu-env
.deployment/tpu-env/bin/python -m pip install -r tpu_gateway/requirements.txt
.deployment/tpu-env/bin/python -m unittest discover -s tpu_gateway -t .
make test
terraform -chdir=infrastructure/gcp-tpu init -backend=false
terraform -chdir=infrastructure/gcp-tpu validate
terraform -chdir=infrastructure/gcp-tpu test
```
