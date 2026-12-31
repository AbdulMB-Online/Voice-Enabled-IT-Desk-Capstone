"""How the page looks. One style sheet inside the page: no font, picture or file is fetched.

The colours for parts of a whole were checked for readers who see colour differently, in light and
in dark. A mark never tells by colour alone: each has its name or its figure beside it.
"""

STYLE = """
:root { color-scheme: light dark; --page: #f4f5f7; --surface: #ffffff; --text: #191919;
  --quiet: #666666; --line: #e7e7e7; --axis: #c2c2c2; --one: #257de0; --two: #f47230;
  --three: #00b894; --rest: #a3a3a3; --good: #0aac23; --bad: #dc3c3d; --warn: #fbb315;
  --good-ink: #006c10; --bad-ink: #b3261e; --tip: #191919; --tip-text: #ffffff;
  --shadow: 0 1px 2px rgba(11, 11, 11, .06), 0 6px 20px rgba(11, 11, 11, .04); }
@media (prefers-color-scheme: dark) { :root { --page: #0b0b0b; --surface: #191919;
  --text: #efefef; --quiet: #9c9c9c; --line: #303030; --axis: #474747; --one: #338ced;
  --two: #e76624; --three: #00a888; --rest: #6b6b6b; --good-ink: #53c556; --bad-ink: #f08a8a;
  --tip: #efefef; --tip-text: #191919; --shadow: none; } }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 80rem; padding: 2rem 1.5rem 3rem; background: var(--page);
  color: var(--text); font: 15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
header { margin-bottom: 1.25rem; }
h1 { margin: 0; font-size: 1.7rem; letter-spacing: -.01em; }
header p { margin: .2rem 0 0; color: var(--quiet); }
h2 { font-size: 1rem; font-weight: 600; margin: 0 0 .75rem; }
p { margin: .5rem 0 0; }
.quiet, details { color: var(--quiet); font-size: .87rem; }
.warning { margin: 0 0 1rem; padding: .6rem .8rem; border-left: 4px solid var(--warn);
  border-radius: 6px; background: color-mix(in srgb, var(--warn) 14%, var(--surface)); }

.tiles { display: grid; gap: 1rem; margin-bottom: 1rem;
  grid-template-columns: repeat(auto-fit, minmax(11rem, 1fr)); }
.tile, section { background: var(--surface); border: 1px solid var(--line);
  border-radius: 12px; box-shadow: var(--shadow); }
.tile { padding: .9rem 1rem 1rem; }
.tile p { margin: 0; }
.tile .label, .tile .detail { color: var(--quiet); font-size: .82rem; }
.tile .value { margin: .15rem 0; font-size: 1.7rem; font-weight: 650; line-height: 1.2; }
.tile small { display: block; margin-bottom: -.1rem; color: var(--quiet); font-size: .82rem;
  font-weight: 500; }
.mark { display: inline-grid; place-items: center; width: 1.3rem; height: 1.3rem;
  border-radius: 50%; background: var(--rest); color: #ffffff; font-size: .8rem;
  vertical-align: .22em; }
.mark.met { background: var(--good); } .mark.missed { background: var(--bad); }

main { display: grid; gap: 1rem; grid-template-columns: repeat(6, minmax(0, 1fr)); }
section { grid-column: span 2; padding: 1.1rem 1.2rem 1.2rem; min-width: 0; }
section.half { grid-column: span 3; } section.wide { grid-column: 1 / -1; }
@media (max-width: 70rem) { section { grid-column: span 3; } }
@media (max-width: 44rem) { section, section.half { grid-column: 1 / -1; } }

.scroll { overflow-x: auto; } .wide table { min-width: 44rem; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: .38rem .8rem .38rem 0; vertical-align: top; }
thead th { color: var(--quiet); font-size: .82rem; font-weight: 500;
  border-bottom: 1px solid var(--axis); }
tbody th { font-weight: 400; }
.scroll tbody tr + tr > * { border-top: 1px solid var(--line); }
.number { text-align: right; font-variant-numeric: tabular-nums; }

.bars th { width: 44%; } .bars .number { width: 1%; padding-right: 0; }
.bar { vertical-align: middle; } .bar div { padding: 4px 0; }
.bar span { display: block; height: 12px; min-width: 2px; background: var(--one);
  border-radius: 0 4px 4px 0; }

.hero { margin: 0 0 .9rem; color: var(--quiet); }
.hero b { margin-right: .1rem; color: var(--text); font-size: 3.2rem; font-weight: 650;
  line-height: 1; letter-spacing: -.02em; }
.split { display: flex; gap: 2px; width: 100%; }
.seg { flex: 0 0 0; min-width: 3px; }
.split.tall { height: 28px; }
.tall .seg { padding-left: .5rem; border-radius: 4px; color: #ffffff; font-size: .82rem;
  font-weight: 600; line-height: 28px; white-space: nowrap; }
.split.thin { height: 8px; min-width: 7rem; margin-top: .45rem; }
.thin .seg:first-child { border-top-left-radius: 4px; border-bottom-left-radius: 4px; }
.thin .seg:last-child { border-top-right-radius: 4px; border-bottom-right-radius: 4px; }
.one { background: var(--one); } .two { background: var(--two); }
.three { background: var(--three); } .rest { background: var(--rest); }
.legend { display: flex; flex-wrap: wrap; gap: .3rem 1.4rem; margin: .7rem 0 0; padding: 0;
  list-style: none; color: var(--quiet); font-size: .9rem; }
.legend b { margin-left: .25rem; color: var(--text); }
.key { display: inline-block; width: .7rem; height: .7rem; margin-right: .4rem;
  border-radius: 3px; }

.meter { --fill: var(--rest); display: block; height: 8px; width: 9rem; max-width: 100%;
  margin: .4rem 0 .2rem; border-radius: 4px;
  background: color-mix(in srgb, var(--fill) 22%, var(--surface)); }
.meter.met { --fill: var(--good); } .meter.missed { --fill: var(--bad); }
.fill { display: block; height: 100%; min-width: 2px; border-radius: 4px;
  background: var(--fill); }
.goal { position: absolute; top: -4px; bottom: -4px; width: 2px; margin-left: -1px;
  border-radius: 1px; background: var(--text); }

.state, .pill { --tone: var(--rest); display: inline-block; padding: .08rem .6rem;
  border-radius: 999px; background: color-mix(in srgb, var(--tone) 16%, var(--surface)); }
.state { white-space: nowrap; }
.state.met, .pill.good { --tone: var(--good); } .state.missed, .pill.bad { --tone: var(--bad); }
.pill.good::before { content: "\\2713\\00a0"; color: var(--good-ink); }
.pill.bad::before { content: "\\2715\\00a0"; color: var(--bad-ink); }

.columns { margin-top: 2.4rem; }
.plot { display: flex; height: 9rem; border-bottom: 1px solid var(--axis); }
.col { flex: 1 1 0; display: flex; align-items: flex-end; justify-content: center;
  padding: 0 1px; }
.col span { position: relative; display: block; width: 100%; min-height: 2px;
  border-radius: 4px 4px 0 0; background: var(--one); }
.col b { position: absolute; bottom: 100%; left: 50%; padding-bottom: 2px;
  transform: translateX(-50%); font-size: .78rem; font-weight: 600; }
.axis { position: relative; height: 1.6rem; color: var(--quiet); font-size: .78rem;
  font-variant-numeric: tabular-nums; }
.axis span { position: absolute; top: .3rem; transform: translateX(-50%); white-space: nowrap; }
.axis .first { transform: none; } .axis .last { transform: translateX(-100%); }
details { margin-top: .6rem; } summary { cursor: pointer; } details table { margin-top: .4rem; }

[data-tip] { position: relative; }
[data-tip]:hover { z-index: 3; }
.seg:hover, .col:hover span, .bar div:hover span {
  box-shadow: inset 0 0 0 99px rgba(255, 255, 255, .16); }
[data-tip]:hover::after { content: attr(data-tip); position: absolute; z-index: 2; left: 0;
  bottom: calc(100% + 6px); padding: .3rem .6rem; border-radius: 6px; background: var(--tip);
  color: var(--tip-text); font: 500 .8rem/1.3 system-ui, -apple-system, "Segoe UI", sans-serif;
  white-space: nowrap; pointer-events: none; box-shadow: 0 2px 10px rgba(0, 0, 0, .25); }
.late[data-tip]:hover::after { left: auto; right: 0; }
"""
