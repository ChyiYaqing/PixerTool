# Progress Bar

A title, a full-width progress bar and a line such as `60%   Step 3/5`. Drive it from a script that runs `pixer-hub run` after each step of a deploy, build or other job.

## Options

| Name | Type | Default | Meaning |
| --- | --- | --- | --- |
| `title` | string | `"Deploying PixerTool"` | Heading above the bar. |
| `done` | integer | `3` | Steps finished so far. Values outside 0..`steps` are clamped. |
| `steps` | integer | `5` | Total steps, at least 1. |

## Data and privacy

No files, no network. Everything shown comes from the options.

## Preview

The gallery preview uses the defaults (3 of 5 steps).

```bash
pixer-hub check hub/apps/progress-bar --out-png preview.png
for done in 0 1 2 3 4 5; do
  pixer-hub run progress-bar --host 192.168.1.42 --set title="Deploying my app" --set done=$done --set steps=5
done
```

Adapted from `examples/progress.py`. The original looped over every step itself; here each `pixer-hub run` draws one frame, so the caller decides when a step is done.
