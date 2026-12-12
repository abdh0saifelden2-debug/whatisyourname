# Running long commands (timeouts, and how to avoid them)

## The problem, measured

Across one session, background tasks split cleanly by shape:

| Shape | Outcome |
|---|---|
| The work itself is the background command (`nohup pytest ... &`) | completed up to **2393s (40 min)**, 9 of 11 succeeded |
| A *wrapper* that waits for the work (`while pgrep ...; do sleep 60; done`) | died at **exactly 1500.0s**, 1 of 8 succeeded |

`1500.0s` is `1500000ms` — a timeout value passed to the tool, not a system limit.

Verified directly:

- a 90-second timeout wrapping a 120-second `sleep` **did not kill it**; the
  command detached and completed;
- an unbroken 9-minute foreground loop is what actually gets cut off.

So the cost is not the work. It is issuing a single blocking call whose duration
exceeds the timeout given to it.

## The pattern

```bash
# Start it detached. Short timeout is fine -- bash returns immediately.
nohup .venv/bin/python -m pytest -p no:cacheprovider > /tmp/suite.txt 2>&1 &
echo "started $!"
```

Then poll the file, or wait on the background task:

```bash
grep -o "\[ *[0-9]*%\]" /tmp/suite.txt | tail -1   # progress
grep -aE "[0-9]+ (passed|failed)" /tmp/suite.txt   # result, once present
```

For the wait itself, use the background-task `wait` action rather than a `sleep`
loop. It blocks on *event completion* rather than burning a timeout window.

## For a dependency-bearing wait

If the result genuinely needs a loop, keep each call short and let it re-arm:

```bash
# 60s cap; returns either the result or a status, never blocks the session.
for i in $(seq 1 10); do
  pgrep -f "pytest -p no:cacheprovider" >/dev/null || break
  sleep 5
done
grep -aE "[0-9]+ passed" /tmp/suite.txt || echo "still running"
```

The rule that matters: **the bash command must not be expected to run longer than
its timeout.** Long work goes detached; the call returns; the session polls.

## Why the pytest suite is slow at all

Not this. The suite takes ~37 minutes because four Monte Carlo integration tests
take 246s of it — see
`plans/qlib-institutional-rigor-adoption-plan.md`, section "INVESTIGATION: the
slow tests". That is a separate, diagnosed issue with a documented two-part fix.
