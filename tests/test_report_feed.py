"""The live report must give exactly what the company page gives, and always valid JSON."""
import ast
import datetime
import json
import math
import os
import re
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import report_feed as rf  # noqa: E402

NEED = {'STMT_KEYS', 'pick', 'series_of', 'dupont', 'quality_of_earnings', 'capital_allocation', 'per_share_growth', 'price_risk',
        'percentile_of', 'compute_forensics', 'HIGHER_IS_BETTER'}


def app_tools():
    """The analysis functions out of app.py, which cannot be imported because it draws a page."""
    tree = ast.parse(open(os.path.join(ROOT, 'app.py'), encoding='utf-8').read())
    keep = [n for n in tree.body if getattr(n, 'name', None) in NEED
            or (isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', None) in NEED)]
    import financial_formulas as ff
    ns = {'pd': pd, 'np': np, 'math': math, 're': re, 'ff': ff}
    exec(compile(ast.Module(keep, []), 'app.py', 'exec'), ns)
    return ns


def fake(gap=False):
    cols = [pd.Timestamp(f'{y}-12-31') for y in (2025, 2024, 2023, 2022)]
    fin = pd.DataFrame([[10e9, 9e9, 8e9, 7e9], [2e9, 1.7e9, 1.4e9, 1.2e9], [1.5e9, 1.2e9, 1.0e9, .9e9]],
                       index=['Total Revenue', 'Operating Income', 'Net Income'], columns=cols)
    bs = pd.DataFrame([[15e9] * 4, [6e9] * 4], index=['Total Assets', 'Stockholders Equity'], columns=cols)
    cash = pd.DataFrame([[1.8e9, 1.5e9, 1.1e9, 1e9], [1.2e9, 1e9, .8e9, .7e9]],
                        index=['Operating Cash Flow', 'Free Cash Flow'], columns=cols[:2] + cols[2:])
    idx = pd.bdate_range(end='2026-12-22', periods=1500)
    hist = pd.DataFrame({'Close': 100 * np.exp(np.cumsum(np.random.default_rng(1).normal(.0004, .015, 1500)))}, index=idx)
    if gap:
        fin.iloc[:, 3] = float('nan')
        cash = cash.iloc[:, 1:]            # the newest cash flow year is missing
    return {'info': {'currency': 'USD'}, 'financials': fin, 'balance_sheet': bs, 'cashflow': cash, 'history': hist,
            'fetched_at': datetime.datetime.now()}


TV = {'ticker': 'AAA', 'gics': 'Industrials', 'country': 'United States', 'ccy': 'USD', 'pe': 12.0, 'roic': 20.0, 'op_margin': 20.0,
      'marquee': True, 'marquee_investors': 3, 'marquee_holders': []}
STATS = {k: {'n': 100, 'p25': a, 'median': b, 'p75': c} for k, a, b, c in
         (('pe', 10, 18, 25), ('roic', 5, 10, 16), ('op_margin', 5, 10, 18))}


def packed(data):
    t = app_tools()
    ctx = rf.context(TV, None, data, STATS, t['compute_forensics'](data, TV), data['history'], t)
    return ctx, rf.pack(ctx, data, 'AAA', t)


def test_json_is_valid_and_matches_the_page_score():
    import exports as xp
    ctx, out = packed(fake())
    json.dumps(out, allow_nan=False)
    v = xp.verdict(ctx)
    assert out['score']['s'] == v['overall'] and out['score']['m'] == v['pillars']['Momentum']['score']
    assert [y['label'] for y in out['years']] == ['Dec 2022', 'Dec 2023', 'Dec 2024', 'Dec 2025']
    assert out['years'][-1]['cfo'] == 1.8e9 and len(out['chart']['dates']) == len(out['chart']['stock'])


def test_years_line_up_when_a_statement_is_short():
    _, out = packed(fake(gap=True))
    y = {r['label']: r for r in out['years']}
    assert 'Dec 2022' not in y                          # an empty column is not a year
    assert y['Dec 2025']['cfo'] is None and y['Dec 2024']['cfo'] == 1.5e9
    json.dumps(out, allow_nan=False)


def test_missing_parts_do_not_stop_a_company():
    d = fake()
    d['history'] = d['cashflow'] = None
    t = app_tools()
    ctx = rf.context(TV, None, d, STATS, {}, None, t)
    out = rf.pack(ctx, d, 'AAA', t)
    assert out['chart'] is None and set(out['missing']) == {'cashflow', 'history'} and out['years']


def test_one_failure_never_stops_the_rest():
    items = rf.parse('US1~AAA~USD,~BBB~USD,US1~AAA~USD,~~')
    assert [i['id'] for i in items] == ['AAA|USD', 'BBB|USD']
    out = rf.run(items, lambda it: 1 / 0 if it['ticker'] == 'BBB' else {'ok': 1})
    assert out['AAA|USD'] == {'ok': 1} and 'ZeroDivisionError' in out['BBB|USD']['error']


def test_handoff_cannot_break_out_of_the_script():
    h = rf.handoff_html({'type': 'mics-deep', 'x': '</script><b>'}, 'https://wealthmics.github.io')
    assert h.count('</script>') == 1


class Reply:
    def __init__(self, codes):
        self.codes = codes

    def get(self, url, params):
        return self

    def json(self):
        return {'timeseries': {'result': [{'meta': {}, 'annualTotalRevenue': [None] + [{'currencyCode': c} for c in self.codes]}]}}


def test_accounts_currency_is_never_the_trading_currency():
    assert rf.accounts_currency('GFI.JO', {'currency': 'ZAc'}, Reply(['USD', 'USD'])) == 'USD'
    assert rf.accounts_currency('GFI.JO', {'currency': 'ZAc'}, Reply([])) is None
    assert rf.accounts_currency('NG.L', {'currency': 'GBp', 'financialCurrency': 'GBP'}, Reply([])) == 'GBP'
    _, out = packed(fake())
    assert out['ccy'] is None
