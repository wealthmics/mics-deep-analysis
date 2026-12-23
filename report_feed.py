"""
The live deep analysis behind the investor report.

The screener opens this app with a list of companies. Each one goes through the same steps as
its own page (the same Yahoo fetch, the same scoring, risk and forensic modules), and the
results go back to the screener, which writes the report. Nothing is scored or rounded in a
second way here, so the report and the company page give the same answer for the same data.

    parse(text)                         the companies asked for
    context(tv, isin, data, ...)        what exports.py and scoring.py need for one company
    pack(ctx, data, symbol)             that company as plain JSON
    run(items, work, progress)          all of them, a few at a time
    handoff_html(payload, origin)       sends the result to the screener tab
"""

import concurrent.futures as cf
import datetime
import json
import math
import threading
import time

MAX_COMPANIES = 60
WORKERS = 3                 # more than this and Yahoo starts refusing a hosted app
FRESH_HOURS = 4             # data older than this is fetched again for a report
RESOLVE_LOCK = threading.Lock()   # the ISIN lookups share one cache file


def parse(text):
    """'ISIN~TICKER~CCY,...' as a list of dicts, duplicates and empties dropped."""
    out, seen = [], set()
    for part in str(text or '').split(','):
        bits = (part.split('~') + ['', '', ''])[:3]
        isin, ticker, ccy = (b.strip()[:24] for b in bits)
        key = f'{ticker}|{ccy.upper()}'
        if (isin or ticker) and key not in seen:
            seen.add(key)
            out.append({'isin': isin or None, 'ticker': ticker or None, 'ccy': ccy or None, 'id': key})
    return out[:MAX_COMPANIES]


def fetch(df_mod, symbol):
    """Yahoo data no older than FRESH_HOURS, with one more try when the main parts are missing."""
    data = df_mod.get_ticker_data(symbol)
    at = (data or {}).get('fetched_at')
    if at is not None and (datetime.datetime.now() - at).total_seconds() > FRESH_HOURS * 3600:
        data = df_mod.get_ticker_data(symbol, force_refresh=True)
    if (data or {}).get('history') is None and (data or {}).get('financials') is None:
        time.sleep(4)
        data = df_mod.get_ticker_data(symbol, force_refresh=True)
    return data


def accounts_currency(symbol, info, session=None):
    """The currency the accounts are written in, or None when Yahoo does not say.

    Never the trading currency: Gold Fields trades in South African cents and BW LPG in
    kroner, and both report in US dollars. Yahoo often holds back the profile that names it on
    a hosted app, but every line of the accounts carries its own currency code, so that is
    read first.
    """
    try:
        if session is None:
            import yfinance as yf
            session = yf.Ticker(symbol)._data
        now = int(time.time())
        r = session.get(url=f'https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}',
                        params={'symbol': symbol, 'type': 'annualTotalRevenue,annualNetIncome',
                                'period1': now - 6 * 366 * 86400, 'period2': now})
        codes = [row.get('currencyCode') for block in r.json()['timeseries']['result']
                 for k, rows in block.items() if k.startswith('annual') for row in (rows or []) if row]
        codes = [c for c in codes if c]
        if codes:
            return codes[-1]
    except Exception as e:
        print(f'No accounts currency from the statements of {symbol}: {e.__class__.__name__}')
    return (info or {}).get('financialCurrency') or None


def context(tv, isin, data, stats, forensics, bench, tools):
    """The same context app.render builds, without drawing a page."""
    import risk as rk
    import scoring
    fin, bs, cash, hist = (data.get(k) for k in ('financials', 'balance_sheet', 'cashflow', 'history'))
    risk = tools['price_risk'](hist)
    ccy = tv.get('ccy') or (data.get('info') or {}).get('currency')
    us = tv.get('country') == 'United States' or str(ccy or '').upper() == 'USD'
    bench_close = bench['Close'] if bench is not None and 'Close' in bench else None
    windows, spans = {}, []
    if hist is not None and 'Close' in hist and len(hist) > 5:
        spans = [k for k, n in rk.SPANS.items() if n is None or len(hist) >= n * 0.6]
        full = hist['Close'].dropna()
        windows = rk.all_windows(full, bench_close, spans, us)
        risk['dd_full'] = rk.drawdown(full)
        risk['momentum'] = scoring.momentum(full)
    for lab, key in (('1Y', 'beta_1y'), ('2Y', 'beta_2y'), ('5Y', 'beta_5y')):
        b = (windows.get(lab) or {}).get('bench') or {}
        risk[key], risk[key.replace('beta', 'corr')] = b.get('beta'), b.get('corr')
    risk.update(windows=windows, ccy=ccy, bench_ok=bench_close is not None)
    rows, words = tools['quality_of_earnings'](fin, cash)
    return {'tv': tv, 'isin': isin, 'info': data.get('info') or {}, 'stats': stats, 'forensics': forensics,
            'risk': risk, 'dupont': tools['dupont'](fin, bs), 'qoe_rows': rows, 'qoe_verdict': words,
            'capital': tools['capital_allocation'](cash), 'per_share': tools['per_share_growth'](fin, bs),
            'hist': hist, 'bench': bench_close, 'spans': spans, 'percentile_of': tools['percentile_of']}


def years(data, tools):
    """The annual figures side by side, oldest first, matched on the period end."""
    fin, cash = data.get('financials'), data.get('cashflow')
    got, order = {}, []
    for frame, fields in ((fin, ('revenue', 'op_income', 'net_income')), (cash, ('cfo', 'fcf'))):
        for f in fields:
            vals, labels = tools['series_of'](frame, f, 5)
            for v, lab in zip(vals, labels):
                got.setdefault(lab, {})[f] = v
            if frame is fin:
                order = labels
    roe = {r['period']: r['roe_pct'] for r in tools['dupont'](fin, data.get('balance_sheet'))}
    out = []
    for lab in order:
        y = got.get(lab, {})
        if y.get('revenue') is None and y.get('net_income') is None:
            continue                         # Yahoo often adds an empty oldest column
        out.append({'label': lab, 'roe': roe.get(lab), **{k: y.get(k) for k in
                                                         ('revenue', 'op_income', 'net_income', 'cfo', 'fcf')}})
    return out[-5:]


def pack(ctx, data, symbol, tools, currency=None):
    import exports as xp
    sc = xp.verdict(ctx)
    good, bad, check = xp.reading(ctx)
    info, hist = ctx['info'], ctx['hist']
    chart, line = None, xp.rebased(ctx)
    if line is not None and len(line) > 20:
        keep = list(range(len(line) - 1, -1, -2))[::-1]
        thin = line.iloc[keep]
        chart = {'dates': [d.strftime('%Y-%m-%d') for d in thin.index], 'stock': [round(float(v), 1) for v in thin['stock']]}
        if 'bench' in thin:
            chart['bench'] = [None if v != v else round(float(v), 1) for v in thin['bench']]
    windows = []
    for lab in ('1Y', '2Y', '5Y', '10Y'):
        w = (ctx['risk'].get('windows') or {}).get(lab) or {}
        if w:
            b, dd = w.get('bench') or {}, w.get('dd') or {}
            windows.append({'label': lab, 'change': w.get('change_pct'), 'bench': b.get('bench_change_pct'), 'vol': w.get('vol_pct'),
                            'fall': dd.get('worst_pct'), 'low': xp._date(dd.get('trough'), '%b %Y'), 'beta': b.get('beta')})
    last = None
    if hist is not None and 'Close' in hist and len(hist['Close'].dropna()):
        s = hist['Close'].dropna()
        last = {'close': float(s.iloc[-1]), 'date': s.index[-1].strftime('%Y-%m-%d'), 'ccy': info.get('currency')}
    capital = ctx['capital'] or {}
    at = data.get('fetched_at') or datetime.datetime.now()
    return clean({
        'symbol': symbol, 'fetched': datetime.datetime.fromtimestamp(at.timestamp(), datetime.timezone.utc).isoformat(timespec='seconds'),
        'stale': bool(data.get('fallback_stale')),
        'missing': [k for k in ('financials', 'balance_sheet', 'cashflow', 'history') if data.get(k) is None],
        'score': {'s': sc['overall'], 'o': sc['opinion'], 'c': sc['coverage'], 'l': sc['lifts'], 'd': sc['drags'], 'x': sc['flags'],
                  **{k: (sc['pillars'].get(n) or {}).get('score') for k, n in
                     (('q', 'Quality'), ('f', 'Financial strength'), ('v', 'Valuation'), ('m', 'Momentum'), ('g', 'Signals'))}},
        'momentum': (sc.get('momentum') or {}).get('stage'),
        'years': years(data, tools), 'ccy': currency or info.get('financialCurrency'),
        'growth': ctx['per_share'], 'cash': {'from': capital.get('period_from'), 'to': capital.get('period_to'),
                                             'cfo': capital.get('cumulative_cfo'), 'uses': (capital.get('uses') or [])[:4]},
        'quality': xp.plain(ctx['qoe_verdict']), 'checks': [list(r[:3]) for r in xp.scores(ctx)],
        'windows': windows, 'chart': chart, 'last': last,
        'value': [[a, b] for a, b, _ in xp.valuation_rows(dict(ctx, tv=dict(ctx['tv'], marquee=False)))],
        'good': good, 'bad': bad, 'verify': check})


def clean(o):
    """JSON has no NaN, and numpy numbers are not JSON numbers."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if hasattr(o, 'item') and not isinstance(o, str):
        o = o.item()
    if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
        return None
    return o


def run(items, work, progress=None):
    """work(item) for every company, WORKERS at a time. One failure never stops the rest."""
    out = {}
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        jobs = {pool.submit(work, it): it for it in items}
        for n, job in enumerate(cf.as_completed(jobs), 1):
            it = jobs[job]
            try:
                out[it['id']] = job.result()
            except Exception as e:
                out[it['id']] = {'error': f'{e.__class__.__name__}: {str(e)[:120]}'}
            if progress:
                progress(n, len(items), it, out[it['id']])
    return out


def handoff_html(payload, origin):
    """Posts the result to the tab that opened this one, and only to the screener's own address.
    It repeats until the screener confirms, because the tab may still be busy."""
    body = json.dumps(payload, separators=(',', ':')).replace('<', '\\u003c')
    return """<style>body{margin:0}</style><div id="s" style="font:600 15px Segoe UI,Arial,sans-serif;color:#000;background:#fff;border-radius:6px;padding:12px 14px">Sending the results to the screener...</div>
<script>
const D=__BODY__, TO=__ORIGIN__, s=document.getElementById('s');
const targets=()=>{ const out=[]; let w=window; for(let i=0;i<6;i++){ try{ if(w.opener) out.push(w.opener); }catch(e){} if(w===w.parent) break; w=w.parent; } return out; };
let done=false, tries=0;
window.addEventListener('message',e=>{ if(e.origin===TO && e.data && e.data.type==='mics-deep-ok' && e.data.id===D.id){ done=true; s.textContent='The screener has the results. Go back to that tab and create the report.'; } });
(function go(){ if(done) return; const t=targets();
  t.forEach(w=>{ try{ w.postMessage(D,TO); }catch(e){} });
  if(++tries<20) setTimeout(go,1000); else s.textContent='The screener tab did not answer. Save the results file below, then choose "Load a results file" in the Investor report window.'; })();
</script>""".replace('__BODY__', body).replace('__ORIGIN__', json.dumps(origin))
