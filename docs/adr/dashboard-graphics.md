# Dashboard: graphics on the page

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for a page with graphs and skipped the grilling session. The chart forms were chosen while building and are listed under the assumptions. It builds on [VOI-18](VOI-18-dashboard.md) and changes nothing that it decided.

**Context:** The page held every number of a run, as tables and thin bars. It was hard to read at a glance, and nothing on it showed how a run split up or how its calls were spread.

**Decision**

- **Still one file with no script.** Every graphic is HTML and CSS that the renderer writes. The page fetches no font, picture or library, and its content policy still forbids everything but its own style sheet. VOI-18 rejected a chart library, and that stands.
- **The page opens with six figures:** calls finished, targets met, checker violations, model cost a call, turn time and what the guards stopped. Each is also in its own section below.
- **Violations at the top come from the target,** not from the count. A run that worked no calls is "not measured" in both places, never a clean 0.
- **"Where the calls went" is one bar in three parts:** contained, handed off, and a new incident or a specialist ticket. Calls the checker expected and the run never finished are a fourth part, "No result". The parts add up to the number the contained share is taken from.
- **Each measured target has a meter:** the run as a fill, and the goal as a line. A share is drawn out of all calls. Anything else is drawn out of a quarter more than the larger of the run and the goal, so the line is never at the very end. A target that was not measured has no meter.
- **Two new sections, "How long calls took" and "What calls cost",** count the calls in ranges of a round width. Each has the same numbers as a table that opens on a click. The cost section says how many of its costs are limits.
- **The models table draws how each role was answered:** first choice, a backup, or no answer.
- **A mark says its figures when the pointer is on it.** The text is in an attribute that the style sheet shows, so it needs no script. Every such figure is also on the page as text.
- **No colour tells anything alone.** A state has its mark and its word, and a part of a bar has its name in a legend. The three colours for parts were checked for readers who see colour differently, on the light and the dark page.
- **Nothing new is shown.** The summary has the same fields as before, so the test that looks for private fields still covers the page.

**Rejected:** a donut for how calls ended (nine kinds of ending are too many to tell apart, and ranked bars compare them better); a chart library or inline script (VOI-18); one colour for each kind of ending or queue (the colours would change with the kinds a run happens to have); a graph of speed (two numbers are read faster from the table and the meter).

**Consequences**

- Without a script there is no filter and no sorting of the calls table. That would reverse part of VOI-18.
- A tooltip needs a pointer. A reader with a keyboard or a touch screen reads the same figures as text.
- The widths of the columns are chosen from the largest value, so two runs may show different ranges.
- The style sheet uses `color-mix`, which browsers have had since 2023.

**Assumed**

- A part of the tall bar prints its share only when it is a tenth of the whole or more, so the text always fits.
- At most thirteen columns, with a width of 1, 2 or 5 times a power of ten.
- "Stopped by guards" at the top counts what was stopped, and names the attempts to give the desk orders beside it, because those are noticed and not stopped.
- The turn time at the top is "not measured" for an offline run, as its target is.
