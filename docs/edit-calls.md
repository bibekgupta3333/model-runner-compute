# Apply a Python call migration locally

## Ask the local optimizer for a preview

Start the optimizer on its default port 8787. From the repository root, run

```sh
python3 scripts/plan_edit.py app.py 'Change legacy.fetch_user calls to client.get_user'
```

The planner authenticates with `.deployment/optimizer/client.token` and
sends your description (up to 512 characters) and fixed instructions to
`qwen3-coder-30b` through the local proxy. Keep secrets out of the description.
The file path and contents stay on this computer. The planner validates the
returned rule, prints a local diff and never applies changes. Check the diff,
then use the explicit `--apply` command below if appropriate.

## Supply a rule directly

Ask the model for one JSON rule with two dotted names. Review the proposed
change before giving the CLI explicit names to write. Only send the migration
description to the model. Source files stay local.

```sh
printf '%s\n' '{"old":"legacy.fetch_user","new":"client.get_user"}' |
  python3 edit_calls.py --rule-stdin app.py
python3 edit_calls.py --old legacy.fetch_user --new client.get_user app.py
python3 edit_calls.py --old legacy.fetch_user --new client.get_user --apply app.py
git diff -- app.py
```

Both preview commands print a unified diff. The tool refuses `--apply`
with stdin. It only changes exact single-line callee spellings in Python
calls. It skips strings, comments, function references and differently
spaced names. It checks syntax and compares syntax trees without executing
the file. It cannot resolve imports, aliases or variable shadowing.
Verify the new name exists in each scope and run the project's tests.

Use a regular UTF-8 Python file in a trusted checkout. Apply checks for
intervening edits and replaces the file atomically, preserving permission
bits. Avoid concurrent writers. Replacement can discard extended attributes.

## Measure local transformation

Run `python3 edit_calls.py --benchmark` for a deterministic, in-memory
fixture of 1,000 functions. It checks every resulting byte against expected
source. Reported calls per second include parsing, transformation and
validation. The benchmark excludes network requests and model generation.
