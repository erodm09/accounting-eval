"""Render a static HTML page of agent quality over time from a history JSONL file.

One panel per scenario suite (runs on different scenario sets are not comparable, so they are
never drawn on one axis). In each panel every run is a dot at its overall pass rate with its
scenario-level 95% CI as a bar, coloured by model. A table below lists every run with per-family
pass rates. No JavaScript and no external assets: the file can be committed and opened anywhere.
"""

from __future__ import annotations

import html
from collections import OrderedDict

# Reference palette, first three categorical slots (validated all-pairs in both modes for dot plots).
SERIES = [("#257de0", "#338ced"), ("#f47230", "#e76624"), ("#00b894", "#00a888")]
OTHER = ("#8a8a8a", "#9c9c9c")

W, H = 720, 260
PAD_L, PAD_R, PAD_T, PAD_B = 48, 16, 16, 56


def _esc(x) -> str:
    return html.escape(str(x))


def _pct(x) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def _model_of(row: dict) -> str:
    return row.get("model") or row.get("agent") or "?"


def _panel(rows: list[dict], slot: dict[str, int]) -> str:
    """Dot + CI bar per run; x is run order within the suite (timestamps cluster too tightly to space by time)."""
    pw, ph = W - PAD_L - PAD_R, H - PAD_T - PAD_B
    y = lambda v: PAD_T + ph * (1 - v)
    n = len(rows)
    step = pw / max(n, 1)
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Pass rate per run with 95% confidence intervals">']
    for v in (0, 0.25, 0.5, 0.75, 1.0):
        out.append(f'<line class="grid" x1="{PAD_L}" x2="{W - PAD_R}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>')
        out.append(f'<text class="tick" x="{PAD_L - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{v:.0%}</text>')
    for i, r in enumerate(rows):
        cx = PAD_L + step * (i + 0.5)
        s = slot.get(_model_of(r), -1)
        cls = f"s{s}" if s >= 0 else "sx"
        lo, hi = (r.get("ci95") or [r["pass_rate"], r["pass_rate"]])
        tip = (f"{_model_of(r)} · {r.get('timestamp', '')[:16].replace('T', ' ')} · pass {_pct(r['pass_rate'])} "
               f"(95% CI {_pct(lo)}–{_pct(hi)}) · critical {r.get('critical_failures', 0)} · "
               f"{r.get('n_scenarios', '?')} scenarios × {r.get('repeats', '?')}")
        out.append(f'<g class="mark {cls}"><title>{_esc(tip)}</title>'
                   f'<rect class="hit" x="{cx - step / 2:.1f}" y="{PAD_T}" width="{step:.1f}" height="{ph}"/>'
                   f'<line class="ci" x1="{cx:.1f}" x2="{cx:.1f}" y1="{y(lo):.1f}" y2="{y(hi):.1f}"/>'
                   f'<line class="ci" x1="{cx - 5:.1f}" x2="{cx + 5:.1f}" y1="{y(lo):.1f}" y2="{y(lo):.1f}"/>'
                   f'<line class="ci" x1="{cx - 5:.1f}" x2="{cx + 5:.1f}" y1="{y(hi):.1f}" y2="{y(hi):.1f}"/>'
                   f'<circle class="dot" cx="{cx:.1f}" cy="{y(r["pass_rate"]):.1f}" r="5"/></g>')
        label = _model_of(r).replace("claude-", "")
        out.append(f'<text class="tick" x="{cx:.1f}" y="{H - PAD_B + 18}" text-anchor="middle">{_esc(label)}</text>')
        out.append(f'<text class="tick sub" x="{cx:.1f}" y="{H - PAD_B + 34}" text-anchor="middle">'
                   f'{_esc(r.get("timestamp", "")[:10])}</text>')
    out.append("</svg>")
    return "".join(out)


def render_trend(rows: list[dict]) -> str:
    rows = [r for r in rows if r.get("pass_rate") is not None]
    rows.sort(key=lambda r: r.get("timestamp", ""))
    models = list(OrderedDict.fromkeys(_model_of(r) for r in rows))
    slot = {m: i for i, m in enumerate(models[: len(SERIES)])}  # fixed order of first appearance; never cycled
    suites: "OrderedDict[str, list[dict]]" = OrderedDict()
    for r in rows:
        suites.setdefault(r.get("suite") or "unversioned", []).append(r)

    css_vars_light = "".join(f"--s{i}:{c[0]};" for i, c in enumerate(SERIES)) + f"--sx:{OTHER[0]};"
    css_vars_dark = "".join(f"--s{i}:{c[1]};" for i, c in enumerate(SERIES)) + f"--sx:{OTHER[1]};"
    dark = (f"color-scheme:dark;--surface:#191919;--text-1:#efefef;--text-2:#9c9c9c;--rule:#333333;"
            f"--grid:#2a2a2a;{css_vars_dark}")
    style = f"""
:root{{color-scheme:light;--surface:#ffffff;--text-1:#191919;--text-2:#666666;--rule:#e2e2e2;--grid:#efefef;{css_vars_light}}}
@media (prefers-color-scheme: dark){{:root:not([data-theme="light"]){{{dark}}}}}
:root[data-theme="dark"]{{{dark}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--surface);color:var(--text-1);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:760px;margin:0 auto;padding:32px 16px 48px}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:16px;margin:32px 0 4px}}
p.note{{color:var(--text-2);margin:0 0 12px;font-size:14px}}
.legend{{display:flex;gap:16px;flex-wrap:wrap;margin:12px 0 4px;font-size:13px;color:var(--text-1)}}
.legend span::before{{content:"";display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px;vertical-align:-1px;background:var(--c)}}
svg{{width:100%;height:auto;display:block}}
.grid{{stroke:var(--grid);stroke-width:1}}
.tick{{fill:var(--text-2);font-size:11px}} .tick.sub{{font-size:10px}}
.mark .hit{{fill:transparent}} .mark:hover .hit{{fill:var(--grid)}}
.ci{{stroke-width:2;stroke-linecap:round}}
.dot{{stroke:var(--surface);stroke-width:2}}
{''.join(f'.s{i} .ci{{stroke:var(--s{i})}} .s{i} .dot{{fill:var(--s{i})}}' for i in range(len(SERIES)))}
.sx .ci{{stroke:var(--sx)}} .sx .dot{{fill:var(--sx)}}
.table-wrap{{overflow-x:auto}}
table{{border-collapse:collapse;width:100%;font-size:13px;font-variant-numeric:tabular-nums}}
th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid var(--rule);white-space:nowrap}}
th{{color:var(--text-2);font-weight:600}} td.num,th.num{{text-align:right}}
"""
    legend = "".join(f'<span style="--c:var(--s{slot[m]})">{_esc(m)}</span>' for m in slot)
    if len(models) > len(SERIES):
        legend += '<span style="--c:var(--sx)">other models</span>'

    body = ['<h1>Agent eval trend</h1>',
            '<p class="note">Overall pass rate per run, with the scenario-level 95% confidence interval. '
            'Each panel is one version of the scenario suite: results on different suites are not comparable. '
            'Hover a run for details; the table below has every number.</p>',
            f'<div class="legend">{legend}</div>']
    for suite, rs in suites.items():
        n_sc = rs[-1].get("n_scenarios", "?")
        body.append(f'<h2>Suite {_esc(suite)} · {n_sc} scenarios</h2>')
        body.append(_panel(rs, slot))

    fams = sorted({f for r in rows for f in (r.get("families") or {})})
    head = "".join(f'<th class="num">{_esc(f)}</th>' for f in fams)
    trs = []
    for r in reversed(rows):
        lo, hi = r.get("ci95") or [None, None]
        cells = "".join(f'<td class="num">{_pct((r.get("families") or {}).get(f))}</td>' for f in fams)
        cost = r.get("cost_usd")
        trs.append(f'<tr><td>{_esc(r.get("timestamp", "")[:16].replace("T", " "))}</td><td>{_esc(_model_of(r))}</td>'
                   f'<td>{_esc(r.get("suite", ""))}</td><td class="num">{_pct(r["pass_rate"])}</td>'
                   f'<td class="num">{_pct(lo)}–{_pct(hi)}</td><td class="num">{r.get("critical_failures", 0)}</td>'
                   f'{cells}<td class="num">{"" if cost is None else f"${cost:.2f}"}</td>'
                   f'<td>{_esc(r.get("git_sha", ""))}</td></tr>')
    body.append('<h2>All runs</h2><div class="table-wrap"><table><thead><tr><th>When (UTC)</th><th>Model</th>'
                f'<th>Suite</th><th class="num">Pass</th><th class="num">95% CI</th><th class="num">Critical</th>{head}'
                f'<th class="num">Cost</th><th>Commit</th></tr></thead><tbody>{"".join(trs)}</tbody></table></div>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>Agent eval trend</title>'
            f'<style>{style}</style></head><body><main>{"".join(body)}</main></body></html>')
