"""Compile page.html into one self-contained index.html.

Prose never holds a typed number. It holds placeholders, and an unknown key, a
wrong unit or a leftover brace stops the build.
"""

import html
import json
import re

from .common import ASSETS, DataError, fmt_date, fmt_money, fmt_pct, fmt_short, set_currency

TOKEN = re.compile(r"\{\{\s*(.*?)\s*\}\}", re.S)
TYPED = re.compile(r"[$\u20ac\u00a3]\s?\d[\d,.]*|\b\d[\d,.]*\s?(?:%|percent\b)|\b\d{1,3}(?:,\d{3})+\b")
BANNED = re.compile(r"<\s*(script|iframe|link|object|embed|img|form|base|meta)\b|https?:|\bon\w+\s*=|url\(|@import", re.I)
MONEY = {
    "money": lambda c: fmt_money(c), "cents": lambda c: fmt_money(c, 2), "short": fmt_short,
    "abs": lambda c: fmt_money(abs(c)), "signed": lambda c: fmt_money(c, 0, True),
}


def _conditions(text, flags):
    """Resolve {{#if name}} ... {{/if}} blocks, which may nest. {{#if !name}} means not."""
    out, stack, position = [], [], 0
    for m in re.finditer(r"\{\{\s*(#if\s+(!?)([\w]+)|/if)\s*\}\}", text):
        if all(stack):
            out.append(text[position:m.start()])
        position = m.end()
        if m.group(1) == "/if":
            if not stack:
                raise DataError("page.html has a closing {{/if}} with no opening.")
            stack.pop()
        else:
            if m.group(3) not in flags:
                raise DataError("page.html asks about '%s', which is not a known condition." % m.group(3))
            stack.append(bool(flags[m.group(3)]) != bool(m.group(2)))
    if stack:
        raise DataError("page.html has an {{#if}} that is never closed.")
    return "".join(out) + text[position:]


def _table(columns, rows):
    esc = html.escape
    money = re.compile(r"^[+-]?(?:CA\$|A\$|CHF\s|[$\u20ac\u00a3])?[\d,.]+%?$")
    numeric = [any(money.match(str(r[i])) for r in rows) for i in range(len(columns))]
    head = "".join('<th scope="col"%s>%s</th>' % (' class="n"' if n else "", esc(c)) for c, n in zip(columns, numeric))
    body = "".join("<tr>%s</tr>" % "".join(
        '<td class="n">%s</td>' % esc(str(c)) if money.match(str(c)) else "<td>%s</td>" % esc(str(c)) for c in r)
        for r in rows)
    return '<div class="table"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (head, body)


def compile_body(ws, model):
    """Return (html, names of charts used, keys used)."""
    set_currency(ws.load_state()["currency"])
    if not ws.page.exists():
        raise DataError("page.html is missing. Run init to restore it.")
    source = re.sub(r"<!--.*?-->", "", ws.page.read_text(encoding="utf-8"), flags=re.S)
    banned = BANNED.search(source)
    if banned:
        raise DataError("page.html contains '%s', which could reach outside the page." % banned.group(0))
    typed = TYPED.search(re.sub(r"<[^>]+>", " ", TOKEN.sub(" ", source)))
    if typed:
        raise DataError("page.html has a typed number, '%s'. Use a placeholder such as {{money:net_worth}} so it "
                        "cannot go stale." % typed.group(0).strip())
    text = _conditions(source, model.flags)
    charts, keys = [], []

    def fill(match):
        spec = match.group(1)
        kind, _, rest = spec.partition(":")
        key, *extra = [p.strip() for p in rest.split("|")]
        if kind == "chart":
            chart = model.charts.get(key)
            if chart is None:
                raise DataError("page.html asks for a chart called '%s', which this data cannot draw." % key)
            charts.append(key)
            return ('<div class="chart" data-chart="%s"><noscript>The picture needs JavaScript. The table below has the '
                    'same numbers.</noscript></div><details class="data"><summary>See the numbers</summary>%s</details>'
                    % (key, _table(chart["columns"], chart["rows"])))
        if kind == "table":
            if key not in model.tables:
                raise DataError("page.html asks for a table called '%s', which does not exist." % key)
            return _table(*model.tables[key])
        value = model.values.get(key)
        if value is None or value.raw is None:
            raise DataError("page.html uses {{%s}}, but there is no value for it." % spec)
        keys.append(key)
        if kind == "standing":
            return '<span class="standing s-%s">%s</span>' % (value.standing.lower(), value.standing)
        if kind == "word":
            if len(extra) != 3 or value.unit in ("text", "date"):
                raise DataError("{{%s}} needs three choices: {{word:key|up|down|same}}." % spec)
            return html.escape(extra[0] if value.raw > 0 else extra[1] if value.raw < 0 else extra[2])
        allowed = {"money": MONEY, "pct": {"pct": fmt_pct}, "number": {"num": lambda n: "{:,.1f}".format(n).replace(".0", "")},
                   "text": {"text": str}, "date": {"date": fmt_date}}[value.unit]
        if kind not in allowed:
            raise DataError("{{%s}} does not fit. '%s' holds %s, so use %s." % (
                spec, key, value.unit, " or ".join(allowed)))
        return html.escape(allowed[kind](value.raw))
    text = TOKEN.sub(fill, text)
    left = re.search(r"\{\{.{0,40}|.{0,40}\}\}", text)
    if left:
        raise DataError("page.html has an unfinished placeholder near '%s'." % left.group(0))
    return text, charts, keys


def render(ws, model, draft_notes=None):
    body, charts, keys = compile_body(ws, model)
    state = ws.load_state()
    core = ["net_worth", "assets", "debts", "income", "spending", "taxes_paid"]
    values = {}
    for k in dict.fromkeys(core + keys):
        v = model.values.get(k)
        if v is not None and v.unit in ("money", "pct", "number"):
            values[k] = round(v.raw / 100, 2) if v.unit == "money" else v.raw
    payload = {"fingerprint": ws.fingerprint(), "stage": state["stage"], "currency": state["currency"],
               "values": values,
               "charts": {k: {"kind": model.charts[k]["kind"], "data": model.charts[k]["data"]} for k in charts}}
    try:
        embedded = json.dumps(payload, allow_nan=False, sort_keys=True).replace("<", "\\u003c")
    except ValueError:
        raise DataError("A chart or value is not a real number (NaN or infinity). The page was not written.")
    draft = ""
    if draft_notes:
        draft = '<div class="draft"><strong>Draft. %d check(s) are failing, so do not rely on these numbers.</strong><ul>%s</ul></div>' % (
            len(draft_notes), "".join("<li>%s. %s</li>" % (html.escape(i["title"]), html.escape(i["detail"]))
                                      for i in draft_notes))
    shell = (ASSETS / "page_template.html").read_text(encoding="utf-8")
    parts = {"title": html.escape("%s, %s" % (state["title"], state["year"])),
             "css": (ASSETS / "page.css").read_text(encoding="utf-8"),
             "js": (ASSETS / "charts.js").read_text(encoding="utf-8"), "data": embedded, "body": body, "draft": draft}
    return re.sub(r"%%(\w+)%%", lambda m: parts[m.group(1)], shell)
