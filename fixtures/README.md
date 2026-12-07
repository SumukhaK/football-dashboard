# Fixtures

Sample telemetry for the console's `fixture` source: 24 hours of the backend's
log lines ending at `2026-10-08T18:00:00Z`, written in the format and with the
values of `contract/telemetry-events.json` and `guide/telemetry-contract.md`.

## Files

- **events.jsonl**: about 3,200 log lines, one JSON object per line, sorted by
  time. Every line of a request shares its `request_id` and `trace_id`. Lines
  outside requests (startups, refreshes, data freshness) have neither.
- **traces.json**: the traces of the 18 assistant chats in `events.jsonl` (ten
  on `/v2/assistant/chat`, eight on `/v2/assistant/chat/stream`), with the span
  names from contract section 4. Retries are `retry` span events.
- **error_groups.json**: the crashes and 5xx errors in `events.jsonl`, grouped
  by exception type (4 groups).
- **platform_events.json**: Cloud Run events: an instance start for each
  revision, then an out-of-memory and a container exit.
- **crashlytics_events.json**: 16 Android app events in the shape of the
  Crashlytics BigQuery export, over the six days before the end: two fatal
  issues, a non-fatal timeout and an ANR. The console shifts them so the newest
  is now.

## What happens in the sample day

- Revision `football-api-00041-kav` starts with the assistant failed, so its
  two chats get 503 with `component.degraded`.
- The 04:00 refresh fails twice against football-data.co.uk and falls back to
  the previous match data; the 05:00 refresh works and reloads the match data.
- Revision `football-api-00042-wum` starts at 06:00 with every component loaded.
- One chat retries Ollama twice then answers, one gives up after three
  attempts, one hits the tool round limit and answers without tools.
- Ten chats after 06:00 stream their answer. Eight report a first word: four
  model-path answers around 1.1 to 1.5 s, three tool answers around 2.2 to 3.7 s,
  and one slow tool answer at 11.2 s. One is refused by the safety check, and one
  fails mid-answer with a plain WARNING line and no `answer`. Both return 200.
- One account is locked out after five failed sign-ins (03:12).
- One client is rate limited in a burst of 30 requests (11:40).
- The instance runs out of memory at 17:42.

## Regenerating

```bash
uv run python scripts/make_fixtures.py
```

The generator uses seed 7, so the output is byte-identical every run.
`tests/scripts/test_make_fixtures.py` fails if the committed files differ from
a fresh generation, and checks every line against the contract's values.
