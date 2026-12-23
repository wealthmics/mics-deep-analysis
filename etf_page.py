"""
The fund page of the deep analysis app, opened from the MICS ETF screener.

The screener's feed (etfs.json) supplies the verdict, costs, size, returns and peers, so this
page always agrees with the screen that surfaced the fund. Yahoo adds what a daily export
cannot: the full price record, drawdowns, risk against the S&P 500, and what the fund holds.
If Yahoo has nothing the page still opens, with the feed's figures alone.

    funds(feed) -> {isin: fund}
    yahoo_symbol(fund) -> str | None
    compute(fund, feed, by_isin, symbol, hist, profile, bench, stocks, yahoo_map) -> ctx
    build(ctx) -> html
"""

import re

import index_page as ipg
import page as pg
import risk as rk
from page import esc, f, minus, note, read

STOCK_FEED = 'https://wealthmics.github.io/Stock-Screener'
SUFFIX = {'LSE': '.L', 'LSIN': '.L', 'XETR': '.DE'}
CONDITIONS = ['Trend turning up', 'Not yet stretched', 'RSI between 50 and 70', 'Gaining pace',
              'Room below its 52 week high', 'Volume confirms']
STAGE_SAYS = {
    'Early': 'The trend is just turning up, which is the stage the screener looks for.',
    'Established': 'The uptrend is well established. The easy part of the move may be behind it.',
    'Extended': 'The price has run well ahead of its average, so a pause would be normal.',
    'No clear trend': 'The price is between its averages, so timing gives no strong reason to act or to wait.',
    'Downtrend': 'The price is below both averages. A buyer now is going against the trend.',
}


LAYOUT = ('<style>.an.etf .grid>div>.card{flex:0 0 auto}.an.etf .wide{margin-top:12px;overflow-x:auto}'
          '.an.etf .wide td,.an.etf .wide th{padding-left:10px;padding-right:10px}'
          '.an.etf .wide td:first-child{min-width:260px}</style>')


def funds(feed):
    cols = feed['cols']
    return {r[0]: dict(zip(cols, r)) for r in feed['rows']}


def yahoo_symbol(fund):
    """Yahoo's symbol, worked out by the screener from the fund's US, London or Xetra line.
    None means look the ISIN up."""
    if fund.get('ys'):
        return fund['ys']
    t = str(fund['t'])
    if fund['type'] == 'US':
        return t.replace('.', '-')
    suffix = SUFFIX.get(fund.get('ex'))
    return t + suffix if suffix and re.fullmatch(r'[A-Z0-9]+', t) else None


def side(fund):
    return 'US' if fund['type'] == 'US' else 'EU'


def figures(fund, feed):
    """Each pillar with the figures behind it: [(name, weight, score, [(figure, score)])]."""
    out, i = [], 0
    for k, (name, labels) in enumerate(feed['parts'].items()):
        vals = [(lab, fund['det'][i + j]) for j, lab in enumerate(labels) if fund['det'][i + j] is not None]
        i += len(labels)
        out.append((name, feed['weights'][name], fund['pil'][k], vals))
    return out


def peers(fund, by_isin, n=8):
    """The best scored funds doing the same job on the same side, with this one kept in."""
    pool = [x for x in by_isin.values() if x['g'] == fund['g'] and side(x) == side(fund) and x['sc'] is not None]
    pool.sort(key=lambda x: (-x['sc'], -(x['aum'] or 0)))
    rank = next((sum(o['sc'] > fund['sc'] for o in pool) + 1 for x in pool if x['isin'] == fund['isin']), None)
    show = pool[:n]
    if fund['isin'] not in {x['isin'] for x in show}:
        show = show[:n - 1] + [fund]
    return show, rank, len(pool)


def _plain(ix):
    """One index is written several ways: 'MSCI World Index - USD - Benchmark TR Net', 'MSCI World'."""
    t = re.sub(r' - (benchmark .*|usd|eur|gbp|chf|jpy)(?= -|$)', '', ix.lower())
    t = re.sub(r' - (usd|eur|gbp|chf|jpy)$', '', t)
    return re.sub(r'\s+', ' ', re.sub(r'\bindex\b', '', t)).strip(' -')


def same_index(fund, by_isin, n=6):
    """Other funds on exactly the same index, cheapest first."""
    ix = fund.get('ix')
    if not ix or 'No Underlying' in ix:
        return []
    pool = [x for x in by_isin.values() if x['ix'] and _plain(x['ix']) == _plain(ix) and x['isin'] != fund['isin'] and x['lev'] == fund['lev']
            and x['hedge'] == fund['hedge']
            and x['cost'] is not None and (x['aum'] or 0) >= 5e7]
    return sorted(pool, key=lambda x: (x['cost'], -(x['aum'] or 0)))[:n]


# (field, label, kind, higher is better)
PEER_MEASURES = [('cost', 'Cost a year', 'pct2', False), ('r1', '1 year return', 'pct', True),
                 ('r3', '3 year return', 'pct', True), ('r5', '5 year return', 'pct', True),
                 ('vol', 'One month volatility', 'pct2', False), ('top', 'Top 10 weight', 'pct', False),
                 ('aum', 'Assets', 'money', True), ('trd', 'Traded a day', 'money', True)]
NO_PEERS = ('Leveraged and inverse', 'Not classified', 'Single stock products')


def show(v, kind):
    return money(v) if kind == 'money' else pct(v, 2 if kind == 'pct2' else 1)


def peer_stats(fund, by_isin):
    """Quartiles of the rated funds doing the same job on the same side, and where this one sits."""
    if fund['g'] in NO_PEERS:
        return {}
    pool = [x for x in by_isin.values() if x['g'] == fund['g'] and side(x) == side(fund) and x['sc'] is not None]
    out = {}
    for key, _, _, higher in PEER_MEASURES:
        v = sorted(x[key] for x in pool if x[key] is not None)
        if len(v) < 5:
            continue
        def at(q):
            i = q * (len(v) - 1)
            return v[int(i)] + (v[min(int(i) + 1, len(v) - 1)] - v[int(i)]) * (i - int(i))
        q1, q2, q3, me = at(.25), at(.5), at(.75), fund[key]
        band = None
        if me is not None:
            band = 'on the median' if me == q2 else ('better' if (me > q2) == higher else 'worse') + ' than the median'
            if (me >= q3 if higher else me <= q1) and me != q2:
                band = 'best quarter'
            elif (me <= q1 if higher else me >= q3) and me != q2:
                band = 'weakest quarter'
        out[key] = {'p25': q1, 'median': q2, 'p75': q3, 'n': len(v), 'band': band or '-'}
    return out


def peer_sides(ctx):
    """The measures on which the fund beats its peer group median, and those on which it does not."""
    good, bad = [], []
    for key, label, _, higher in PEER_MEASURES:
        v, s = ctx['f'][key], ctx['stats'].get(key)
        if v is None or not s or v == s['median']:
            continue
        (good if (v > s['median']) == higher else bad).append(label[0].lower() + label[1:])
    return good, bad


def peer_reading(ctx):
    good, bad = peer_sides(ctx)
    n = len(good) + len(bad)
    if not n:
        return 'There are too few rated funds in this group to compare with.'
    say = f'Ahead of the peer group median on {len(good)} of {n} measures'
    return say + (': ' + ', '.join(good) if good else '') + '.' + (f' Behind on {", ".join(bad)}.' if bad else '')


def peer_bars(ctx):
    """The company page's bars: navy for the fund, a gold line for the peer group median."""
    rows = ''
    for key, label, kind, _ in PEER_MEASURES:
        v, s = ctx['f'][key], ctx['stats'].get(key)
        if v is None or not s or s['median'] <= 0:
            continue
        wide = max(v, 0) / s['median'] * pg.MEDIAN_AT
        cap = ('<span style="position:absolute;right:4px;top:3px;font-size:9px;font-weight:700;color:#fff">&#9656;</span>'
               if wide > 100 else '')
        rows += (f'<div class="brow"><div class="bl">{label}</div><div class="bt"><i style="width:{min(wide, 100):.1f}%"></i>'
                 f'<u style="left:{pg.MEDIAN_AT:.0f}%"></u>{cap}</div><div class="bv num">{show(v, kind)}</div>'
                 f'<div class="bp num">{show(s["median"], kind)}</div></div>')
    return rows


def look_through(holdings, stocks, yahoo_map):
    """Match the fund's largest holdings to the stock screener: who is superinvestor held,
    and the quality and price of the part we can see."""
    entries = (stocks or {}).get('stocks') or {}
    by_symbol = {}
    for key, e in entries.items():
        if str(e.get('ccy')).upper() == 'USD' and e.get('country') == 'United States':
            by_symbol[str(e.get('ticker')).replace('.', '-').upper()] = (key, e)
    for isin, sym in (yahoo_map or {}).items():
        if isin in entries and isinstance(sym, str):
            by_symbol[sym.upper()] = (isin, entries[isin])
    rows = []
    for h in holdings:
        key, e = by_symbol.get(str(h['symbol']).upper(), (None, None))
        rows.append({**h, 'key': key, 'stock': e})
    seen = sum(h['weight'] or 0 for h in rows)
    held = sum(h['weight'] or 0 for h in rows if h['stock'] and h['stock'].get('marquee'))
    def avg(field, harmonic=False):
        v = [(h['weight'], h['stock'][field]) for h in rows
             if h['stock'] and h['weight'] and (h['stock'].get(field) or 0) > (0 if harmonic else -1e9)
             and h['stock'].get(field) is not None]
        w = sum(a for a, _ in v)
        if not v or w < seen * 0.5:             # under half of what we can see is not a reading
            return None
        return w / sum(a / b for a, b in v) if harmonic else sum(a * b for a, b in v) / w
    return {'rows': rows, 'seen': seen, 'marquee': held, 'pe': avg('pe', True), 'roe': avg('roe'),
            'known': bool(entries)}


def compute(fund, feed, by_isin, symbol, hist, profile, bench, stocks=None, yahoo_map=None):
    info = (profile or {}).get('info') or {}
    entry = {'id': None, 'name': fund['n'], 'etf': symbol, 'index': None, 'alt': [],
             'ccy': info.get('currency') or fund['ccy'],
             'region': 'United States' if fund['type'] == 'US' else 'Other'}
    ctx = ipg.compute(entry, None, hist, profile, bench)
    show, rank, of = peers(fund, by_isin)
    ctx.update({'f': fund, 'symbol': symbol, 'pillars': figures(fund, feed), 'peers': show, 'rank': rank,
                'rank_of': of, 'stats': peer_stats(fund, by_isin), 'same': same_index(fund, by_isin), 'alt': by_isin.get(fund.get('alt')),
                'as_of': feed.get('as_of'), 'marquee_as_of': feed.get('marquee_as_of'),
                'preferred': feed['preferred'], 'acceptable': feed['acceptable'],
                'screener': feed.get('screener') or 'https://wealthmics.github.io/ETF-Screener/',
                'look': look_through(ctx['fund']['holdings'], stocks, yahoo_map)})
    return ctx


def held_by(x, top=None):
    """Who holds the fund, from the ETF feed. Names exactly as extracted from Dataroma."""
    return pg.holders_text({'marquee_holders': [{'name': h[0], 'pct': h[1]} for h in x.get('hb') or []]}, top)


def money(v):
    return 'n/a' if v is None else '$' + f(v, 'money')


def pct(v, dp=None):
    return 'n/a' if v is None else minus(f'{v:.{dp}f}%' if dp is not None else f(v, 'pct'))


# ---------------------------------------------------------------------- the reading -----
def reading(ctx):
    """What supports the fund, what counts against it, and what to check before acting."""
    x, s, c, v = ctx['f'], [], [], []
    w5 = (ctx.get('windows') or {}).get('5Y') or {}
    if x['trk'] is not None and abs(x['trk']) >= 0.05:
        (s if x['trk'] > 0 else c).append(
            f'It returned {abs(x["trk"]):.2f} points a year {"more" if x["trk"] > 0 else "less"} than the '
            f'typical fund on the same index.')
    cheaper = [p for p in ctx['same'] if x['cost'] is not None and p['cost'] < x['cost'] - 0.02
               and side(p) == side(x)]
    if cheaper:
        p = cheaper[0]
        c.append(f'{p["t"]} tracks the same index for {p["cost"]:.2f}% a year against {x["cost"]:.2f}% here.')
    elif x['cost'] is not None and ctx['same']:
        s.append(f'At {x["cost"]:.2f}% a year it is among the cheapest funds on its index.')
    if (x['aum'] or 0) >= 1e9 and (x['trd'] or 0) >= 1e7:
        s.append(f'It is large and easy to trade: {money(x["aum"])} in assets and {money(x["trd"])} traded a day.')
    if x['type'] == 'US' and x['f3'] is not None and abs(x['f3']) >= 5:
        (s if x['f3'] > 0 else c).append(
            f'Investors {"added" if x["f3"] > 0 else "withdrew"} {abs(x["f3"]):.0f}% of its assets in three months.')
    if x['stage'] in ('Early', 'Established'):
        s.append(f'Momentum: {x["stage"].lower()}.')
    elif x['stage'] == 'Downtrend':
        c.append('It is in a downtrend, below both its averages.')
    if (x['top'] or 0) >= 50 and (x['nh'] or 0) > 1:
        c.append(f'The ten largest holdings are {x["top"]:.0f}% of the fund, so a few names decide the result.')
    worst = (w5.get('dd') or {}).get('worst_pct')
    if worst is not None and worst <= -35:
        c.append(f'Its worst fall in five years was {abs(worst):.0f}%.')
    if x['mk'] == 'Specific exposure' and (x['mt'] or 0) >= 1:
        s.append(f'{x["mh"]} superinvestor{"s hold" if x["mh"] > 1 else " holds"} it, at up to {x["mt"]:.1f}% of a portfolio.')
    c += [z for z in x['flags']]
    if x['type'] == 'US':
        v.append('Tax. A US listed fund can expose a non-US investor to US estate tax and higher dividend '
                 'withholding. ' + (f'Consider {ctx["alt"]["t"]} instead.' if ctx['alt'] else ''))
    elif x['type'] == 'UCITS' and x['hedge'] == 'Hedged':
        v.append('This share class is currency hedged. Check it is hedged to the currency the client needs.')
    v.append('The bid-ask spread at the time of the trade, which neither source gives reliably.')
    if x['type'] != 'US':
        v.append(f'Which listing to trade. This page uses {x["ex"]} in {x["ccy"]}; the fund has {x["lines"]} '
                 f'listing{"s" if x["lines"] != 1 else ""}.')
    if x['lev'] and x['lev'] != 'Non-leveraged':
        v.insert(0, 'The daily reset. A leveraged or inverse fund can lose money over time even when the view is right.')
    return list(dict.fromkeys(s))[:5], list(dict.fromkeys(c))[:5], list(dict.fromkeys(v))[:4]


# ---------------------------------------------------------------------- HTML ------------
def _link(x, text=None):
    return f'<a class="back" href="?view=etf&amp;isin={esc(x["isin"])}" target="_self">{esc(text or x["t"])}</a>'


def _verdict(ctx):
    x = ctx['f']
    tone = {'Preferred': 'buy', 'Acceptable': 'hold', 'Weak': 'sell'}.get(x['v'], 'na')
    rows = ''
    for name, weight, score, vals in ctx['pillars']:
        if score is None:
            rows += (f'<tr><td class="lab">{name}<small>{weight}% of the score</small></td><td class="num">n/a</td>'
                     f'<td></td><td class="why">Does not apply to this fund, or no data.</td></tr>')
            continue
        why = ', '.join(f'{esc(a)} {b}' for a, b in sorted(vals, key=lambda z: -z[1])) or 'Neutral, no trend data yet'
        rows += (f'<tr><td class="lab">{name}<small>{weight}% of the score</small></td><td class="num"><b>{score}</b></td>'
                 f'<td class="barcell"><div class="vbar"><i style="width:{score}%"></i></div></td>'
                 f'<td class="why">{why}.</td></tr>')
    flags = (f'<div class="vflag"><b>Red flags:</b> {"; ".join(esc(z) for z in x["flags"])}.</div>') if x['flags'] else ''
    s, c, v = reading(ctx)
    li = lambda xs: ''.join(f'<li>{esc(z)}</li>' for z in xs) or '<li>Nothing stands out.</li>'
    fs = x['fs']
    good = ('This fund is not rated.' if fs is None else
            'Yes. It is one of the better funds for this job.' if fs >= ctx['preferred'] else
            'It does the job, but better scored funds exist.' if fs >= ctx['acceptable'] else
            'Not especially. Look at the better scored peers below.')
    when = STAGE_SAYS.get(x['stage'], 'Trend is not a useful guide for this fund, or it is too new to have one.')
    return (
        f'<div class="view"><span class="src">MICS ETF screener, {esc(ctx["as_of"])}</span><h2>Verdict</h2>'
        f'<div class="vhead"><div class="vop {tone}">{esc(x["v"])}</div>'
        f'<div class="vsc"><b>{"-" if x["sc"] is None else x["sc"]}</b><span>of 100</span></div>'
        f'<div class="vexp">Preferred from {ctx["preferred"]}, Acceptable from {ctx["acceptable"]}, Weak below. '
        f'Scored against {esc(x["g"])} funds.</div></div>'
        f'<div class="vcols" style="margin-bottom:14px"><div class="vcol s"><h3>Is it a good fund?</h3>'
        f'<div class="body-text"><b>{"Not rated" if fs is None else f"{fs} of 100"}.</b> {good}</div></div>'
        f'<div class="vcol v"><h3>Is now a good time?</h3><div class="body-text"><b>{esc(x["stage"] or "No reading")}.</b> '
        f'{when}</div></div></div>'
        f'{flags}<table class="vtab"><tbody>{rows}</tbody></table>'
        f'<div class="vcols"><div class="vcol s"><h3>In its favour</h3><ul>{li(s)}</ul></div>'
        f'<div class="vcol c"><h3>Against it</h3><ul>{li(c)}</ul></div>'
        f'<div class="vcol v"><h3>Check before acting</h3><ul>{li(v)}</ul></div></div>'
        f'<div class="disc"><b>A mechanical rating, for internal research.</b> It compares funds that do the same '
        f'job. It does not say the market they track is worth owning, and it is not investment advice.</div></div>')


def _peer_table(rows, me=None):
    body = ''
    for p in rows:
        mine = p['isin'] == me
        name = f'<b>{esc(p["t"])}</b>, this fund' if mine else _link(p)
        body += (f'<tr><td>{name}<br><small>{esc(p["n"])}</small></td><td>{esc(p["type"])}</td>'
                 f'<td class="val num">{"n/a" if p["sc"] is None else p["sc"]}</td><td class="val num">{pct(p["cost"], 2)}</td>'
                 f'<td class="val num">{money(p["aum"])}</td><td class="val num">{pct(p["r1"], 1)}</td>'
                 f'<td class="val num">{pct(p["r3"], 1)}</td><td>{esc(p["stage"] or "n/a")}</td></tr>')
    return ('<table><thead><tr><th>Fund</th><th>Type</th><th>Score</th><th>Cost</th><th>Assets</th><th>1 year</th>'
            f'<th>3 years, a year</th><th>Momentum</th></tr></thead><tbody>{body}</tbody></table>')


def build(ctx):
    x, fd = ctx['f'], ctx['fund']
    kv = lambda k, v: f'<div class="kv"><span class="k">{k}</span><span class="v num">{v}</span></div>'
    live = ctx.get('primary') is not None
    H = [pg.CSS, LAYOUT, '<div class="an etf">', f'<div class="printhead"><span>MICS International, internal research</span>'
         f'<span>ETF data {esc(ctx["as_of"])}</span></div>']
    meta = '<span class="sep">/</span>'.join(esc(b) for b in [
        x['type'], x['g'], x['iss'], x['dom'] and f'Registered in {x["dom"]}', x['isin']] if b)
    px = ctx['last'] if live else x['px']
    ytd = x['ytd']
    H.append(
        f'<div class="mast"><div><div class="eyebrow">ETF analysis</div><h1>{esc(x["n"])}</h1>'
        f'<div class="meta">{meta}</div></div><div class="quote"><div class="eyebrow">'
        f'<a class="back" href="{esc(ctx["screener"])}" target="_blank">ETF screener</a> &nbsp; '
        f'<a class="back" href="?view=etf" target="_self">All funds</a></div>'
        f'<div class="px num">{f(px)}<span>{esc(ctx.get("ccy") or x["ccy"])}</span></div>'
        f'<div class="chg {"up" if (ytd or 0) > 0 else "down"} num">{pct(ytd)} year to date, USD</div>'
        f'<div class="rng">{esc(ctx["symbol"] or x["t"])}</div></div></div>')

    cell = lambda k, v, n: f'<div><div class="k">{k}</div><div class="v num">{v}</div><div class="n">{n}</div></div>'
    b5 = ((ctx.get('windows') or {}).get('5Y') or {}).get('bench') or {}
    beta = b5.get('beta') if b5.get('beta') is not None else x['beta']
    H.append('<div class="strip">' + ''.join([
        cell('Cost', pct(x['cost'], 2), 'a year'), cell('Assets', money(x['aum']), 'US dollars'),
        cell('Traded a day', money(x['trd']), 'all exchanges, 30 day average'),
        cell('3 years, a year', pct(x['r3'], 1), 'total return, USD'),
        cell('Beta, five years', 'n/a' if beta is None else f'{beta:.2f}', 'against the S&amp;P 500'),
        cell('Peer rank', f'{ctx["rank"]} of {ctx["rank_of"]}' if ctx['rank'] else 'n/a',
             'US listed peers' if side(x) == 'US' else 'UCITS peers')]) + '</div>')
    H.append(_verdict(ctx))

    LEFT, RAIL, WIDE = [], [], []
    bars = peer_bars(ctx)
    if bars:
        n = max(s['n'] for s in ctx['stats'].values())
        LEFT.append(f'<div class="card"><span class="src">TradingView, {esc(ctx["as_of"])}</span><h2>Against its peer group</h2>'
                    f'<div class="sub">Navy bar is the fund, gold line is the {esc(x["g"])} median, taken across all {n:,} rated '
                    f'{"US listed" if side(x) == "US" else "UCITS"} funds in the group.</div>{bars}'
                    f'<div class="legend"><i></i>fund<u></u>peer group median</div>{read(esc(peer_reading(ctx)))}</div>')
    if live:
        risk_ctx = {'ccy': ctx.get('ccy'), 'bench_ok': ctx.get('bench') is not None, 'noun': 'the fund'}
        current = '5Y' if '5Y' in ctx['spans'] else ctx['spans'][-1]
        ddf = ctx.get('dd_full') or {}
        LEFT.append(f'<div class="card"><span class="src y">Yahoo, {esc(ctx["symbol"])}, dividends included</span>'
                    f'<h2>Price, drawdown and risk</h2><div class="sub">History from {ctx["start"].strftime("%B %Y")}, in '
                    f'{esc(ctx.get("ccy") or "")}. The lower panel is how far it sat below its high at each date.</div>'
                    + pg.span_panels(ctx['charts'], current, risk_ctx)
                    + (read(esc(rk.drawdown_sentence(ddf, where='in the full record'))) if ddf else '') + '</div>')
    else:
        LEFT.append('<div class="card"><h2>Price, drawdown and risk</h2><div class="body-text">Yahoo returned no price '
                    'history for this fund, so the chart and drawdowns are missing. Everything else on the page comes '
                    'from the ETF screener and is unaffected.</div></div>')
    if ctx['peers'] and x['g'] not in NO_PEERS:
        WIDE.append(f'<div class="card wide"><span class="src">MICS ETF screener</span><h2>Against its peers</h2>'
                    f'<div class="sub">The best scored {"US listed" if side(x) == "US" else "UCITS"} funds in '
                    f'{esc(x["g"])}. Returns are in US dollars.</div>{_peer_table(ctx["peers"], x["isin"])}</div>')
    if ctx['same']:
        WIDE.append(f'<div class="card wide"><span class="src">MICS ETF screener</span><h2>Other funds on the same index</h2>'
                    f'<div class="sub">{esc(x["ix"])}, cheapest first.</div>{_peer_table(ctx["same"])}</div>')
    lk = ctx['look']
    if lk['rows'] or fd['sectors']:
        top = max([h['weight'] or 0 for h in lk['rows']] or [1]) or 1
        body = ''
        for h in lk['rows'][:10]:
            e = h['stock']
            star = ' <span style="color:#bf8f00" title="' + esc(pg.holders_text(e) or 'Superinvestor held') + '">&#9733;</span>' if e and e.get('marquee') else ''
            q = '' if not e else (f'?ticker={esc(e.get("ticker"))}&amp;ccy={esc(e.get("ccy"))}'
                                  + ('' if str(h['key']).startswith('TV:') else f'&amp;isin={esc(h["key"])}'))
            name = f'<a class="back" href="{q}" target="_self">{esc(h["name"])}</a>' if q else esc(h['name'])
            body += (f'<div class="brow"><div class="bl">{name}{star}</div><div class="bt"><i style="width:'
                     f'{(h["weight"] or 0) / top * 100:.0f}%"></i></div><div class="bv num">{f(h["weight"], "pct")}</div>'
                     f'<div class="bp num">{esc(h["symbol"])}</div></div>')
        say = ''
        if lk['rows'] and lk['known']:
            say = (f'These holdings are {lk["seen"]:.0f}% of the fund. Stocks held by superinvestors make up '
                   f'{lk["marquee"]:.0f}% of the fund, counting only what is listed here.')
            if lk['pe'] and lk['roe'] is not None:
                say += (f' The part we can match trades on {lk["pe"]:.1f} times earnings with a return on equity of '
                        f'{lk["roe"]:.0f}%.')
        sec = ''
        if fd['sectors']:
            mx = fd['sectors'][0]['weight'] or 1
            sec = ('<div style="margin-top:18px;padding-top:16px;border-top:1px solid #d8dee9">' + ''.join(
                f'<div class="brow"><div class="bl">{esc(z["sector"])}</div><div class="bt"><i style="width:'
                f'{z["weight"] / mx * 100:.0f}%"></i></div><div class="bv num">{f(z["weight"], "pct")}</div>'
                f'<div class="bp"></div></div>' for z in fd['sectors']) + '</div>')
        LEFT.append(f'<div class="card"><span class="src y">Yahoo, {esc(ctx["symbol"] or "")}</span><h2>What the fund holds</h2>'
                    f'<div class="sub">Its largest holdings, then the split by sector. A star marks a stock held by '
                    f'superinvestors; point at it to see who. Click a name for its own analysis.</div>{body}{sec}'
                    + (read(esc(say)) if say else '') + '</div>')

    a = ctx['alt']
    if a:
        RAIL.append(f'<div class="card"><h2>{esc(a["type"])} alternative</h2><div class="sub">{esc(x["altk"])}</div>'
                    + kv('Fund', _link(a)) + kv('Score', a['sc']) + kv('Cost', pct(a['cost'], 2))
                    + kv('Assets', money(a['aum'])) + kv('3 years, a year', pct(a['r3'], 1))
                    + kv('Dividends', {'Distributes': 'Paid out', 'Reinvests': 'Reinvested'}.get(a['pay'], 'n/a'))
                    + kv('Registered in', esc(a['dom'] or 'n/a'))
                    + note('A European fund avoids US estate tax exposure in most cases. A tax adviser should confirm.') + '</div>')
    ret = [('Year to date', x['ytd']), ('One month', x['p1']), ('Three months', x['p3']), ('Six months', x['p6']), ('One year', x['r1']),
           ('Three years, a year', x['r3']), ('Five years, a year', x['r5'])]
    if any(v is not None for _, v in ret):
        RAIL.append(f'<div class="card"><span class="src">TradingView, {esc(ctx["as_of"])}</span><h2>Returns</h2><div class="sub">US dollars. '
                    'One year and longer include dividends</div>' + ''.join(
                        f'<div class="kv"><span class="k">{k}</span><span class="v num {"up" if v > 0 else "down" if v < 0 else ""}">{pct(v, 1)}</span></div>'
                        for k, v in ret if v is not None) + '</div>')
    if x['stage'] or x['mom'] is not None:
        mark = {'1': 'Yes', '0': 'No'}
        RAIL.append('<div class="card"><h2>Trend</h2>' + kv('Stage', esc(x['stage'])) + kv('Score', f'{x["mom"]} of 100')
                    + ''.join(kv(lab, mark.get(x['cond'][i], 'No data')) for i, lab in enumerate(CONDITIONS))
                    + (kv('Against the 50 day average', pct((x['px'] / x['e50'] - 1) * 100, 1)) if x['px'] and x['e50'] else '')
                    + (kv('Against the 200 day average', pct((x['px'] / x['e200'] - 1) * 100, 1)) if x['px'] and x['e200'] else '')
                    + (kv('RSI, 14 day', f'{x["rsi"]:.0f}') if x['rsi'] is not None else '')
                    + note('All six conditions must hold for an Early reading. Same rules as the stock screener.') + '</div>')
    RAIL.append('<div class="card"><h2>The fund</h2>' + kv('Age', 'n/a' if x['age'] is None else f'{x["age"]:.1f} years')
                + kv('Holdings', f(x['nh'], 'int')) + kv('Top 10 weight', pct(x['top'], 1))
                + kv('Price against NAV', pct(x['gap'], 2)) + kv('Yield', pct(x['yld'], 2))
                + kv('Dividends', {'Distributes': 'Paid out', 'Reinvests': 'Reinvested'}.get(x['pay'], 'n/a'))
                + kv('Currency', esc(x['hedge'] or 'n/a')) + kv('Leverage', esc(x['lev'] or 'n/a'))
                + (kv('3 month flows', pct(x['f3'], 1)) + kv('1 year flows', pct(x['f12'], 1)) if x['type'] == 'US' else '')
                + note(f'Index: {esc(x["ix"] or "not given")}.') + '</div>')
    RAIL.append('<div class="card"><h2>Superinvestor ownership</h2>' + (
        kv('Holding this fund', x['mh']) + kv('Largest position', pct(x['mt'], 1)) + kv('Reading', esc(x['mk']))
        + ''.join(kv(esc(h[0]), pct(h[1], 1)) for h in x.get('hb') or [])
        + note({'Specific exposure': 'A deliberate choice of this market or theme.',
                'Cash parking': 'A place to hold cash, not a market view.',
                'Broad index': 'Plain market exposure, so it says little.'}.get(x['mk'], 'Says little about the fund itself.'))
        if x['mh'] else '<div class="body-text">None of the managers tracked by Dataroma holds this fund.'
        + ('' if x['type'] == 'US' else ' They report US holdings only, so a European fund would not appear.') + '</div>') + '</div>')
    H.append('<div class="grid"><div>' + ''.join(LEFT) + '</div><div>' + ''.join(RAIL) + '</div></div>' + ''.join(WIDE))
    H.append(f'<div class="foot"><b>Sources.</b> TradingView export of {esc(ctx["as_of"])} through the MICS ETF screener: '
             f'cost, size, trading, returns, momentum, peers and the verdict. Dataroma, {esc(ctx["marquee_as_of"] or "n/a")}: '
             f'superinvestor holdings. Yahoo, live: price history, risk, holdings and sectors. The S&amp;P 500 comparison uses SPY, so dividends count on both sides. Yahoo lists only the ten '
             f'largest holdings.</div></div>')
    return ''.join(H)
