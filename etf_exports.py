"""Excel and PowerPoint exports of a fund page. Same figures as the page."""
import io

import etf_page as ep

NAVY, GOLD, INK, LINE = '1F3864', 'BF8F00', '1A1A1A', 'D8DEE9'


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
    from openpyxl.styles import Alignment, Font, PatternFill
    wb, x = Workbook(), ctx['f']

    def sheet(title, head, rows, widths, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title
        ws.append(head)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor=NAVY)
        for r in rows:
            ws.append([round(v, 4) if isinstance(v, float) else v for v in r])
        for i, w in enumerate(widths):
            ws.column_dimensions['ABCDEFGHIJKLM'[i]].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical='top')
        ws.freeze_panes = 'A2'

    sheet('Summary', [f'{x["t"]}, {x["n"]}', f'Data {ctx["as_of"]}'], snapshot(ctx), [36, 60], True)
    sheet('Score', ['Pillar', 'Weight %', 'Score', 'Figures'],
          [[n, w, s, ', '.join(f'{a} {b}' for a, b in v)] for n, w, s, v in ctx['pillars']], [26, 10, 8, 90])
    good, bad, check = ep.reading(ctx)
    sheet('Reading', ['Side', 'Point'], [['In its favour', z] for z in good] + [['Against it', z] for z in bad]
          + [['Check before acting', z] for z in check], [22, 110])
    cols = ['Ticker', 'Fund', 'Type', 'ISIN', 'Score', 'Cost %', 'Assets, USD m', '1 year %', '3 years % a year', 'Momentum']
    line = lambda p: [p['t'], p['n'], p['type'], p['isin'], p['sc'], p['cost'], None if p['aum'] is None else p['aum'] / 1e6,
                      p['r1'], p['r3'], p['stage']]
    wid = [11, 46, 8, 15, 8, 9, 14, 10, 14, 16]
    sheet('Peers', cols, [line(p) for p in ctx['peers']], wid)
    if ctx['same']:
        sheet('Same index', cols, [line(p) for p in ctx['same']], wid)
    if ctx['look']['rows']:
        sheet('Holdings', ['Symbol', 'Holding', 'Weight %', 'Superinvestor held'],
              [[h['symbol'], h['name'], h['weight'], 'Yes' if h['stock'] and h['stock'].get('marquee') else ''] for h in ctx['look']['rows']],
              [14, 44, 10, 20])
    rows = window_rows(ctx)
    if rows:
        sheet('Risk', ['Window', 'Change %', 'Against S&P 500, points', 'Worst fall %', 'Volatility %', 'Beta'], rows, [10, 12, 22, 14, 14, 9])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_pptx(ctx):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR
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

    def slide(title):
        sl = prs.slides.add_slide(prs.slide_layouts[6])
        text(sl, title, 0.35, 0.7, 24, NAVY, 'Georgia')
        ln = sl.shapes.add_connector(1, Inches(0.6), Inches(1.2), Inches(12.7), Inches(1.2))
        ln.line.color.rgb, ln.line.width = rgb(GOLD), Pt(1.5)
        text(sl, f'MICS International  |  {x["t"]}  |  ETF data {ctx["as_of"]}', 6.95, 0.3, 9)
        return sl

    def table(sl, rows, widths, y=1.45, size=12, left=0.6):
        t = sl.shapes.add_table(len(rows), len(rows[0]), Inches(left), Inches(y), Inches(sum(widths)), Inches(0.36 * len(rows))).table
        for j, w in enumerate(widths):
            t.columns[j].width = Inches(w)
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                c = t.cell(i, j)
                c.text, c.vertical_anchor = 'n/a' if v is None else str(v), MSO_ANCHOR.MIDDLE
                c.margin_top = c.margin_bottom = Inches(0.03)
                c.fill.solid()
                c.fill.fore_color.rgb = rgb(NAVY if not i else 'FFFFFF')
                for r in c.text_frame.paragraphs[0].runs:
                    r.font.size, r.font.name, r.font.bold = Pt(size), 'Calibri', not i
                    r.font.color.rgb = rgb('FFFFFF' if not i else INK)

    sl = slide(f'{x["n"]} ({x["t"]}): {x["v"].lower()}' + ('' if x['sc'] is None else f', {x["sc"]} of 100'))
    snap = snapshot(ctx)
    half = (len(snap) + 1) // 2
    table(sl, [('Figure', 'Value')] + snap[:half], [2.5, 3.4])
    table(sl, [('Figure', 'Value')] + snap[half:], [2.5, 3.4], left=6.8)
    sl = slide('How the score is made')
    table(sl, [('Pillar', 'Weight', 'Score', 'Figures behind it')] + [
        (n, f'{w}%', s, ', '.join(f'{a} {b}' for a, b in v)) for n, w, s, v in ctx['pillars']], [2.6, 0.9, 0.9, 7.7])
    good, bad, check = ep.reading(ctx)
    sl = slide('What the figures say')
    for i, (h, xs) in enumerate((('In its favour', good), ('Against it', bad), ('Check before acting', check))):
        text(sl, h, 1.45, 0.4, 16, NAVY, bold=True, left=0.6 + i * 4.1, w=3.8)
        text(sl, xs or ['Nothing stands out.'], 1.95, 4.6, 13, left=0.6 + i * 4.1, w=3.8, gap=9)
    cut = lambda s: s if len(s) <= 46 else s[:44] + '...'
    head = ('Ticker', 'Fund', 'Type', 'Score', 'Cost', 'Assets', '1 year', '3 yr a year', 'Momentum')
    line = lambda p: (p['t'], cut(p['n']), p['type'], p['sc'], ep.pct(p['cost'], 2), ep.money(p['aum']), ep.pct(p['r1'], 1),
                      ep.pct(p['r3'], 1), p['stage'])
    wid = [1.1, 4.0, 0.8, 0.8, 0.9, 1.15, 0.9, 1.05, 1.4]
    if ctx['peers']:
        table(slide(f'Best scored peers in {x["g"]}'), [head] + [line(p) for p in ctx['peers']], wid, size=11)
    if ctx['same']:
        table(slide('Other funds on the same index, cheapest first'), [head] + [line(p) for p in ctx['same']], wid, size=11)
    if ctx['look']['rows']:
        table(slide('Largest holdings'), [('Symbol', 'Holding', 'Weight', 'Superinvestor held')] + [
            (h['symbol'], h['name'], ep.pct(h['weight'], 1), 'Yes' if h['stock'] and h['stock'].get('marquee') else 'No')
            for h in ctx['look']['rows'][:10]], [1.6, 5.6, 1.3, 2.2])
    text(slide('Reading these pages'), [
        'The score compares funds that do the same job. It does not say the market they track is worth owning.',
        'Returns are in US dollars. Yahoo lists only the ten largest holdings, so the superinvestor reading is partial.',
        'US listed funds can expose non-US investors to US estate tax and higher dividend withholding. Confirm with a tax adviser.',
        'For internal research. Not investment advice.'], 1.5, 4, 15, gap=12)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
