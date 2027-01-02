# LLM adapter, fallback models and prompts

**Date:** 2026-12-25 · **Status:** Accepted by Abdul in the grilling session. **The model order is Proposed** until live availability and our evals confirm it. The choice of clouds was listed as a team decision, so Dheepthi and Sanket still have to agree it. Sanket also reviews the three changed prompts.

**Context:** Decision 9 fixes the rules: one `LLMPort`, roles instead of model names, at least one fallback, one deadline for the whole list, and never a fallback because of what an answer says. It leaves open which clouds, what a model may be sent, how prompts and data are combined, and what an offline run does. It builds on [VOI-4](VOI-4-ports-and-fakes.md), [VOI-6](VOI-6-resilience.md) and [VOI-22](VOI-22-incident-matching.md).

**Decision**

- **Two clouds.** Azure OpenAI first, Claude on Amazon Bedrock as the backup. One cloud going down no longer takes out every model, which closes decision 9's open point. This replaces the build plan's "Bedrock, Vertex or both".

| Role | First | Backup |
|---|---|---|
| Conversation, Summary | gpt-6-luna | Claude Haiku 5.5 |
| Triage | gpt-6.1-terra | Claude Sonnet 5.5 |
| Critic | gpt-6.2-sol | Claude Opus 5.5 |

  **Changed 2026-12-31, as an experiment:** the backups are the same OpenAI models on Bedrock, and for two roles the backup starts beside a slow first model. See [OpenAI backups on Bedrock](openai-backup-on-bedrock.md).

  **Changed 2027-01-02:** Conversation asks gpt-6.1-terra first. See [A larger model for Conversation](terra-reads-callers.md).

- **Everything sent to a model is screened once, before any provider.** Only the secret value is hidden, and the words around it stay, so a symptom in an incident survives. When a suspected secret cannot be isolated safely, no provider is contacted and the agent takes its "no model" path. The strict filter for caller speech is unchanged.
- **Instructions and data never mix.** The system message is the prompt file, word for word. The user message is the screened data as JSON. This holds for every provider. It lowers the risk of prompt injection and does not remove it: authority checks, reply validation and the guard gateway stay as they are.
- **Prompts are versioned and never edited.** `prompts.lock` names the version in use and pins the hash of every version kept. The loader refuses to start on a changed file, and on a blank such as `{text}` in a prompt in use. `symptom`, `same_symptom` and `compromise` move to version 2.
- **Every reply is checked twice:** by the provider against a strict schema, then by our contract.
- **A safety-policy block ends the request.** No other model is asked. Azure's content filter and a Claude refusal that names a policy category are blocks. An ordinary refusal moves on to the next model.
- **Rate limits have their own cooldown, one per model.** A 429 is an answer, so the breaker does not count it. A model is not asked again before its `Retry-After` has passed, and the wait is taken only if it fits in the time left. Repeated 429s rest the model for longer. None of this touches the identity service's 429, which stays final (decision 5).
- **Time is kept back for the backup.** Conversation has 4 seconds and the other roles 6, for the whole list. The first model must stop early enough to leave a reserve, set for each role: 1.5 seconds for Conversation, 2 for Summary, 2.5 for Triage and 3 for the Critic, whose backup is the slowest. All are settings, to be revisited once latency is measured. **Changed 2026-12-29:** Conversation now has 6.5 seconds, 5 of them for the first model. Only 26% of 353 recorded openings were answered within the 2.5 seconds it had, and 95% within 5. The total stays below the 7 seconds at which a live caller hears the second holding phrase.
- **Sign-in is explicit for each provider.** Azure uses an endpoint and a key, shared by all deployments, and any deployment can have its own. Bedrock uses an API key or AWS credentials, as named in config. Keys are `SecretStr` from `DESK_` variables. Offline needs none.
- **A deployed run never depends on a person signing in.** With AWS credentials, only sources that renew or last without a person are accepted: a role, a web identity or access keys. Single sign-on is refused at startup.
- **Live and deployed runs send each model one tiny request before the first call.** The run stops if a role has no working model, and warns about each model that failed. `check-models` does the same on its own.
- **Offline replays recorded answers.** With no recording for a request, a run counts it and goes on as if no model answered, and a test fails. A recording keeps the answer and a hash of the question, never the question.

**Assumed, and confirmed with the decisions**

- A screened request that is blocked counts as `ModelUnavailable`, so no agent has to change.
- A wrong key or an unknown model moves to the next one and logs an error, because trying again cannot fix it.
- Short-term Bedrock keys last 12 hours at most, or as long as the session that made them, so one is created just before a run.
- VOI-7 builds recording, replay and the harness's live mode. VOI-29 records the build-set openings.

**Rejected:** Vertex (nobody has a project, and Azure already covers a second cloud); filling caller text into blanks in a prompt (untrusted text would sit among our instructions); the caller filter for service text (it removed the symptom from "connection drops after the token prompt"); blocking every text that holds a secret (one careless incident note would hand off every matching call); counting a 429 in the breaker (it is an answer); failing an offline run on a missing recording (nobody could run it until all were recorded); Microsoft Entra ID for now (we have only keys and endpoints; it would be one more sign-in mode in the Azure adapter).

**Consequences**

- An unusual way of writing a secret into an incident can still pass the filter. **This is accepted:** people are expected not to share passwords, the possible wordings never end, and a stricter filter would block ordinary fault reports. We do not add a pattern for each new wording. No incident in the build set mentions a secret.
- The filter would rather block than leak, so an incident that says "password is" followed by an ordinary word hands off.
- If both models of a role are resting or down, the agent takes its degraded path. With no Critic, nothing is written.
- We cannot tell when a Bedrock key expires. The startup check shows only that it works now.
- An assumed AWS role is refused in a deployed run, because it may rest on a single sign-on login.
- Left out: prompt caching (the prompts are shorter than the smallest size that is cached) and the canary token in the build plan (VOI-26 can add it with the red-team tests).
