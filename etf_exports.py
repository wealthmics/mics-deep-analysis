"""Excel and PowerPoint exports of a fund page. Same figures as the page."""
import datetime
import io

import etf_page as ep

NAVY, GOLD, INK, LINE = '1F3864', 'BF8F00', '000000', 'D8DEE9'
TINT = {'Preferred': 'E2F0E6', 'Acceptable': 'FBF3DC', 'Weak': 'F8E3E1'}
APP = 'https://mics-deep-analysis-dcxigpgnhvhywvq2599eh3.streamlit.app/?view=etf&isin='


def price_path(ctx, years=5, text=True):
    """Month end closes of the fund and the S&P 500, both set to 100 at the start:
    [(month, fund, index or None)]. Empty when there is under half a year of prices."""
    p, b = ctx.get('primary'), ctx.get('bench')
    if p is None or len(p) < 130:
        return []
    p = p.tail(252 * years)
    m = p.groupby([p.index.year, p.index.month]).last()
    first = float(p.iloc[0])
    idx = None
    if b is not None:
        b = b.copy()
        if getattr(b.index, 'tz', None) is not None:
            b.index = b.index.tz_localize(None)
        start = p.index[0].tz_localize(None) if getattr(p.index, 'tz', None) is not None else p.index[0]
        b = b[b.index >= start]
        if len(b):
            idx = b.groupby([b.index.year, b.index.month]).last() / float(b.iloc[0]) * 100
    mon = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()
    return [((datetime.date(*k, 1), f'{mon[k[1] - 1]} {k[0]}')[1 if text else 0], round(float(v) / first * 100, 1),
             round(float(idx[k]), 1) if idx is not None and k in idx.index else None) for k, v in m.items()]


def snapshot(ctx):
    x = ctx['f']
    r = [('Verdict', x['v'] if x['sc'] is None else f'{x["v"]}, {x["sc"]} of 100'),
         ('Fund score, leaving timing out', 'n/a' if x['fs'] is None else f'{x["fs"]} of 100'),
         ('Peer group', x['g']), ('Rank', f'{ctx["rank"]} of {ctx["rank_of"]}' if ctx['rank'] else 'n/a'),
         ('Index', x['ix'] or 'n/a'), ('Cost a year', ep.pct(x['cost'], 2)), ('Assets', ep.money(x['aum'])),
         ('Traded a day', ep.money(x['trd'])), ('1 year, USD', ep.pct(x['r1'], 1)),
         ('3 years a year, USD', ep.pct(x['r3'], 1)), ('5 years a year, USD', ep.pct(x['r5'], 1)),
         ('Yield', ep.pct(x['yld'], 2)), ('Top 10 weight', ep.pct(x['top'], 1)), ('Momentum', x['stage'] or 'n/a'),
         ('Superinvestors holding it', f'{x["mh"]}, {x["mk"]}' if x['mh'] else 'None')]
    if x.get('hb'):
        r.append(('Largest holders, % of their portfolio' if len(x['hb']) > 2 else 'Held by, % of their portfolio',
                  ep.held_by(x, 2)))
    if ctx['alt']:
        r.append((f'{ctx["alt"]["type"]} alternative', f'{ctx["alt"]["t"]}, {x["altk"].lower()}'))
    return r


def window_rows(ctx):
    out = []
    for lab in ctx.get('spans') or []:
        w = (ctx.get('windows') or {}).get(lab) or {}
        b, dd = w.get('bench') or {}, w.get('dd') or {}
        out.append([lab, w.get('change_pct'), w.get('relative_pts'), dd.get('worst_pct'),
                    w.get('vol_pct'), b.get('beta')])
    return out


def build_xlsx(ctx):
    from openpyxl import Workbook
    from openpyxl.chart import LineChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    wb, x = Workbook(), ctx['f']

    line_ = Border(bottom=Side(style='thin', color=LINE))

    def sheet(title, head, rows, widths, first=False, fmt=None):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title
        ws.append(head)
        for c in ws[1]:
            c.font, c.fill = Font(name='Calibri', size=11, bold=True, color='FFFFFF'), PatternFill('solid', fgColor=NAVY)
        for r in rows:
            ws.append([round(v, 4) if isinstance(v, float) else v for v in r])
        for i, w in enumerate(widths):
            ws.column_dimensions['ABCDEFGHIJKLM'[i]].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical='top',
                                        horizontal='right' if isinstance(c.value, (int, float)) else 'left',
                                        indent=0 if isinstance(c.value, (int, float)) or c.column == 1 else 1)
                c.font, c.border = Font(name='Calibri', size=11, color=INK), line_
                if fmt and fmt.get(c.column):
                    c.number_format = fmt[c.column]
            if head[0] == 'Ticker':
                row[0].hyperlink = APP + str(row[3].value)
                row[0].font = Font(name='Calibri', size=11, bold=True, underline='single', color=NAVY)
        for c in ws[1]:
            num = ws.max_row > 1 and isinstance(ws.cell(2, c.column).value, (int, float))
            c.alignment = Alignment(horizontal='right' if num else 'left', vertical='center', indent=0 if num or c.column == 1 else 1)
        ws.row_dimensions[1].height = 24
        ws.freeze_panes = 'A2'
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation, ws.page_setup.paperSize = 'landscape', 9
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.oddFooter.left.text = f'MICS International, {x["t"]}, ETF data {ctx["as_of"]}'
        return ws

    sheet('Summary', [f'{x["t"]}, {x["n"]}', f'Data {ctx["as_of"]}'], snapshot(ctx), [36, 60], True)
    if x['v'] in TINT:
        wb.active['B2'].fill = PatternFill('solid', fgColor=TINT[x['v']])
    for row in wb.active.iter_rows(min_row=2, max_col=1):
        row[0].font = Font(name='Calibri', size=11, bold=True, color=INK)
    sheet('Score', ['Pillar', 'Weight %', 'Score', 'Figures'],
          [[n, w, s, ', '.join(f'{a} {b}' for a, b in v)] for n, w, s, v in ctx['pillars']], [26, 10, 8, 90])
    good, bad, check = ep.reading(ctx)
    sheet('Reading', ['Side', 'Point'], [['In its favour', z] for z in good] + [['Against it', z] for z in bad]
          + [['Check before acting', z] for z in check], [22, 110])
    cols = ['Ticker', 'Fund', 'Type', 'ISIN', 'Score', 'Cost %', 'Assets, USD m', '1 year %', '3 years % a year', 'Momentum']
    line = lambda p: [p['t'], p['n'], p['type'], p['isin'], p['sc'], p['cost'], None if p['aum'] is None else p['aum'] / 1e6,
                      p['r1'], p['r3'], p['stage']]
    wid = [11, 52, 8, 15, 8, 9, 14, 10, 16, 16]
    nf = {6: '0.00', 7: '#,##0', 8: '0.0', 9: '0.0'}
    sheet('Peers', cols, [line(p) for p in ctx['peers']], wid, fmt=nf)
    if ctx['same']:
        sheet('Same index', cols, [line(p) for p in ctx['same']], wid, fmt=nf)
    if ctx['look']['rows']:
        sheet('Holdings', ['Symbol', 'Holding', 'Weight %', 'Superinvestor held', 'Held by, % of their portfolio'],
              [[h['symbol'], h['name'], h['weight'], 'Yes' if h['stock'] and h['stock'].get('marquee') else '', ep.pg.holders_text(h['stock'])] for h in ctx['look']['rows']],
              [14, 44, 10, 20, 90], fmt={3: '0.0'})
    rows = window_rows(ctx)
    if rows:
        sheet('Risk', ['Window', 'Change %', 'Against S&P 500, points', 'Worst fall %', 'Volatility %', 'Beta'], rows, [10, 12, 24, 14, 14, 9], fmt={2: '0.0', 3: '0.0', 4: '0.0', 5: '0.0', 6: '0.00'})
    path = price_path(ctx)
    if path:
        ws = sheet('Price', ['Month end', f'{x["t"]}, start = 100', 'S&P 500, start = 100'], path, [14, 20, 22], fmt={2: '0.0', 3: '0.0'})
        ch = LineChart()
        ch.title, ch.height, ch.width = f'{x["t"]} and the S&P 500, start = 100', 9, 20
        ch.add_data(Reference(ws, min_col=2, max_col=3 if any(z[2] for z in path) else 2, min_row=1, max_row=len(path) + 1), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=2, max_row=len(path) + 1))
        for s, col in zip(ch.series, (NAVY, GOLD)):
            s.graphicalProperties.line.solidFill, s.graphicalProperties.line.width, s.smooth = col, 22000, False
        ch.x_axis.delete = ch.y_axis.delete = False
        ch.x_axis.tickLblSkip, ch.legend.position = 6, 'b'
        ws.add_chart(ch, 'E2')
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_pptx(ctx):
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION, XL_TICK_MARK
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Inches, Pt
    x, rgb = ctx['f'], RGBColor.from_string
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    def text(sl, lines, y, h, size=14, color=INK, face='Calibri', bold=False, left=0.6, w=12.1, gap=6):
        tf = sl.shapes.add_textbox(Inches(left), Inches(y), Inches(w), Inches(h)).text_frame
        tf.word_wrap = True
        for i, t in enumerate(lines if isinstance(lines, list) else [lines]):
            p = tf.paragraphs[0] if not i else tf.add_paragraph()
            p.space_after = Pt(gap)
            r = p.add_run()
            r.text, r.font.size, r.font.name, r.font.bold = t, Pt(size), face, bold
            r.font.color.rgb = rgb(color)

    def slide(title, sub=None):
        sl = prs.slides.add_slide(prs.slide_layouts[6])
        text(sl, title, 0.35, 0.7, 24, NAVY, 'Georgia')
        ln = sl.shapes.add_connector(1, Inches(0.6), Inches(1.2), Inches(12.7), Inches(1.2))
        ln.line.color.rgb, ln.line.width, ln.shadow.inherit = rgb(GOLD), Pt(1.5), False
        text(sl, f'MICS International  |  {x["t"]}  |  ETF data {ctx["as_of"]}', 6.95, 0.3, 10)
        text(sl, str(len(prs.slides)), 6.95, 0.3, 10, left=12.1, w=0.6)
        if sub:
            text(sl, sub, 1.28, 0.4, 14)
        return sl

    def table(sl, rows, widths, y=1.45, size=12, left=0.6, right=()):
        t = sl.shapes.add_table(len(rows), len(rows[0]), Inches(left), Inches(y), Inches(sum(widths)), Inches(0.36 * len(rows))).table
        for j, w in enumerate(widths):
            t.columns[j].width = Inches(w)
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                c = t.cell(i, j)
                c.text, c.vertical_anchor = 'n/a' if v is None else str(v), MSO_ANCHOR.MIDDLE
                c.margin_top = c.margin_bottom = Inches(0.03)
                c.fill.solid()
                c.fill.fore_color.rgb = rgb(NAVY if not i else 'FFFFFF' if i % 2 else 'F1F4F9')
                if j in right:
                    c.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
                for r in c.text_frame.paragraphs[0].runs:
                    r.font.size, r.font.name, r.font.bold = Pt(size), 'Calibri', not i
                    r.font.color.rgb = rgb('FFFFFF' if not i else INK)

    def style(ch, size=12):
        ch.font.size, ch.font.name, ch.font.color.rgb = Pt(size), 'Calibri', rgb(INK)
        ch.has_title = False

    def bars(sl, labels, values, box, fmt='0.0', size=12):
        """Horizontal bars, first item at the top."""
        d = CategoryChartData()
        d.categories = labels
        d.add_series('Value', values)
        ch = sl.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, *[Inches(z) for z in box], d).chart
        style(ch, size)
        ch.has_legend = False
        ch.category_axis.reverse_order = True
        ch.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        ch.category_axis.major_tick_mark = XL_TICK_MARK.NONE
        ch.category_axis.format.line.color.rgb = rgb(LINE)
        ch.value_axis.visible = ch.value_axis.has_major_gridlines = False
        if min(v for v in values if v is not None) >= 0:
            ch.value_axis.minimum_scale = 0
        pl = ch.plots[0]
        pl.gap_width, pl.has_data_labels = 45, True
        pl.data_labels.number_format, pl.data_labels.number_format_is_linked = fmt, False
        pl.series[0].format.fill.solid()
        pl.series[0].format.fill.fore_color.rgb = rgb(NAVY)
        pl.series[0].invert_if_negative = False

    def cut(s, n=46):
        if len(s) <= n:
            return s
        c = s[:n - 1]
        return (c[:c.rfind(' ')] if c.rfind(' ') > n * 0.6 else c).rstrip(' ,&-') + '\u2026'

    good, bad, check = ep.reading(ctx)
    said = 'not rated' if x['sc'] is None else f'{x["v"].lower()}, {x["sc"]} of 100'
    sl = slide(f'{cut(x["n"], 58)} ({x["t"]}): {said}')
    snap = snapshot(ctx)
    half = (len(snap) + 1) // 2
    table(sl, [('Figure', 'Value')] + snap[:half], [2.5, 3.4])
    table(sl, [('Figure', 'Value')] + snap[half:], [2.5, 3.4], left=6.8)
    y = 1.45 + 0.36 * (half + 1) + 0.45
    text(sl, 'The short version', y, 0.4, 14, bold=True)
    text(sl, ([f'For: {good[0]}'] if good else []) + ([f'Against: {bad[0]}'] if bad else []) + [f'Check: {check[0]}'],
         y + 0.38, 1.5, 14)

    scored = [(n, w, s, v) for n, w, s, v in ctx['pillars'] if s is not None]
    if scored:
        hi, lo = max(scored, key=lambda z: z[2]), min(scored, key=lambda z: z[2])
        sl = slide(f'{hi[0]} is its best pillar, {lo[0].lower()} its weakest' if hi[2] != lo[2] else 'How the score is made')
        bars(sl, [z[0] for z in scored], [z[2] for z in scored], (0.5, 1.4, 4.9, 4.6), '0', 13)
        table(sl, [('Pillar', 'Weight', 'Figures behind it, each scored out of 100')] + [
            (n, f'{w}%', ', '.join(f'{a} {b}' for a, b in v) or ('n/a' if s is None else 'Neutral, no trend data yet'))
            for n, w, s, v in ctx['pillars']], [2.2, 0.9, 4.1], left=5.5, right=(1,))

    path, risk = price_path(ctx, text=False), window_rows(ctx)
    if path:
        ends = [z for z in path if z[2] is not None]
        gap = ends[-1][1] - ends[-1][2] if ends else None
        span = '5Y' if '5Y' in (ctx.get('spans') or []) else None
        when = 'over five years' if span else 'since the chart begins'
        title = ('Price record' if gap is None else f'It has kept pace with the S&P 500 {when}' if abs(gap) < 3 else
                 f'It has {"beaten" if gap > 0 else "trailed"} the S&P 500 {when}, by {abs(gap):.0f} points')
        ccy = ctx.get('ccy') or x['ccy']
        sl = slide(title, f'Start = 100, month ends, dividends included on both. {x["t"]} in {ccy}, the S&P 500 in US dollars.')
        d = CategoryChartData()
        d.categories = [z[0] for z in path]
        d.add_series(x['t'], [z[1] for z in path])
        if ends:
            d.add_series('S&P 500', [z[2] for z in path])
        ch = sl.shapes.add_chart(XL_CHART_TYPE.LINE, Inches(0.5), Inches(1.75), Inches(6.7), Inches(4.9), d).chart
        style(ch)
        ch.has_legend, ch.legend.position, ch.legend.include_in_layout = True, XL_LEGEND_POSITION.TOP, False
        for s, col in zip(ch.plots[0].series, (NAVY, GOLD)):
            s.format.line.color.rgb, s.format.line.width, s.smooth = rgb(col), Pt(2.25), False
        ch.value_axis.major_gridlines.format.line.color.rgb = rgb(LINE)
        ch.value_axis.format.line.fill.background()
        ch.value_axis.tick_labels.number_format, ch.value_axis.tick_labels.number_format_is_linked = '0', False
        ch.category_axis.format.line.color.rgb = rgb(LINE)
        low = min(v for z in path for v in z[1:] if v is not None)
        ch.value_axis.minimum_scale = max(0, int(low * 0.9 // 10 * 10))
        ch.category_axis.tick_labels.number_format, ch.category_axis.tick_labels.number_format_is_linked = 'mmm yyyy', False
        ch.category_axis.major_tick_mark = XL_TICK_MARK.OUTSIDE
        ax = ch.category_axis._element
        ns = '{http://schemas.openxmlformats.org/drawingml/2006/chart}'
        for tag, val in (('baseTimeUnit', 'months'), ('majorUnit', '12' if len(path) > 30 else '3'), ('majorTimeUnit', 'months')):
            for old in ax.findall(ns + tag):
                ax.remove(old)
            e = ax.makeelement(ns + tag, {'val': val})
            ax.append(e)
        if risk:
            one = lambda v, s='%': 'n/a' if v is None else ep.minus(f'{v:.1f}{s}')
            table(sl, [('Window', 'Change', 'Against S&P', 'Worst fall', 'Volatility')] + [
                (w, one(a), one(b, ' pts'), one(c), one(e)) for w, a, b, c, e, _ in risk], [0.95, 1.05, 1.25, 1.1, 1.1], y=1.85, left=7.25, right=(1, 2, 3, 4))
    sl = slide('What the figures say')
    for i, (h, xs) in enumerate((('In its favour', good), ('Against it', bad), ('Check before acting', check))):
        text(sl, h, 1.45, 0.4, 16, NAVY, bold=True, left=0.6 + i * 4.1, w=3.8)
        text(sl, xs or ['Nothing stands out.'], 1.95, 4.6, 14, left=0.6 + i * 4.1, w=3.8, gap=9)
    head = ('Ticker', 'Fund', 'Type', 'Score', 'Cost', 'Assets', '1 year', '3 yr a year', 'Momentum')
    line = lambda p: (p['t'], cut(p['n']), p['type'], p['sc'], ep.pct(p['cost'], 2), ep.money(p['aum']), ep.pct(p['r1'], 1),
                      ep.pct(p['r3'], 1), p['stage'])
    wid = [1.2, 3.9, 0.8, 0.8, 0.9, 1.15, 0.9, 1.05, 1.4]
    if ctx['peers'] and x['g'] not in ('Leveraged and inverse', 'Not classified'):
        sl = slide(f'{x["g"]}: it ranks {ctx["rank"]} of {ctx["rank_of"]}' if ctx['rank'] else f'Best scored peers in {x["g"]}',
                   f'The best scored {"US listed" if x["type"] == "US" else "UCITS"} funds in the group, with this one kept in.')
        table(sl, [('Ticker', 'Fund', 'Score', 'Cost', 'Assets')] + [
            (p['t'], cut(p['n'], 42), p['sc'], ep.pct(p['cost'], 2), ep.money(p['aum'])) for p in ctx['peers']],
            [1.2, 3.6, 0.75, 0.8, 1.15], y=1.85, right=(2, 3, 4))
        have = [p for p in ctx['peers'] if p['r3'] is not None]
        if len(have) > 1:
            text(sl, 'Three year return, % a year', 1.85, 0.35, 14, bold=True, left=8.3, w=4.4)
            bars(sl, [p['t'] for p in have], [p['r3'] for p in have], (8.2, 2.2, 4.5, 0.4 + 0.4 * len(have)))
    if ctx['same']:
        p = ctx['same'][0]
        table(slide(f'{p["t"]} is the cheapest other fund on the same index, at {ep.pct(p["cost"], 2)} a year', cut(x['ix'], 110)),
              [head] + [line(p) for p in ctx['same']], wid, y=1.85, size=12, right=(3, 4, 5, 6, 7))
    rows = ctx['look']['rows'][:10]
    if rows:
        lk = ctx['look']
        sl = slide(f'The {len(rows)} largest holdings listed are {lk["seen"]:.0f}% of the fund',
                   f'Stocks held by superinvestors make up {lk["marquee"]:.0f}% of the fund, counting only these.' if lk['known'] else None)
        table(sl, [('Symbol', 'Holding', 'Superinvestor held')] + [
            (str(h['symbol']), cut(str(h['name']), 40), 'Yes' if h['stock'] and h['stock'].get('marquee') else 'No')
            for h in rows], [1.3, 3.9, 1.9], y=1.85)
        text(sl, 'Weight in the fund, %', 1.85, 0.35, 14, bold=True, left=8.1, w=4.4)
        bars(sl, [str(h['symbol']) for h in rows], [h['weight'] for h in rows], (8.0, 2.2, 4.7, 0.4 + 0.4 * len(rows)))
    text(slide('Reading these pages'), [
        'The score compares funds that do the same job. It does not say the market they track is worth owning.',
        'Returns are in US dollars. Yahoo lists only the ten largest holdings, so the superinvestor reading is partial.',
        'US listed funds can expose non-US investors to US estate tax and higher dividend withholding. Confirm with a tax adviser.',
        'For internal research. Not investment advice.'], 1.5, 4, 15, gap=12)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
