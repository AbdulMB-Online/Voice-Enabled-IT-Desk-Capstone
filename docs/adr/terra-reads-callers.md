# A larger model for Conversation

**Date:** 2027-01-02 · **Status:** Abdul asked for it and skipped the grilling session. To be reviewed in the pull request. It amends the model order in [VOI-7](VOI-7-llm-adapter.md). How it works: [Models](../components/llm.md).

**Context:** In live voice calls the slowest part of a reply was the model reading the caller: 2.5 seconds at the median with gpt-6-luna. gpt-6.1-terra, which Triage already uses, answers sooner. With `read_caller` v1 it left out more workspace names, mostly when the caller gave the name of a team they had joined.

**Decision**

1. **Conversation asks gpt-6.1-terra first,** at low effort. Its backup is the same model on Bedrock, as for the other roles.
2. **`read_caller` v2 says more about two details.** The name of a team or project the caller needs access for is a workspace. Something with a name that does not work is a service, even when its name is made of ordinary words.
3. **The time limits stay as they are.** They were set for a slower model and can be tightened once the backup has been tried in this role.

**Results**

| | luna, v1 | terra, v1 | terra, v2 |
|---|---|---|---|
| Build-set openings, details right | 963 of 1,018 (94.6%) | 951 of 1,016 (93.6%) | 978 of 1,018 (96.1%) |
| Workspaces | 122 of 131 | 107 of 131 | 121 of 131 |
| Services | 111 of 140 | 112 of 138 | 123 of 140 |
| Median and 95th percentile | 2.75 and 4.4 s | 1.44 and 2.29 s | 1.44 and 2.25 s |
| 100 openings with unseen wording, details right | 93.2% | not run | 95.8% |

The [full live run](../components/evals.md#the-live-run-with-a-larger-conversation-model-2027-01-02) passed every gate and 349 of 355 calls.

**Rejected**

- **A first draft of v2 that changed only the line about workspaces.** It found 123 workspaces, but only 99 services.
- **A rule to copy every name whole.** Terra sometimes shortens "Huddle Meetings" to "huddle", which fits two services. The rule helped on build-set openings chosen because terra had missed them (35 misses against 40), and not on 250 with unseen wording (38 against 34). A version that does worse there is not kept ([VOI-29](VOI-29-real-model-openings.md)).

**Consequences**

- Model cost goes from about USD 0.0042 to 0.0060 a call.
- A shortened name is asked for again. When two problems are told at once, the answer can name the other one. In `CALL-B137` the desk then proposed a ticket for the wrong service, and the Critic refused it. Code could look for the whole name in the need's own words. That is not built.
- The backup has not been tried in this role: the AWS sign-in had run out.
