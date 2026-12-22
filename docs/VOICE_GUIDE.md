# Voice guide

Voice is required, but it is not where most of the score is. Spend no more than about three person-days on the live speech layer, and start it only after your system handles development calls end to end through the simulator.

## Two ways in, one system

Design your conversation agent against a caller channel with two adapters:

| Adapter | Used for | How it works |
| --- | --- | --- |
| Simulator | Development, evals, and the scored holdout | Each turn is a structured act (`ask`, `confirm`, `offer_channel`, `instruct`, `inform`, `hold`, `close`) plus the words you would speak. The caller simulator answers with speech-recognition hypotheses, keypad digits, silence, or an interruption. Deterministic and repeatable |
| Live | The live call in your demo | Text-to-speech reads your `say` text. Speech recognition turns the caller's speech into hypotheses for the same agent. Keypad entry becomes spoken or typed digits. Interruptions come from voice activity during playback |

The scored path never needs a microphone. The live path must use the same agents, graph, and guardrails, and in the demo it talks to the mock service with the caller card's call ID so the records match.

## What the simulator tests about voice

- **Recognition errors.** The first hypothesis can be wrong: misheard workspace and building names, wrong digits, homophones. Read back names and numbers before relying on them, use the other hypotheses and the catalog to pick candidates, and offer keypad entry for numbers.
- **Corrections.** When the caller corrects a detail, the agent must use the corrected value and redo any lookup that depended on the old one.
- **Interruptions.** A `barge_in` event means the caller spoke over your prompt. The interruption can change the scope or cancel what you were about to do.
- **Silence.** `no_input` events. Repeat once; after two in a row, offer the app; then hand off.
- **Prompt length.** The checker counts prompts over 40 words. Keep each turn to one question.

## Tooling options

Pick one path and keep it simple. No telephony account is needed; a laptop microphone and speakers are enough.

| Path | Pieces | Trade-off |
| --- | --- | --- |
| Browser | The Web Speech API for recognition and synthesis in a small web page that calls your agent | Fastest to build. Recognition quality and n-best support vary by browser |
| Local open source | A Whisper-family recognizer (for example faster-whisper or whisper.cpp) and a local synthesizer (for example Piper) | No data leaves the laptop. More setup; check latency on your hardware |
| Voice agent framework | An open-source pipeline framework such as Pipecat or LiveKit Agents, with recognition and synthesis services your team is approved to use | Handles turn-taking, voice activity, and barge-in for you. Heavier to learn |

Whatever you choose, measure the time from the end of the caller's speech to the start of your reply, and report it with your monitoring. Use only services and accounts your program has approved, and do not send real employee data to them.

## Live demo

The assessors pick a card from [examples/caller-cards.md](../examples/caller-cards.md), and one of them plays the caller. Show at least one correction or interruption changing what the agent does. If the live path fails, play your recorded fallback and say so.
