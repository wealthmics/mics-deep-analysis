"""
Excel and PowerPoint exports of one fund's analysis.

They follow the company export page for page, with the same helpers (deck.Deck and deck.Book),
so a reader of one can read the other: at a glance, against the peers, price against the
S&P 500, every window, what it holds, verdict, notes. Only the measures differ.

    build_xlsx(ctx) -> bytes
    build_pptx(ctx) -> bytes
"""

import datetime

import pandas as pd

import etf_page as ep
import exports as xp
import risk as rk
from deck import CW, X0, Book, Deck
from exports import GOLD, INK, NAVY, fnum, plain

APP = 'https://mics-deep-analysis-dcxigpgnhvhywvq2599eh3.streamlit.app/?view=etf&isin='


# ====================================================================== shared content ==
def dash(v):
    return '-' if v in (None, 'n/a') else str(v).replace('\u2212', '-')


def cut(s, n=52):
    s = str(s or '')
    if len(s) <= n:
        return s
    c = s[:n - 1]
    return (c[:c.rfind(' ')] if c.rfind(' ') > n * 0.6 else c).rstrip(' ,&-') + '\u2026'


def kind(x):
    return 'US ETF' if x['type'] == 'US' else x['type']


def meta_line(ctx):
    x = ctx['f']
    return '  |  '.join(str(b) for b in (x['t'], kind(x), x['g'], x['iss'], x['isin']) if b)


def snapshot(ctx):
    x = ctx['f']
    px = ctx.get('last') if ctx.get('primary') is not None else x['px']
    rows = [('Last price', f'{fnum(px)} {ctx.get("ccy") or x["ccy"] or ""}'.strip()),
            ('Assets, US dollars', dash(ep.money(x['aum']))), ('Cost a year', dash(ep.pct(x['cost'], 2))),
            ('Traded a day, US dollars', dash(ep.money(x['trd']))),
            ('Age', '-' if x['age'] is None else f'{x["age"]:.1f} years'),
            ('Holdings', fnum(x['nh'], 'int')), ('Yield', dash(ep.pct(x['yld'], 2))),
            ('Year to date, US dollars', dash(ep.pct(x['ytd'], 1))), ('One year, US dollars', dash(ep.pct(x['r1'], 1))),
            ('Three years a year', dash(ep.pct(x['r3'], 1))), ('Five years a year', dash(ep.pct(x['r5'], 1)))]
    return rows


def fund_rows(ctx):
    """The fund's own facts, where the company export has its forensic scores."""
    x, a = ctx['f'], ctx['alt']
    pay = {'Distributes': 'Paid out', 'Reinvests': 'Reinvested'}.get(x['pay'], '-')
    rows = [('Index', cut(x['ix'], 60) if x['ix'] and 'No Underlying' not in x['ix'] else 'None, actively run'),
            ('Dividends', pay), ('Currency', x['hedge'] or '-'), ('Registered in', x['dom'] or '-'),
            ('Gap between price and NAV', dash(ep.pct(x['gap'], 2))),
            ('Against funds on the same index', '-' if x['trk'] is None else f'{x["trk"]:+.2f} points a year'),
            ('Momentum', x['stage'] or 'No trend reading for this fund'),
            ('Superinvestors holding it', f'{x["mh"]}, {x["mk"].lower()}' if x['mh'] else 'None')]
    if x.get('hb'):
        rows.append(('Largest holders, % of their portfolio' if len(x['hb']) > 2 else 'Held by, % of their portfolio', ep.held_by(x, 2)))
    if a:
        rows.append(('UCITS alternative', f'{a["t"]}, {str(x["altk"]).lower()}, {ep.pct(a["cost"], 2)} a year'))
    return rows


def headline(ctx):
    good, bad = ep.peer_sides(ctx)
    n = len(good) + len(bad)
    if not n:
        return 'Fund snapshot'
    if len(good) >= len(bad):
        return f'Ahead of the peer group median on {"all " + str(n) if not bad else f"{len(good)} of {n}"} measures compared'
    return f'Behind the peer group median on {"all " + str(n) if not good else f"{len(bad)} of {n}"} measures compared'


def peer_rows(ctx):
    out = []
    for key, label, k, _ in ep.PEER_MEASURES:
        v, s = ctx['f'][key], ctx['stats'].get(key)
        if v is None or not s:
            continue
        out.append((label, *(dash(ep.show(z, k)) for z in (v, s['p25'], s['median'], s['p75'])), s['band']))
    return out


def as_risk(ctx):
    """The price side of the context in the shape the company export reads."""
    hist = pd.DataFrame({'Close': ctx['primary']}) if ctx.get('primary') is not None else None
    return {'spans': ctx.get('spans') or [], 'hist': hist, 'bench': ctx.get('bench'),
            'risk': {'windows': ctx.get('windows') or {}, 'dd_full': ctx.get('dd_full') or {}, 'ccy': ctx.get('ccy')}}


def pillar_rows(ctx):
    out = []
    for name, w, s, vals in ctx['pillars']:
        best = max(vals, key=lambda z: z[1]) if vals else None
        worst = min(vals, key=lambda z: z[1]) if vals else None
        say = lambda z: f'{z[0]}, {z[1]} of 100'
        out.append((name, w, s, say(best) if best else ('No data' if s is None else 'Neutral, no trend data yet'),
                    say(worst) if worst and worst != best and worst[1] < 50 else ''))
    return out


def score_line(ctx):
    x = ctx['f']
    return 'not rated' if x['sc'] is None else f'{x["sc"]} of 100'


def lifts(ctx):
    v = [z for *_, vals in ctx['pillars'] for z in vals]
    say = lambda q: [f'{a}: {b} of 100' for a, b in q]
    return (say(sorted((z for z in v if z[1] >= 65), key=lambda z: -z[1])[:4]),
            say(sorted((z for z in v if z[1] <= 40), key=lambda z: z[1])[:4]), ctx['f']['flags'])


FUND_HEAD = ['Ticker', 'Fund', 'Type', 'Score', 'Cost %', 'Assets, $m', '1 year %', '3 years a year %', 'Momentum']


def notes(ctx):
    return [
        ('TradingView', f'Cost, size, trading, returns and momentum from the TradingView ETF export as at {ctx["as_of"]}, '
                        'the same export the ETF screener uses.'),
        ('Peer group', f'{ctx["f"]["g"]}. {"US listed funds" if ctx["f"]["type"] == "US" else "UCITS funds"} doing the same job. '
                       'Returns are in US dollars.'),
        ('Score', 'Each figure is scored 0 to 100 against the peer group. Five weighted pillars: cost and tracking 25, strength '
                  'of the fund 20, momentum 20, risk and return 20, holdings and flows 15.'),
        ('Yahoo', 'Price history, holdings and sectors, fetched live. Yahoo lists only the ten largest holdings.'),
        ('S&P 500', 'Measured with SPY, so dividends count on both sides, in US dollars. For a fund priced in another currency, '
                    'currency moves are part of the comparison.'),
        ('Dataroma', f'Superinvestor holdings as at {ctx["marquee_as_of"] or "n/a"}. They cover US holdings only.'),
        ('Tax', 'A US listed fund can expose a non-US investor to US estate tax and higher dividend withholding. Confirm with a '
                'tax adviser.'),
        ('Use', 'For internal research. Not investment advice or a recommendation, and it takes no account of any person\'s '
                'objectives or circumstances.')]


# ====================================================================== EXCEL ==========
def build_xlsx(ctx):
    from openpyxl.chart import LineChart, Reference
    from openpyxl.styles import Alignment
    x, b, rc = ctx['f'], Book(), as_risk(ctx)
    good, bad, check = ep.reading(ctx)

    # ---- Overview
    ws = b.sheet('Overview', (32, 26, 18, 48, 48))
    r = b.title(ws, x['n'], f'{meta_line(ctx)}   |   TradingView data as at {ctx["as_of"]}')
    ws.cell(r, 1, headline(ctx)).font = b.font(size=12, bold=True, color=GOLD)
    r = b.table(ws, b.heading(ws, r + 2, 'Snapshot'), ['Measure', 'Value'], snapshot(ctx))
    r = b.table(ws, b.heading(ws, r, 'The fund'), ['Item', 'Detail'], fund_rows(ctx), aligns=['left', 'left'])
    r = b.heading(ws, r, 'Verdict' if ctx.get('show_opinion') else 'How it scores against its peer group')
    top = [('Overall score', score_line(ctx)), ('Fund score, leaving timing out', '-' if x['fs'] is None else f'{x["fs"]} of 100'),
           ('Rank in its peer group', f'{ctx["rank"]} of {ctx["rank_of"]}' if ctx['rank'] else '-')]
    if ctx.get('show_opinion'):
        top.insert(0, ('Verdict', x['v']))
    r = b.table(ws, r, ['Measure', 'Value'], top)
    r = b.table(ws, r, ['Pillar', 'Score', 'Weight', 'Strongest figure', 'Weakest figure, when below the middle'],
                [(n, s, f'{w}%', hi, lo) for n, w, s, hi, lo in pillar_rows(ctx)],
                aligns=['left', 'right', 'right', 'left', 'left'], wrap_cols=(3, 4))
    up, down, red = lifts(ctx)
    says = [('Lifting the score', z) for z in up] + [('Holding it back', z) for z in down] + [('Red flag', z) for z in red] + \
           [('In its favour', z) for z in good] + [('Against it', z) for z in bad] + [('Check before acting', z) for z in check]
    b.table(ws, r, ['Reading', 'Point'], says, aligns=['left', 'left'])

    # ---- Against the peer group
    ws = b.sheet('Against the peer group', (30, 14, 14, 14, 14, 24))
    r = b.title(ws, f'Against the {x["g"]} median', f'Medians and quartiles across every rated '
                f'{"US listed" if x["type"] == "US" else "UCITS"} fund in the group, not only those that passed a screen.')
    r = b.table(ws, r, ['Measure', 'Fund', 'Lower quartile', 'Median', 'Upper quartile', 'Position in group'], peer_rows(ctx),
                aligns=['left', 'right', 'right', 'right', 'right', 'left'])
    b.note(ws, r, ep.peer_reading(ctx), 6)

    # ---- Peers and same index
    line = lambda p: [p['t'], p['n'], kind(p), p['sc'], p['cost'], None if p['aum'] is None else p['aum'] / 1e6, p['r1'], p['r3'],
                      p['stage'] or '-', p['isin']]
    fm = {4: '0.00', 5: '#,##0', 6: '0.0', 7: '0.0'}
    al = ['left', 'left', 'left', 'right', 'right', 'right', 'right', 'right', 'left', 'left']
    def fund_sheet(name, head, sub, rows):
        s = b.sheet(name, (12, 52, 10, 9, 9, 13, 10, 12, 15, 16))
        q = b.title(s, head, sub)
        b.table(s, q, FUND_HEAD + ['ISIN'], [line(p) for p in rows], aligns=al, formats=fm)
        for i, p in enumerate(rows):
            c = s.cell(q + 1 + i, 1)
            c.hyperlink, c.font = APP + p['isin'], b.font(bold=True, underline='single', color=NAVY)
    if ctx['peers'] and x['g'] not in ep.NO_PEERS:
        fund_sheet('Best scored peers', f'Best scored funds in {x["g"]}', 'This fund is kept in the list. Returns are in US dollars.', ctx['peers'])
    if ctx['same']:
        fund_sheet('Same index', 'Other funds on the same index', f'{x["ix"]}, cheapest first.', ctx['same'])

    # ---- Price and risk, and the price history behind its chart
    wr, rb = xp.window_rows(rc), xp.rebased(rc)
    if wr:
        ws = b.sheet('Price and risk', (9, 12, 12, 10, 10, 11, 10, 14, 13, 14, 10, 8, 11, 13))
        r = b.title(ws, 'Price, drawdown and risk against the S&P 500', 'Adjusted daily closes from Yahoo, dividends included on both '
                    'sides. Beta uses weekly returns for a year or more and for every non-US listing.')
        r = b.table(ws, r, list(wr[0].keys()), [list(z.values()) for z in wr],
                    aligns=['left'] * 3 + ['right'] * 4 + ['left'] * 3 + ['right'] * 3 + ['left'],
                    formats={3: '0.0"%";-0.0"%"', 4: '0.0"%";-0.0"%"', 5: '+0.0;-0.0', 6: '0.0"%";-0.0"%"', 10: '0.0"%"', 11: '0.00', 12: '0.00'})
        if ctx.get('dd_full'):
            r = b.note(ws, b.heading(ws, r, 'Deepest fall in the full record'),
                       plain(rk.drawdown_sentence(ctx['dd_full'], where='in the full record')), 14, colour=INK, chars=150)
        if rb is not None and len(rb) > 10:
            hs = b.sheet('Price history', (14, 16, 16))
            hs['A1'] = 'Weekly close, rebased to 100 at the start'
            hs['A1'].font = b.font(size=12, bold=True, color=NAVY)
            two = 'bench' in rb
            num = lambda v: None if pd.isna(v) else round(float(v), 2)
            b.table(hs, 3, ['Week ending', x['t']] + (['S&P 500'] if two else []),
                    [[d.date(), num(q['stock'])] + ([num(q['bench'])] if two else []) for d, q in rb.iterrows()], formats={0: 'dd mmm yyyy', 1: '0.0', 2: '0.0'})
            last = 3 + len(rb)
            ch = LineChart()
            ch.title, ch.height, ch.width = f'{x["t"]} against the S&P 500, rebased to 100', 8.5, 24
            ch.y_axis.majorGridlines = None
            ch.x_axis.delete = ch.y_axis.delete = False
            ch.add_data(Reference(hs, min_col=2, max_col=2 + two, min_row=3, max_row=last), titles_from_data=True)
            ch.set_categories(Reference(hs, min_col=1, min_row=4, max_row=last))
            ch.x_axis.number_format, ch.x_axis.tickLblSkip = 'mmm yy', max(1, len(rb) // 10)
            for s, (col, w) in zip(ch.series, ((NAVY, 22000), (GOLD, 15000))):
                s.graphicalProperties.line.solidFill, s.graphicalProperties.line.width, s.smooth = col, w, False
            ws.add_chart(ch, f'A{r}')

    # ---- Holdings
    lk = ctx['look']
    if lk['rows']:
        ws = b.sheet('Holdings', (16, 46, 12, 22, 90))
        r = b.title(ws, 'What the fund holds', f'The largest holdings Yahoo lists, {lk["seen"]:.0f}% of the fund.')
        r = b.table(ws, r, ['Symbol', 'Holding', 'Weight %', 'Superinvestor held', 'Held by, % of their portfolio'],
                    [[str(h['symbol']), h['name'], h['weight'], 'Yes' if h['stock'] and h['stock'].get('marquee') else '',
                      ep.pg.holders_text(h['stock'])] for h in lk['rows']],
                    aligns=['left', 'left', 'right', 'left', 'left'], formats={2: '0.0'})
        if ctx['fund']['sectors']:
            b.table(ws, b.heading(ws, r, 'By sector'), ['Sector', 'Weight %'], [[z['sector'], z['weight']] for z in ctx['fund']['sectors']], formats={1: '0.0'})

    if x.get('hb'):
        ws = b.sheet('Superinvestors', (48, 22, 30))
        r = b.title(ws, 'Superinvestors holding this fund', f'Names as extracted from Dataroma, {ctx["marquee_as_of"] or "n/a"}, largest position first.')
        b.table(ws, r, ['Superinvestor', '% of their portfolio', 'Latest activity'], [[h[0], h[1], h[2] or 'None reported'] for h in x['hb']],
                aligns=['left', 'right', 'left'], formats={1: '0.00'})

    ws = b.sheet('Notes', (24, 100))
    r = b.title(ws, 'Notes and sources', f'Prepared {datetime.date.today():%d %B %Y}')
    b.table(ws, r, ['Item', 'Note'], notes(ctx), aligns=['left', 'left'], wrap_cols=(1,))
    return b.save()


# ====================================================================== POWERPOINT =====
def build_pptx(ctx):
    x, rc, name = ctx['f'], as_risk(ctx), cut(ctx['f']['n'], 60)
    d = Deck(f'MICS International   |   {name}   |   Data as at {ctx["as_of"]}')

    # 1. cover
    d.cover(cut(x['n'], 90), [meta_line(ctx), headline(ctx), f'ETF analysis, data as at {ctx["as_of"]}   |   Prepared by MICS International'])

    # 2. at a glance
    hl = headline(ctx)
    s = d.content(f'{name} at a glance', hl + '.' if hl != 'Fund snapshot' else None)
    d.table(s, X0, 1.75, [2.6, 2.0], [['Measure', 'Value']] + [list(z) for z in snapshot(ctx)], size=11, rowh=0.36)
    d.table(s, 5.6, 1.75, [3.1, 4.03], [['The fund', 'Detail']] + [list(z) for z in fund_rows(ctx)], size=11, rowh=0.36, aligns=['l', 'l'])

    # 3. against the peer group
    pr = peer_rows(ctx)
    if pr:
        s = d.content(f'Against the {x["g"]} median', ep.peer_reading(ctx))
        d.table(s, X0, 1.85, [2.8, 1.6, 1.7, 1.6, 1.7, 2.73],
                [['Measure', 'Fund', 'Lower quartile', 'Median', 'Upper quartile', 'Position in group']] + [list(z) for z in pr],
                rowh=0.36, aligns=['l', 'r', 'r', 'r', 'r', 'l'])

    # 4. price against the S&P 500
    rb, wr = xp.rebased(rc, freq='ME'), xp.window_rows(rc)
    if rb is not None and len(rb) > 10:
        yrs = max(1, round((rb.index[-1] - rb.index[0]).days / 365.25))
        s = d.content(f'Price against the S&P 500 over {yrs} year{"s" if yrs > 1 else ""}',
                      'Month end closes, dividends included on both, rebased to 100 at the start')
        num = lambda q: [None if pd.isna(v) else float(v) for v in q]
        d.line_chart(s, X0, 1.7, 8.0, 4.9, [t.date() for t in rb.index],
                     [(x['t'], num(rb['stock']), NAVY, 2, False)] + ([('S&P 500', num(rb['bench']), GOLD, 1.5, False)] if 'bench' in rb else []), '0')
        key = '5Y' if any(w['Window'] == '5Y' for w in wr) else (wr[-1]['Window'] if wr else None)
        w = next((z for z in wr if z['Window'] == key), None)
        if w:
            side = [[f'Over {rk.SPAN_WORDS.get(key, key)}', ''], ['Fund', fnum(w['Change'], 'pct')], ['S&P 500', fnum(w['S&P 500'], 'pct')],
                    ['Difference', '-' if w['Relative (pts)'] is None else f'{w["Relative (pts)"]:+.1f} pts'],
                    ['Worst fall', fnum(w['Worst fall'], 'pct')], ['Volatility', fnum(w['Volatility'], 'pct')],
                    ['Beta', fnum(w['Beta'])], ['Correlation', fnum(w['Correlation'])]]
            d.table(s, 9.0, 1.75, [2.2, 1.53], side, size=11, rowh=0.38)
            say = rk.beta_sentence((rc['risk']['windows'].get(key) or {}).get('bench'), ctx.get('ccy'))
            if say:
                d.text(s, 9.0, 1.75 + 0.38 * len(side) + 0.15, 3.73, 1.6, plain(say), size=9.5, color=NAVY)

    # 5. every window
    if wr:
        s = d.content('Return, drawdown and beta by time window', 'Each row measured on daily closes for that window; beta against the S&P 500')
        rows = [['Window', 'Change', 'S&P 500', 'Difference', 'Worst fall', 'High before', 'Low', 'Back at high', 'Volatility', 'Beta', 'Corr.']]
        rows += [[z['Window'], fnum(z['Change'], 'pct'), fnum(z['S&P 500'], 'pct'),
                  '-' if z['Relative (pts)'] is None else f'{z["Relative (pts)"]:+.1f} pts', fnum(z['Worst fall'], 'pct'),
                  z['High before the fall'], z['Low'], z['Back at the high'], fnum(z['Volatility'], 'pct'), fnum(z['Beta']), fnum(z['Correlation'])] for z in wr]
        d.table(s, X0, 1.75, [0.85, 1.0, 1.0, 1.15, 1.05, 1.45, 1.45, 1.45, 1.05, 0.8, 0.88], rows, rowh=0.38,
                aligns=['l'] + ['r'] * 4 + ['l'] * 3 + ['r'] * 3)
        if ctx.get('dd_full'):
            d.text(s, X0, 1.75 + 0.38 * len(rows) + 0.25, CW, 0.8, plain(rk.drawdown_sentence(ctx['dd_full'], where='in the full record')), size=11, color=NAVY)

    # 6. what it holds
    lk = ctx['look']
    if lk['rows']:
        s = d.content('What the fund holds', f'The {len(lk["rows"][:10])} largest holdings listed are {lk["seen"]:.0f}% of the fund'
                      + (f'; stocks held by superinvestors are {lk["marquee"]:.0f}%' if lk['known'] else ''))
        d.table(s, X0, 1.75, [1.3, 3.5, 0.95, 1.45], [['Symbol', 'Holding', 'Weight', 'Superinvestors']] + [
            [str(h['symbol']), cut(h['name'], 40), dash(ep.pct(h['weight'], 1)), 'Held' if h['stock'] and h['stock'].get('marquee') else '']
            for h in lk['rows'][:10]], rowh=0.38, aligns=['l', 'l', 'r', 'l'])
        sec = ctx['fund']['sectors'][:11]
        if sec:
            d.table(s, 8.3, 1.75, [3.2, 1.23], [['Sector', 'Weight']] + [[z['sector'], dash(ep.pct(z['weight'], 1))] for z in sec], rowh=0.38)

    # 7. peers and same index
    line = lambda p: [p['t'], cut(p['n'], 50), kind(p), '-' if p['sc'] is None else str(p['sc']), dash(ep.pct(p['cost'], 2)), dash(ep.money(p['aum'])),
                      dash(ep.pct(p['r1'], 1)), dash(ep.pct(p['r3'], 1)), p['stage'] or '-']
    head = ['Ticker', 'Fund', 'Type', 'Score', 'Cost', 'Assets', '1 year', '3 yr a year', 'Momentum']
    wid, al = [1.25, 4.2, 0.85, 0.7, 0.8, 1.15, 0.85, 1.05, 1.28], ['l', 'l', 'l', 'r', 'r', 'r', 'r', 'r', 'l']
    if ctx['peers'] and x['g'] not in ep.NO_PEERS:
        d.table(d.content(f'Best scored funds in {x["g"]}', f'{x["t"]} ranks {ctx["rank"]} of {ctx["rank_of"]}' if ctx['rank'] else 'This fund is kept in the list'),
                X0, 1.75, wid, [head] + [line(p) for p in ctx['peers']], rowh=0.4, aligns=al)
    if ctx['same']:
        d.table(d.content('Other funds on the same index', f'{cut(x["ix"], 110)}, cheapest first'), X0, 1.75, wid, [head] + [line(p) for p in ctx['same']], rowh=0.4, aligns=al)

    # 8. verdict
    show = ctx.get('show_opinion') and x['sc'] is not None
    s = d.content(f'Verdict: {x["v"]}, {score_line(ctx)}' if show else f'How {cut(x["n"], 44)} scores against its peers: {score_line(ctx)}',
                  'Each figure scored against the peer group; five weighted pillars make the total')
    rows = [['Pillar', 'Weight', 'Score', 'Strongest figure', 'Weakest figure, when below the middle']] + [
        [n, f'{w}%', '-' if v is None else str(v), hi, lo] for n, w, v, hi, lo in pillar_rows(ctx)]
    d.table(s, X0, 1.75, [2.0, 0.85, 0.85, 4.2, 4.233], rows, size=10, rowh=0.42, aligns=['l', 'r', 'r', 'l', 'l'])
    good, bad, check = ep.reading(ctx)
    y = 1.75 + 0.42 * len(rows) + 0.25
    for k, (h, xs) in enumerate((('In its favour', good), ('Against it', bad), ('Check before acting', check))):
        d.text(s, X0 + k * (CW / 3), y, CW / 3 - 0.2, 6.85 - y, [(h, {'bold': True, 'color': NAVY, 'size': 12})] +
               [(t, {'space': 4, 'size': 10}) for t in (xs or ['Nothing stands out.'])], size=10)

    # 9. notes
    d.table(d.content('Notes and sources'), X0, 1.5, [2.2, CW - 2.2], [['Item', 'Note']] + [list(z) for z in notes(ctx)], size=11, rowh=0.55, aligns=['l', 'l'])
    return d.save()
