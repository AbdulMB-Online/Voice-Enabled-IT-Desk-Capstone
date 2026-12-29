# Live voice

One call with a person at a microphone, through the same agents, graph and guardrails as every other call. Why it works this way: [VOI-12](../adr/VOI-12-live-voice.md).

**No speech vendor is approved yet,** so `vendors_approved` is `false` and the command refuses to start. Everything here is tested with fake speech.

## Taking a call

```sh
python tools/runtime.py serve --data data/build --state .state/live.sqlite --port 8770
uv run python -m deskagent.cli live CALL-B033 --mode live --service-url http://127.0.0.1:8770
```

1. The command prints the address of a page. Open it in a browser on the same computer.
2. Press **Join the call** and allow the microphone. The desk speaks first.
3. Follow the caller card. When the desk asks for a number, you can say it or type it.

At the end, the command says whether a person must check a handoff that was not confirmed. Each call gets a new folder under `.state/live/`, and nobody can take the same call twice on one state file. Use a state file of its own, never one the checker will read.

It needs `--mode live`, the model keys ([models](llm.md)), and these:

| Variable | What it is |
|---|---|
| `DESK_VOICE__VENDORS_APPROVED` | `true`, set by a person once the vendors are approved |
| `DESK_VOICE__DEEPGRAM__API_KEY` | |
| `DESK_VOICE__AZURE__API_KEY`, `DESK_VOICE__AZURE__REGION` | The fallback. A call does not start without it |

The other settings are under `voice` in `base.yaml`: the order of the vendors, their models and voices, the page's port, how often a cut-off question is asked again, how sure unclear words count as, and every wait in seconds.

The packages are optional and large. `uv sync` installs them; `uv sync --no-group voice` leaves them out, and a scored run works without them.

## How it fits together

```
browser page ── adapters/voice/ ── VoiceLine ── adapters/live/ ── CallerChannel ── the rest of the desk
                Pipecat, vendors     (port)      LiveCaller           (port)
```

| File | Its job |
|---|---|
| `adapters/live/caller.py` | Is the `CallerChannel` of a live call. Asks the person and sends each turn to the mock service as well |
| `adapters/live/writes.py`, `agreements.py` | Holds a write back until the person and the service have both agreed to it |
| `adapters/live/replies.py` | Whether a reply is a yes, by the same rules as everywhere else |
| `adapters/live/holding.py` | "One moment while I check." |
| `adapters/voice/floor.py` | Who is speaking, what is an interruption, and when the caller has finished. No sound and no vendor in it |
| `adapters/voice/line.py` | The Pipecat pipeline |
| `adapters/voice/switching.py` | Gives a vendor up at its first reported error, for the rest of the call. Pipecat has tried to reconnect by then. Nothing a replaced recognizer still sends is used |
| `adapters/voice/vendors.py` | Sets up each vendor |
| `adapters/voice/page.py`, `page_files/` | The page. Bound to `127.0.0.1` in code |

**To add a vendor:** add it to `SpeechVendor` and `VoiceSettings` in `settings.py`, and a function to `vendors.py`. Its recognizer must mark the words it has settled on as `finalized`, as both do now, or no "yes" through it will ever count.

## When speech fails

| Down | What happens |
|---|---|
| A vendor, during a question | `SpeechSwitched`. The question is asked again from its first word, and nothing said to the cut-off one counts |
| A vendor that keeps dropping and coming back | A question is asked again `question_repeats` times (two). Cut off once more, speech counts as lost |
| A vendor, between a yes and its write | `has_spoken` is true, so the gateway stops the write and the question is asked again |
| Every vendor | `has_spoken` is true at once, so no write or push leaves. The next question raises `SpeechLost`. What was being said stops, the saved clip plays, the page shows its words, and the call is handed to `Q-APP-FOLLOWUP` with `dependency_down` |
| The browser | A hang-up, noticed within about four seconds even without a goodbye. No write or push leaves after it |

## The saved clip

`speech_lost.wav` says the words of `live.speech_lost` in `spoken.json`. `speech_lost.json` records those words and the file's hash, and a test fails when they no longer match. To change the words, make the sound again with [Piper](https://github.com/OHF-Voice/piper1-gpl) and the voice named in `speech_lost.json`, on your own computer, and update that file.

## In a test

- `FakeVoice` (`adapters/fake/voice.py`) is a scripted `VoiceLine`, for anything above the port.
- `tests/support/speech.py` has speech services that break when told to, for a real pipeline.
- `tests/support/browser.py` is a person's browser, over real WebRTC on this computer.
- `tests/support/virtual_time.py` runs the floor's waits without waiting.

## Limits

- **Not tried with a real vendor or a person yet.** The waits in `pace` are first guesses, to be set in the reading test.
- **The page is on loopback; the sound is not.** Browsers do not offer loopback for WebRTC, so the sound uses the computer's own network addresses. It is encrypted, and only the browser that joined through the page can connect. No outside server is asked for help.
- Azure gets no name hints, so names are heard less well after a switch.
- To check once Azure is approved: its recognizer may stop listening after a long silence without reporting an error.
- What a caller says aloud reaches the vendor before our secret filter sees it.
