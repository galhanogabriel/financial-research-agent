# Reliability profile of recorded runs (2026-11)

Milestone V, stage S2. This document describes how reliably the FRA ran in the recorded runs it
produced between 2026-09-28 and 2026-10-20: retries, unfinished runs, latency and estimated cost.
It is a description of a historical sample, not a forecast and not a service-level claim. It
recommends no change to the retry policy (see "What this does not support").

Every figure below is printed by `evals/reliability_profile.py`. Figures are labelled:

- **Measured**: counted or timed from the saved traces.
- **Inferred**: a conclusion from measured facts plus knowledge of the code; stated with its reasoning.
- **Estimated**: computed from a model (here, the pricing table), not observed.

## Sample and caveats

- **Source**: the local `runs/` folder, one sub-folder per run, each with a `trace.jsonl` timeline
  written by `fra.trace`. `runs/` is not in the repository (it is git-ignored), so the sample can
  be re-profiled only on the machine that holds it. The input fingerprint below identifies it.
- **Size and period**: 184 run folders with a trace, dated 2026-09-28 to 2026-10-20 (dates come
  from the folder names; the trace records only elapsed milliseconds).
- **Provider and model**: Gemini `gemini-3.1-flash-lite`, free tier, through the OpenAI-compatible
  endpoint. One provider, one model, one tier: nothing here generalises to another model, a paid
  tier or another period.
- **Mixed origins**: 174 of the runs belong to the six recorded evaluations in `evals/results/`
  (three Phase 1 evaluations, two Phase 2 campaign files and the Phase 2.5 chat evaluation); 10 are
  development runs and probes. The questions are a small fixed set of evaluation questions about
  seven large US companies (plus one unknown ticker), repeated, so the sample is narrow.
- **Code versions differ**: the runs span many commits (Phase 1 to Phase 2.5). The retry policy
  below is unchanged since the first commits (2026-09-27), but prompts and modes changed.
- **One client**: every run was made from the owner's development machine; network conditions on
  that side are not recorded.

Input fingerprint (sha256 over the sorted folder names and each trace's sha256):
`dee31b6b5b0fb3eb75a989cadd80905a428f1fff033929103e47eec3978ea26b`

## Retry policy in force (from the code, not the traces)

`fra.data.http.send_with_retries`, used by both the SEC client and the LLM adapter:

- At most 3 retries after the first attempt (4 attempts in total), then the typed error is raised.
- Retried: 429 unless it looks like a daily quota, 500/502/503/504, timeouts, network errors.
  Never retried: other 4xx.
- Delay: the server's `Retry-After` in seconds if given (capped at 60 s), otherwise 2, 4, 8 s
  plus up to 1 s of random jitter.
- LLM timeout 120 s per attempt (5 s to connect) by default.

Each retry writes a `retry` event with the URL, attempt number, the typed error's name and the
planned delay. **It does not record the HTTP status**: `SourceUnavailable` is used both for 5xx
responses and for network errors, so the traces cannot separate the two.

## Results

### Overall (measured)

| Measure | Value |
|---|---|
| Run folders with a trace | 184 |
| Runs with a `run_start` event | 181 |
| Finished runs (`run_end` present) | 168 |
| Unfinished runs (no `run_end`) | 16 |
| Retries, total | 256 |
| Retries by host | generativelanguage.googleapis.com: 256 |
| Retries by reason | SourceUnavailable: 253, RequestTimeout: 3 |
| Runs with at least one retry | 119 of 184 (65%) |
| Planned backoff, total | 945 s |
| SEC data requests served from the local cache | 277 |
| SEC data requests sent over the network | 33, all HTTP 200 |
| LLM call latency (n=434) | median 8.2 s, p90 47.5 s, max 176.8 s |
| Elapsed time of finished runs (n=168) | median 46.1 s, p90 100.0 s, max 197.8 s |
| LLM calls per finished run | median 2, max 5 |

How to read three of these:

- **LLM call latency** is timed by the client around the whole call, *including* failed attempts
  and the backoff between them. A slow call is therefore often a retried one, not a slow model:
  in run `20261016-170334`, the first call took 62.8 s, of which the first attempt failed after
  about 57 s and the backoff was 2.6 s.
- **Planned backoff** sums the `delay_s` each retry announced; the time actually slept is not
  recorded (it should be the same, since the delay is passed straight to `sleep`).
- **Elapsed time** is the time of a run's last event, measured from the start of the trace; it
  includes SEC requests, LLM calls, retries and validation.

### Estimated cost (estimated)

| Measure | Value |
|---|---|
| Estimated cost per finished run (n=168) | median $0.00173, p90 $0.00320, max $0.00546 |

The cost is tokens multiplied by the prices in `fra.llm.pricing`, computed at run time and saved
in `run_end`. The free tier billed nothing for these runs. The figure shows what the same token use
would cost at those list prices, and that every run stayed far below the $0.10 per-run limit.

### By mode (measured)

| Mode recorded in `run_start` | Runs | Finished | Runs with a retry | Retries |
|---|---|---|---|---|
| workflow | 29 | 25 | 11 | 22 |
| agent | 31 | 29 | 24 | 51 |
| chat (agent, inside `fra chat`) | 45 | 40 | 37 | 103 |
| not recorded | 79 | 74 | 47 | 80 |

**Inferred**: 76 of the 79 "not recorded" runs predate the `mode` field (2026-09-28 to 2026-10-06,
before the agent existed) and therefore ran the workflow; the other 3 are agent-loop probes with no
`run_start` (see below). The mode rows are not a fair comparison of workflow against agent: the
agent and chat runs make more LLM calls per run, and they ran on days with more outages. The
controlled comparison is the Phase 2 campaign (PHASE-2 §10.10), not this table.

### By evaluation (measured)

| Result file in `evals/results/` | Runs | Finished | Runs with a retry | Retries |
|---|---|---|---|---|
| 20260930-1453-f6fad0a (Phase 1) | 24 | 24 | 15 | 22 |
| 20261001-1547-f6fad0a (Phase 1) | 24 | 23 | 15 | 29 |
| 20261006-1117-d08766d (Phase 1, baseline v2) | 24 | 23 | 13 | 23 |
| 20261016-1423-df1b49a (Phase 2, stopped after 3 outages) | 3 | 0 | 3 | 9 |
| 20261016-1550-df1b49a (Phase 2 campaign) | 54 | 52 | 29 | 57 |
| 20261020-1613-ae0a9de (Phase 2.5 chat) | 45 | 40 | 37 | 103 |
| not in a recorded evaluation | 10 | 6 | 7 | 13 |

The chat row's 103 retries agree with the figure recorded for the Phase 2.5 evaluation
(`docs/PROGRESS.md`), which is a consistency check on the script.

### Unfinished runs (measured, one point inferred)

The traces do not record the error that ends a run (it is printed, not traced), but the
evaluation files do, for the runs they contain. The script prints both:

| Run folder | Mode | `run_start` | Retries | Final error recorded by an evaluation |
|---|---|---|---|---|
| 20261001-153639 | workflow (inferred) | yes | 3 | SourceUnavailable (HTTP 503) |
| 20261006-111648 | workflow (inferred) | yes | 3 | SourceUnavailable (HTTP 503) |
| 20261013-162758 probe-agent-loop | – | no | 1 | not recorded |
| 20261013-162818 probe-agent-loop | – | no | 1 | not recorded |
| 20261013-162827 probe-agent-loop | – | no | 0 | not recorded |
| 20261014-145424 | agent | yes | 3 | not recorded (not in an evaluation) |
| 20261016-142357 | workflow | yes | 3 | SourceUnavailable (HTTP 503) |
| 20261016-142427 | agent | yes | 3 | SourceUnavailable (HTTP 503) |
| 20261016-142456 | workflow | yes | 3 (one a timeout) | SourceUnavailable (HTTP 503) |
| 20261016-161333 | workflow | yes | 3 | SourceUnavailable (HTTP 503) |
| 20261016-161702 | workflow | yes | 3 | SourceUnavailable (HTTP 503) |
| 20261020-161537 | chat | yes | 5 | SourceUnavailable (HTTP 503) |
| 20261020-162511 | chat | yes | 3 | SourceUnavailable (HTTP 503) |
| 20261020-163018 | chat | yes | 5 | SourceUnavailable (HTTP 503) |
| 20261020-164706 | chat | yes | 3 | SourceUnavailable (HTTP 503) |
| 20261020-165344 | chat | yes | 3 | SourceUnavailable (HTTP 503) |

- **3 are not research runs**: the `probe-agent-loop-*` folders written by
  `evals/probe_agent_loop.py`, which has no `run_start`/`run_end` (measured: the events are absent).
- **13 are research runs; all 13 had at least 3 retries, all on the LLM endpoint** (measured).
- **12 of the 13 ended on HTTP 503 from the LLM endpoint**, as recorded by their evaluation
  (measured). The 13th (2026-10-14, a manual agent run) is in no evaluation, so its final error is
  unknown; its 3 `SourceUnavailable` retries make an outage the likely cause (inferred).
- With 3 retries the 4th failure ends the request, which is what these runs show. Two chat turns
  show 5 retries because the retries were spread over more than one LLM call.
- Only the final error carries a status. For the 253 `SourceUnavailable` retries, the traces
  cannot say how many were 503s and how many network errors.

## What the data shows

- **All observed retries were on the LLM provider.** 256 of 256. None on the SEC.
- **The SEC result is a small sample.** Most SEC data came from the local HTTP cache: only 33
  requests reached sec.gov, and all 33 returned 200. "No SEC retries" means no failure in 33
  requests, not a measured SEC reliability.
- **Provider unavailability is common on this tier.** 65% of runs needed at least one retry, and
  in 13 of the 181 research runs (7%) the retries were not enough.
- **Latency is dominated by retries and the provider**: the median LLM call is 8.2 s, but one in
  ten takes 47.5 s or more, and finished runs take 46 s at the median and 100 s at p90.
- **Cost is small and predictable**: under $0.006 per run at list prices, in every run.
- **No rate-limit (429) or quota retries were recorded**: every retry reason is
  `SourceUnavailable` or `RequestTimeout`.

## What this does not support

- **No retry-policy change.** More retries or longer backoff would trade latency for completion,
  but the traces do not show how long outages lasted, nor whether the failures were 5xx or network
  errors, so the effect of a change cannot be estimated from them. Any change is a runtime change
  (Tier 3) and would need its own evidence.
- **No comparison of providers, models or tiers.** Only one was measured.
- **No forecast.** Provider availability changes over time; the sample is three weeks old.
- **No outage-duration estimate.** The traces show retries and their planned delays, not when the
  provider recovered.

## Open finding S2-F1 (not tested, not fixed)

While planning S2, reading `fra.data.http.backoff_delay` showed that a `Retry-After` header with
a negative number or `nan` is passed straight to `time.sleep`, which raises `ValueError` for both
(checked in plain Python). A server sending such a header would therefore end the request with an
untyped `ValueError` instead of a retry or a typed error. Low severity: no recorded run contains
such a header, and well-behaved servers do not send one. By the owner's decision it stays an open
finding for a future decision: no test demonstrates it and no fix is made in S2. Recorded in
`docs/PROGRESS.md` (Milestone V, S2).

## Reproducing

On the machine that holds `runs/`, from the repository root, offline:

```
uv run python evals/reliability_profile.py
```

It reads `runs/*/trace.jsonl` and, from `evals/results/*.json`, the run-folder names and the final
errors recorded there; it makes no network request and writes nothing; it prints the tables above as Markdown. Check that the
printed input fingerprint equals the one in this document; if it differs, the sample has changed
(a run was added, removed or edited) and the figures no longer correspond. Options: `--runs <dir>`
and `--results <dir>`. Percentiles use `statistics.quantiles(n=100)` (the exclusive method); with a
different method p90 values would move slightly.
