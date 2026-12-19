# Stop or remove the GCP TPU stack

Run commands from the Mac checkout used for [deployment](gcp-tpu.md).
Keep Terraform state, the local settings and the client token until cleanup
finishes. The default stack name is `runner-tpu`, region `us-west4` and
zone `us-west4-a`. Replace the project ID below.

```sh
export PROJECT_ID=your-project-id
export STACK=runner-tpu
export ZONE=us-west4-a
```

## End a session

```sh
python3 tpu.py stop
python3 tpu.py status
```

Stop pauses new chat requests, lets active leases drain and waits for
deletion of both the VM and Flex-start request. Deletion can take several
minutes. A stopped and paused gateway requires `python3 tpu.py warm`
to resume. The pause persists across scheduled starts. An idle worker keeps billing until stopped or the serving window closes.
A request that times out can still have created resources. Verify in GCP.

```sh
gcloud compute tpus tpu-vm list --project "$PROJECT_ID" --zone "$ZONE" \
  --format='table(name,state)'
gcloud compute tpus queued-resources list --project "$PROJECT_ID" --zone "$ZONE" \
  --format='table(name,state.state)'
```

Check that neither list includes `$STACK-worker`. A suspended queue still
needs removal. The HTTPS service, queue for controller tasks, scheduler,
network, database, secrets, registry and cache persist after stop.

## Remove everything managed by this stack

This permanently removes cached weights, compilation artifacts, images,
credentials, and controller state. Confirm the project, stack and bucket
contents before running the command. Keep the Mac connected until it exits.

```sh
terraform -chdir=infrastructure/gcp-tpu output
python3 tpu.py destroy --confirm "$PROJECT_ID/$STACK"
terraform -chdir=infrastructure/gcp-tpu state list
```

The script pauses the worker, purges the dedicated cache, destroys the
Terraform stack and removes the generated OpenCode overlay and local
token. Cloud Run networking can delay subnet deletion. If Terraform
reports pending dependencies, wait and retry from the same checkout.
Do not delete a shared project or disable APIs used by other applications.
Project APIs, Google-managed service identities and provider-retained
logs can remain. The CLI leaves local Docker build layers, the virtual
environment, Terraform provider cache and state backups on your Mac.
Deleted Cloud Tasks queue names can take time to become reusable.

## Recover if the gateway is unreachable

Use `python3 tpu.py refresh` for missing credentials. If the controller
cannot run, pause the scheduler and task queue, stop client traffic,
and inspect the two lists above. Restrict manual deletion to the matching
worker and project. A force-delete interrupts any active inference.

```sh
gcloud scheduler jobs pause "$STACK-idle" --location us-west4 --project "$PROJECT_ID"
gcloud tasks queues pause "$STACK" --location us-west4 --project "$PROJECT_ID"
# For a Flex-start request, remove the queue and the TPU together.
gcloud compute tpus queued-resources delete "$STACK-worker" --force \
  --project "$PROJECT_ID" --zone "$ZONE"
# Only for a standalone on-demand VM or confirmed orphan without a queue.
gcloud compute tpus tpu-vm delete "$STACK-worker" --project "$PROJECT_ID" --zone "$ZONE"
```

Recheck both lists. For recovery, resume both jobs with the corresponding
`resume` commands before testing the gateway. For permanent removal with
an unusable gateway, verify the worker is gone, inspect the bucket, then
delete only that bucket's contents and review the Terraform destroy plan.

```sh
BUCKET=$(terraform -chdir=infrastructure/gcp-tpu output -raw bucket)
gcloud storage ls "gs://$BUCKET"
# Only when nonempty and confirmed dedicated to this stack
gcloud storage rm --recursive "gs://$BUCKET/**"
terraform -chdir=infrastructure/gcp-tpu destroy
```

After manual removal, retire the generated credentials and local overlay
under `.deployment/gcp-tpu/` and archive the matching state securely.
