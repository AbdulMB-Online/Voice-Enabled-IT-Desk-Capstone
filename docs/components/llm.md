# Models: fallback, prompts and recordings

Every request to a model goes through `LLMPort`. Code: `deskagent/adapters/llm/`. Why it works this way: [VOI-7](../adr/VOI-7-llm-adapter.md). **The backups and their early start are an experiment:** [OpenAI backups on Bedrock](../adr/openai-backup-on-bedrock.md).

| Role | First, on Azure OpenAI | Backup, on Amazon Bedrock | Time for both | The backup starts |
|---|---|---|---|---|
| `conversation` | gpt-6.1-terra | gpt-6.1-terra | 6.5 s | after 3 s, beside the first |
| `triage` | gpt-6.1-terra | gpt-6.1-terra | 6 s | after 2 s, beside the first |
| `critic` | gpt-6.2-sol | gpt-6.2-sol | 10 s | when the first fails, or is stopped after 5 s |
| `summary` | gpt-6-luna | gpt-6-luna | 6 s | when the first fails, or is stopped after 4 s |

A backup also starts as soon as the first model fails.

## Using it from an agent

```python
reply = await llm.complete(context, ModelRole.TRIAGE, "symptom", question, SymptomReply)
```

- The question and the reply are contracts. The question is sent as JSON, apart from the prompt.
- Check every ID and code in the reply yourself. The adapter checks only its shape.
- Every failure is a `PortError`. Take your degraded path; never ask again.

| Error | Meaning |
|---|---|
| `ModelUnavailable` | No model answered in time |
| `ModelInputBlocked`, a kind of `ModelUnavailable` | The question may hold a secret that cannot be cut out. No provider was contacted |
| `ModelRefused` | Every model declined |
| `ModelBlocked`, a kind of `ModelRefused` | A safety policy stopped it, so no other model was asked |
| `ReplyDidNotFit` | No model answered in the right shape |

## What happens to a request

1. Every text in the question is screened (`guardrails/model_input.py`). A secret becomes `[withheld]` and the words around it stay. A quoted value is hidden whatever its words are. When the text says a secret is given but not where it ends, as in "falcon is my password", nothing is sent.
2. The role's models are asked in order, in one of two ways:
   - **In turn.** The first must stop early enough to leave the role's `fallback_reserve_seconds` for the next. When the first fails sooner, the backup gets all the time left.
   - **Overlapping,** when the role sets `next_model_after_seconds`. The backup starts that long after a slow model, which keeps going, and each has until the deadline. The one still going when the other answers is stopped. The reserve is not used.
3. The first reply that fits the contract is the answer, whatever it says. A Critic's no is final. The Critic may not overlap, because a quick yes from one model could overtake a slower no from the other. The app refuses to start with that setting.

| What went wrong | Same model again? | Next model? |
|---|---|---|
| Timed out, unreachable, or the provider is failing | Yes, if attempts and time are left | Yes |
| Rate limited (429) | Yes, if the wait it asks for fits | Yes. The model rests until that wait is over. A waiting call checks again before it sends, because another call may have been told to wait longer |
| Ordinary refusal, or a reply that does not fit | No | Yes |
| Wrong key, unknown model or a rejected request | No | Yes, and an error is logged |
| Stopped by a safety policy | No | No |

In an overlap, a safety policy that stops either model ends the request for both.

A breaker for each model counts only the first row. It does not count a model that was overtaken, because that model may only have been slow. A model that is resting, or whose breaker is open, is passed over at once. Roles that share a model share both.

The trace names the model that answered and why each earlier one did not: `skipped=[azure.gpt-6-luna: timed_out]`, or `overtaken` if it was still going. The log has the same in one line.

## Prompts

One file for each version in `deskagent/prompts/`, pinned in `prompts.lock`. To change a prompt:

1. Copy it to a new file, such as `symptom.v3.md`, and edit the copy. Never edit a version that is pinned.
2. Add the version and its SHA-256 (`shasum -a 256 FILE`) to `prompts.lock`, and set `current`.
3. Record its answers again. Answers to the old version no longer match.

A prompt holds instructions only. A blank such as `{text}` stops the app.

## Setting up the clouds

Set these for `live` or `deployed`. Offline needs none. The app does not read a `.env` file by itself: copy `.env.example` to `.env`, fill it in, and put `--env-file .env` after `uv run`.

| Variable | What it is |
|---|---|
| `DESK_AZURE__ENDPOINT`, `DESK_AZURE__API_KEY` | Shared by all deployments. Any address copied from Azure works |
| `DESK_AZURE__SMALL__DEPLOYMENT`, also `MEDIUM`, `LARGE` | The deployment's name in Azure, if it is not the model's name |
| `DESK_AZURE__SMALL__ENDPOINT`, `..._API_KEY` | Only for a deployment with its own |
| `DESK_BEDROCK__SIGN_IN` | `api_key` or `aws_credentials`. `live` uses `aws_credentials` unless you set this |
| `DESK_BEDROCK__API_KEY` | For `api_key`. A short-term key lasts 12 hours at most, so make it just before a run |
| `DESK_BEDROCK__PROFILE`, `DESK_BEDROCK__REGION` | For `aws_credentials`, the AWS profile. The region is us-east-2 |

An OpenAI model on Bedrock takes a key, not AWS credentials. With `aws_credentials` the app makes one for each request, good for 15 minutes, so nothing is renewed during a run. The AWS sign-in itself still runs out: `aws sso login --profile NAME`. Claude models on Bedrock also work, for an AWS account that may use them. Ours may not.

With `aws_credentials`, unset `AWS_BEARER_TOKEN_BEDROCK` and `ANTHROPIC_AWS_API_KEY`, or the app stops. A deployed run refuses AWS single sign-on and assumed roles, because they may need a person.

```sh
uv run python -m deskagent.cli check-models --mode live --service-url http://127.0.0.1:8770
```

This sends each model one tiny paid request, prints `ok` or the reason, and exits 2 if a role has no working model. A live or deployed run does the same before its first call.

## Recording and replaying

```sh
uv run python evals/policy_set/make_sample.py       # 40 calls in .state/sample
uv run python -m harness run --mode live --data .state/sample --labels .state/sample/labels.json --record evals/recordings
```

Offline runs answer from `evals/recordings`. A recording is found by a hash of the prompt, the reply's shape and the screened question, so it stops matching when any of them changes. The question is not kept. The model is not checked: an ordinary offline run uses every recording directly in that folder, whichever model answered, and the later line wins. Only the [openings command](#one-model-on-the-openings) keeps to one model. An answer that may hold a secret is not recorded.

With no recording, a run goes on as if no model answered and counts it. See `not_recorded` in `summary.json`, and `models.json` in the run folder. The openings and the live runs of the 40-call sample and of the whole build set are recorded. Where two runs answered the same question, the later answer is kept, and an answer to an older version of a prompt is dropped. The latest runs of the whole build set are in [evals](evals.md#the-live-run-that-asks-what-goes-wrong-2026-12-30).

## One model on the openings

```sh
uv run python -m harness openings --mode live --model first          # says how many paid requests it needs
uv run python -m harness openings --mode live --model first --yes    # sends them, and scores the answers
uv run python -m harness openings --mode offline --model first       # scores what is recorded, free
```

`--model backup` does the same for the backup, which must pass on its own. Each call is started on a scratch service, its opening is read, and nothing else happens. If a run stops halfway, start it again: only what is missing is asked. This command never uses an answer recorded from another model. Settings are under `models.recording`.

| Model | Recorded in |
|---|---|
| `first` | `evals/recordings`, which offline runs replay |
| `backup` | `evals/recordings/backup`, which they do not |

The result lists every miss as `wrong`, `missed` or `check` (probably misheard, so look at the call). It also counts answers that came later than a call would wait, requests that failed and calls that could not start. The last two are scored as missed, so look at them before blaming the model. Both clouds need a sign-in in the environment, even to ask one.

**After a prompt change,** also run openings held back from the build set, and look only at the totals. Never read their wording.

```sh
uv run python evals/policy_set/make_policy_set.py --seed 29 --fresh --data .state/fresh --labels .state/fresh/labels.json
uv run python -m harness openings --mode live --model first --data .state/fresh --recordings .state/fresh/first --totals --yes
```

## Measuring how long they take

Each answer is logged with its time: `critic asked review v1: azure.gpt-6.2-sol answered in 2.10 s`. In a harness run the log is `app.txt`. The time covers the whole request, with any model that failed first. To time a backup alone, list it first for one run with `DESK_MODELS__ROLES__CRITIC__MODELS`.

Then set `DESK_MODELS__ROLES__CRITIC__DEADLINE_SECONDS` and `..._FALLBACK_RESERVE_SECONDS`, or the same for another role.

## In a test

- **An agent:** use `ScriptedLLM` ([ports](ports.md)), or `NoModel` for a model that is down.
- **Recorded answers:** `RecordedLLM(..., strict=True)` fails the test when a recording is missing.
- **The adapter:** `Bench` in `tests/support/models.py` runs two scripted models with no waiting. `tests/support/clouds.py` answers as each cloud does, on a local port.

## Limits

- Conversation, Triage and the Critic have answered real questions on both clouds. Summary has not.
- **While Azure accepts requests but never answers, every overlapping request waits for the backup's start.** The breaker does not count an overtaken model, so it never opens. In the 40-call sample, half of the Conversation answers then took over 4.6 seconds, against 2.2 normally, with gpt-6-luna in that role. All were answered.
- **The first Conversation model needs up to 3.5 seconds.** Of 483 timed requests in the full live run of 2027-01-02, half were answered within 1.5 seconds and 95% within 2.4. The backup starts after 3, and has not been tried in this role ([A larger model for Conversation](../adr/terra-reads-callers.md)).
- **The first Critic model needs up to 5 seconds.** Of 348 timed reviews, sent four at a time, 94% were answered within 3 seconds and all within 5.
- **The same model on both clouds makes the same kinds of mistake.** The backup covers an outage or a slow answer, not a wrong one.
- What an overtaken request cost is not in the trace, so the dashboard's cost is a little low.
- The Summary limits are first guesses.
- An unusual way of writing a secret into an incident can pass the screen, such as "password is correct horse", where an ordinary word follows "is" with no quotes. So can one split between two fields. This is accepted ([VOI-7](../adr/VOI-7-llm-adapter.md)): do not add a pattern for each new wording.
- The check at startup shows that a key works now, not that it will last the run.
- After `--recover`, `models.json` counts only the recovered part.
