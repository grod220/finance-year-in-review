/* Offline chart renderers. Each one takes data and options and returns markup, so it can be
   tested without a browser. mount() draws them, and one broken chart never takes down the page. */
(function (root) {
  "use strict";

  /* ------------------------------------------------------------ color */
  var BASE = {
    cash: "#23837a", investments: "#2f6fa7", retirement: "#5a5aa6", property: "#946820", business: "#7a6a55",
    debt: "#b5483a", income: "#2f8a57", refund: "#5c9c76", spending: "#c2623a", tax: "#8f4068",
    untraced: "#6f7f87", unsorted: "#93a1a8", other: "#8a8070", total: "#0d2b38",
    access_ready: "#23837a", access_sell: "#2f6fa7", access_roth: "#8a76bf", access_taxed: "#5a5aa6",
    access_purpose: "#4f8f6a", access_fixed: "#946820", access_business: "#7a6a55"
  };
  var WARM = ["#c2623a", "#d08a3c", "#a4503f", "#b9873f", "#cf7a5a", "#8f5c38", "#bf9a4d", "#a56a5e", "#d79b6c", "#7f5242",
    "#c7774a", "#b06f3c"];
  var COOL = ["#2f6fa7", "#6fa3c8", "#23837a", "#8fb7a9", "#48618f", "#a9bfd2", "#5a5aa6"];
  var FIXED = {
    "purpose:home": 0, "purpose:food": 1, "purpose:health": 2, "purpose:travel": 3, "purpose:family and giving": 4,
    "purpose:car": 5, "purpose:fun and hobbies": 6, "purpose:insurance": 7
  };

  function hash(s) {
    var h = 7;
    for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    return h;
  }
  function rgb(hex) { return [1, 3, 5].map(function (i) { return parseInt(hex.substr(i, 2), 16); }); }
  function mix(hex, other, share) {
    var a = rgb(hex), b = rgb(other);
    return "#" + a.map(function (v, i) {
      return ("0" + Math.round(v * (1 - share) + b[i] * share).toString(16)).slice(-2);
    }).join("");
  }
  /* The one place a color is chosen. The same idea has the same color in every chart. */
  function color(name, dark) {
    var key = String(name || "other"), low = key.toLowerCase(), hex;
    if (BASE[key]) hex = BASE[key];
    else if (low.indexOf("purpose:") === 0) hex = WARM[low in FIXED ? FIXED[low] : hash(low) % WARM.length];
    else if (low.indexOf("class:") === 0) hex = COOL[hash(low) % COOL.length];
    else if (low.indexOf("tax:") === 0) {
      hex = low.indexOf("roth") > 0 ? BASE.access_roth : low.indexOf("taxable") > 0 ? BASE.investments
        : low.indexOf("health") > 0 ? BASE.access_purpose : BASE.retirement;
    } else hex = BASE.other;
    return dark ? mix(hex, "#ffffff", 0.38) : hex;
  }
  function luminance(hex) {
    var c = rgb(hex).map(function (v) {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function contrast(a, b) {
    var x = luminance(a), y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }
  /* White, then navy, then black. One of them always reaches 4.5 to 1, whatever the fill. */
  function inkOn(fill) {
    return ["#ffffff", "#0d2b38"].filter(function (c) { return contrast(fill, c) >= 4.5; })[0] || "#000000";
  }
  function theme(o) {
    return o && o.dark ? { ink: "#f2f7f8", soft: "#b9cbd2", line: "#3b5866", ground: "#0d2b38" }
      : { ink: "#16303b", soft: "#536872", line: "#cfdadd", ground: "#ffffff" };
  }

  /* ------------------------------------------------------------ numbers and text */
  var currency = "USD";
  function finite(v, what) {
    if (typeof v !== "number" || !isFinite(v)) throw new Error((what || "A value") + " is not a number.");
    return v;
  }
  function format(v, digits) {
    v = finite(v);
    if (Math.abs(v) < 0.5 / Math.pow(10, digits)) v = 0;   /* no "-0" */
    return new Intl.NumberFormat("en-US", {
      style: "currency", currency: currency, minimumFractionDigits: digits, maximumFractionDigits: digits
    }).format(v);
  }
  function full(v) { return format(v, 0); }
  function signed(v) { var t = full(v); return v > 0 && Math.abs(v) >= 0.5 ? "+" + t : t; }
  /* $820, $9.4k, $125k, $1.32M. Same steps as fmt_short in common.py. */
  function short(v) {
    v = finite(v);
    var a = Math.abs(v), s = v < 0 ? -1 : 1;
    if (a < 999.5) return format(v, 0);
    if (a < 9950) return format(s * a / 1e3, 1) + "k";
    if (a < 999500) return format(s * a / 1e3, 0) + "k";
    return format(s * a / 1e6, a < 9995000 ? 2 : 1) + "M";
  }
  function percent(v, digits) {
    return new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: digits === undefined ? 1 : digits })
      .format(Math.abs(finite(v)) < 1e-9 ? 0 : v);
  }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function sum(list) { return list.reduce(function (t, v) { return t + v; }, 0); }
  function values(list) { return list.map(function (x) { return finite(x.value, x.label); }); }
  /* Drop zeros, but let a value that is not a number raise an error instead of vanishing. */
  function present(list) { return (list || []).filter(function (x) { return finite(x.value, x.label) !== 0; }); }
  function fit(s, width, size) {
    s = String(s);
    var room = Math.floor(width / ((size || 14) * 0.54));
    return s.length <= room ? s : room < 3 ? "" : s.slice(0, room - 1).trim() + "\u2026";
  }
  function tip(text) { return ' tabindex="0" data-tip="' + esc(text) + '" aria-label="' + esc(text) + '"'; }
  function n(v) { return Math.round(v * 100) / 100; }
  function rect(x, y, w, h, fill, extra) {
    return '<rect x="' + n(x) + '" y="' + n(y) + '" width="' + n(Math.max(0, w)) + '" height="' + n(Math.max(0, h)) +
      '" fill="' + fill + '"' + (extra || "") + "/>";
  }
  function text(x, y, s, fill, anchor, size, weight) {
    return '<text x="' + n(x) + '" y="' + n(y) + '" fill="' + fill + '" font-size="' + (size || 14) + '"' +
      (anchor ? ' text-anchor="' + anchor + '"' : "") + (weight ? ' font-weight="' + weight + '"' : "") + ">" + esc(s) + "</text>";
  }
  function line(x1, y1, x2, y2, stroke, extra) {
    return '<line x1="' + n(x1) + '" y1="' + n(y1) + '" x2="' + n(x2) + '" y2="' + n(y2) + '" stroke="' + stroke + '"' +
      (extra || "") + "/>";
  }
  function svg(w, h, label, body) {
    return '<svg viewBox="0 0 ' + n(w) + " " + n(h) + '" width="100%" role="group" aria-label="' + esc(label) + '">' + body + "</svg>";
  }
  function legend(items) {
    return '<ul class="legend">' + items.map(function (i) {
      return '<li><span class="key" style="background:' + i.fill + '"></span>' + esc(i.label) +
        (i.note ? ' <span class="note">' + esc(i.note) + "</span>" : "") + "</li>";
    }).join("") + "</ul>";
  }
  function empty(message) { return '<p class="empty">' + esc(message || "There is nothing to show here yet.") + "</p>"; }
  /* Round tick values that cover min and max. */
  function ticks(min, max, count) {
    if (min === max) { max = min + (Math.abs(min) || 1); }
    var raw = (max - min) / (count || 4), p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
    var step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p, out = [];
    for (var i = Math.floor(min / step + 1e-9); i <= Math.ceil(max / step - 1e-9); i++) out.push(i * step || 0);
    return out;
  }
  function scale(d0, d1, r0, r1) { return function (v) { return r0 + (v - d0) / (d1 - d0) * (r1 - r0); }; }

  /* ------------------------------------------------------------ charts */

  function netWorthHistory(d, o) {
    var t = theme(o), w = o.width, years = d.years || [];
    if (!years.length) return empty();
    var hi = 0, lo = 0, families = {};
    years.forEach(function (y) {
      var up = 0, down = 0;
      y.parts.forEach(function (p) {
        finite(p.value, p.label);
        families[p.label] = p.color;
        if (p.value > 0) up += p.value; else down += p.value;
      });
      hi = Math.max(hi, up, y.net); lo = Math.min(lo, down, y.net);
    });
    if (hi === 0 && lo === 0) return empty();
    var tk = ticks(lo, hi, 5), left = 58, h = w < 520 ? 300 : 360, top = 26, bottom = h - 30;
    var y = scale(tk[0], tk[tk.length - 1], bottom, top), slot = (w - left - 6) / years.length;
    var bar = Math.min(84, slot * 0.62), body = "", path = [];
    tk.forEach(function (v) {
      body += line(left, y(v), w, y(v), v === 0 ? t.soft : t.line) + text(left - 8, y(v) + 4, short(v), t.soft, "end", 12);
    });
    years.forEach(function (yr, i) {
      var cx = left + slot * (i + 0.5), up = 0, down = 0;
      yr.parts.forEach(function (p) {
        if (!p.value) return;
        var from = p.value > 0 ? up : down, to = from + p.value;
        if (p.value > 0) up = to; else down = to;
        body += rect(cx - bar / 2, Math.min(y(from), y(to)), bar, Math.abs(y(from) - y(to)), color(p.color, o.dark),
          ' stroke="' + t.ground + '" stroke-width="1"' + (yr.partial ? ' opacity="0.55"' : "") +
          tip(yr.label + ", " + p.label + ", " + full(p.value)));
      });
      path.push(n(cx) + "," + n(y(yr.net)));
      body += text(cx, h - 8, yr.label + (yr.partial ? "*" : ""), t.ink, "middle", 13);
    });
    if (path.length > 1) body += '<polyline points="' + path.join(" ") + '" fill="none" stroke="' + t.ink + '" stroke-width="2"/>';
    years.forEach(function (yr, i) {
      var cx = left + slot * (i + 0.5), up = sum(yr.parts.map(function (p) { return Math.max(0, p.value); }));
      body += '<circle cx="' + n(cx) + '" cy="' + n(y(yr.net)) + '" r="5" fill="' + t.ground + '" stroke="' + t.ink +
        '" stroke-width="2"' + tip(yr.label + ", net worth " + full(yr.net)) + "/>";
      body += text(cx, y(Math.max(up, yr.net, 0)) - 9, short(yr.net), t.ink, "middle", slot < 56 ? 11 : 14, 700);
    });
    return svg(w, h, "Net worth by year", body) + legend(Object.keys(families).map(function (k) {
      return { label: k, fill: color(families[k], o.dark) };
    }).concat([{ label: "Net worth", fill: t.ink }])) +
      (years.some(function (x) { return x.partial; }) ? '<p class="hint">* Some accounts have no record for this date.</p>' : "");
  }

  /* Draws only after adding up both sides itself, to the cent. */
  function flow(d, o) {
    var t = theme(o), w = o.width;
    var ins = present(d["in"]), outs = present(d.out);
    var cents = function (l) { return sum(values(l).map(function (v) { return Math.round(v * 100); })); };
    var a = cents(ins), b = cents(outs), total = a / 100;
    if (a !== b) throw new Error("Money in is " + format(a / 100, 2) + " but money out is " + format(b / 100, 2) + ".");
    if (!a) return empty();
    if (ins.concat(outs).some(function (x) { return x.value < 0; })) throw new Error("A flow cannot be negative.");
    if (w < 640) {
      var list = function (title, items) {
        return '<h4 class="flowhead">' + title + " <b>" + full(total) + "</b></h4>" + items.map(function (x) {
          return '<div class="flowrow"' + tip(x.label + ", " + full(x.value)) + '><span>' + esc(x.label) + "</span><b>" + full(x.value) +
            '</b><i style="width:' + n(Math.max(0.6, x.value / Math.max(ins[0].value, outs[0].value) * 100)) + "%;background:" +
            color(x.color, o.dark) + '"></i></div>';
        }).join("");
      };
      ins.sort(bigFirst); outs.sort(bigFirst);
      return '<div class="flowlist">' + list("Money in", ins) + list("Money out", outs) + "</div>";
    }
    var most = Math.max(ins.length, outs.length), usable = Math.max(300, most * 27), pad = 7, node = 12;
    var side = Math.min(250, w * 0.29), k = usable * 0.78 / total;
    function place(items) {
      var y = 0;
      return items.map(function (x) {
        var thick = x.value * k, slot = Math.max(thick, 22), at = { x: x, thick: thick, y: y + (slot - thick) / 2, mid: y + slot / 2 };
        y += slot + pad;
        at.end = y - pad;
        return at;
      });
    }
    var L = place(ins), R = place(outs), lh = L[L.length - 1].end, rh = R[R.length - 1].end, h = Math.max(lh, rh) + 44;
    var mid = w / 2, trunk = total * k, ty = 34 + (Math.max(lh, rh) - trunk) / 2, body = "";
    function draw(nodes, height, isIn) {
      var offset = 34 + (Math.max(lh, rh) - height) / 2, at = ty;
      nodes.forEach(function (q) {
        var x0 = isIn ? side + node : mid + 8, x1 = isIn ? mid - 8 : w - side - node, y = offset + q.y, c = color(q.x.color, o.dark);
        var a0 = isIn ? y : at, a1 = isIn ? at : y, m = (x0 + x1) / 2, th = Math.max(q.thick, 0.8);
        var share = q.x.label + ", " + full(q.x.value) + ", " + percent(q.x.value / total) + " of the total";
        body += '<path d="M' + n(x0) + " " + n(a0) + "C" + n(m) + " " + n(a0) + " " + n(m) + " " + n(a1) + " " + n(x1) + " " + n(a1) +
          "L" + n(x1) + " " + n(a1 + th) + "C" + n(m) + " " + n(a1 + th) + " " + n(m) + " " + n(a0 + th) + " " + n(x0) + " " +
          n(a0 + th) + 'Z" fill="' + c + '" opacity="0.5"/>';
        body += rect(isIn ? side : w - side - node, y, node, th, c, tip(share));
        var tx = isIn ? side - 10 : w - side + 10, room = side - 20 - 62;
        body += '<text x="' + n(tx) + '" y="' + n(offset + q.mid + 5) + '" font-size="14" fill="' + t.ink + '" text-anchor="' +
          (isIn ? "end" : "start") + '">' + esc(fit(q.x.label, room, 14)) + ' <tspan font-weight="700">' + short(q.x.value) + "</tspan></text>";
        at += q.thick;
      });
    }
    draw(L, lh, true); draw(R, rh, false);
    body += rect(mid - 8, ty, 16, trunk, t.ink, tip("Money in and money out are both " + full(total)));
    body += text(side + node, 18, "Money in", t.soft, "end", 13) + text(w - side - node, 18, "Money out", t.soft, "start", 13) +
      text(mid, ty - 10, full(total), t.ink, "middle", 16, 700);
    return svg(w, h, "Money in and money out, both " + full(total), body);
  }
  function bigFirst(a, b) { return b.value - a.value; }

  /* Horizontal bars shared by spent() and ranked(). Handles negative values and narrow screens. */
  function bars(items, o, extra) {
    var t = theme(o), w = o.width, stacked = w < 560;
    if (!items.length || items.every(function (x) { return !x.value && !x.prior; })) return empty();
    var ends = [0];
    items.forEach(function (x) { ends.push(finite(x.value, x.label)); if (typeof x.prior === "number") ends.push(finite(x.prior)); });
    var lo = Math.min.apply(null, ends), hi = Math.max.apply(null, ends);
    var label = stacked ? 0 : Math.min(240, w * 0.3), right = extra.right || 70, row = stacked ? 50 : 36;
    var x = scale(lo, hi === lo ? lo + 1 : hi, label + (lo < 0 ? 56 : 0), w - right), body = "";
    items.forEach(function (it, i) {
      var y = i * row + 4, by = stacked ? y + 20 : y + 4, bh = stacked ? 16 : 20, c = color(it.color, o.dark);
      body += stacked ? text(0, y + 13, fit(it.label, w * 0.96, 14), t.ink, "start", 14)
        : text(label - 10, by + 15, fit(it.label, label - 12, 14), t.ink, "end", 14);
      var full0 = x(Math.min(0, it.value)), full1 = x(Math.max(0, it.value));
      var solid = typeof it.matched === "number" && Math.abs(it.matched) < Math.abs(it.value) && it.matched * it.value >= 0 ? it.matched : it.value;
      body += '<g' + tip(extra.tip(it)) + ">";
      if (solid !== it.value) body += rect(full0, by, full1 - full0, bh, c, ' opacity="0.38"');
      body += rect(x(Math.min(0, solid)), by, Math.abs(x(solid) - x(0)), bh, c) + "</g>";
      if (typeof it.prior === "number") body += line(x(it.prior), by - 4, x(it.prior), by + bh + 4, t.ink, ' stroke-width="3"');
      var after = it.value < 0 ? full0 - 6 : Math.max(full1, typeof it.prior === "number" ? x(it.prior) : 0) + 8;
      body += text(after, by + bh - 4, extra.value(it), t.ink, it.value < 0 ? "end" : "start", 14, 700);
      if (extra.after) body += extra.after(it, w, by + bh - 4, t);
    });
    if (lo < 0) body += line(x(0), 0, x(0), items.length * row, t.soft);
    return svg(w, items.length * row + 6, extra.label, body);
  }

  /* Works with one year of data, and adds last year's marks when a matched year exists. */
  function spent(d, o) {
    var has = !!d.priorYear, total = sum(values(d.items || []));
    var split = (d.items || []).some(function (x) { return typeof x.matched === "number" && x.matched !== x.value; });
    var out = bars(d.items || [], o, {
      label: "Spending by purpose", right: has ? (o.width < 560 ? 130 : 160) : 70,
      value: function (x) { return short(x.value); },
      tip: function (x) {
        var s = x.label + ", " + full(x.value) + (total > 0 && x.value > 0 ? ", " + percent(x.value / total) + " of the total" : "");
        return typeof x.prior === "number" ? s + ". On matched accounts " + full(x.matched) + ", against " + full(x.prior) + " in " + d.priorYear : s;
      },
      after: has ? function (x, w, y, t) {
        return typeof x.prior === "number" ? text(w, y, Math.abs(x.matched - x.prior) < 0.5 ? "same" : (x.matched > x.prior ? "+" : "") +
          short(x.matched - x.prior), t.soft, "end", 13) : "";
      } : null
    });
    if (!has || !(d.items || []).length) return out;
    return '<p class="hint">The upright mark is ' + esc(d.priorYear) + ". The figure on the right is the change on accounts with full records in both years." +
      (split ? " Pale bars are spending on accounts that cannot be compared." : "") + "</p>" + out;
  }

  function ranked(d, o) {
    return bars(d.items || [], o, {
      label: "Largest amounts", right: 70, value: function (x) { return short(x.value); },
      tip: function (x) { return x.label + (x.note ? ", " + x.note : "") + ", " + full(x.value); }
    });
  }

  /* Sideways steps. If the changes are small beside the totals, the axis is cut and says so. */
  function waterfall(d, o) {
    var t = theme(o), w = o.width, steps = d.steps || [], at = 0, stacked = w < 560;
    if (!steps.length) return empty();
    var seen = [], marks = steps.map(function (s) {
      finite(s.value, s.label);
      var from = s.total ? 0 : at;
      if (s.total && seen.length && Math.abs(s.value - at) > 0.005) {
        throw new Error("The steps reach " + format(at, 2) + " but the total says " + format(s.value, 2) + ".");
      }
      at = s.total ? s.value : at + s.value;
      seen.push(at);
      return { s: s, from: from, to: at };
    });
    var lo = Math.min.apply(null, seen), hi = Math.max.apply(null, seen), cut = lo > 0 && (hi - lo) < lo * 0.6;
    var span = hi - lo || Math.abs(hi) || 1;
    var d0 = cut ? lo - span * 0.25 : Math.min(0, lo), d1 = Math.max(0, hi);
    if (d1 === d0) d1 = d0 + 1;
    var label = stacked ? 0 : Math.min(230, w * 0.3), row = stacked ? 52 : 40, x = scale(d0, d1, label + (d0 < 0 ? 56 : 0), w - 78);
    var body = "";
    marks.forEach(function (m, i) {
      var y = i * row + 4, by = stacked ? y + 20 : y + 6, bh = stacked ? 18 : 24, a = x(Math.max(d0, Math.min(m.from, m.to))), b = x(Math.max(m.from, m.to));
      var words = m.s.total ? full(m.s.value) : signed(m.s.value);
      body += stacked ? text(0, y + 13, fit(m.s.label, w, 14), t.ink, "start", 14, m.s.total ? 700 : 0)
        : text(label - 10, by + 17, fit(m.s.label, label - 12, 14), t.ink, "end", 14, m.s.total ? 700 : 0);
      var fill = m.s.total ? (o.dark ? t.soft : color("total")) : color(m.s.color, o.dark);
      body += rect(a, by, Math.max(b - a, 2), bh, fill, tip(m.s.label + ", " + words));
      if (cut && m.s.total) body += '<path d="M' + n(a + 10) + " " + (by - 2) + "l-5 " + (bh / 2 + 2) + "l5 0l-5 " + (bh / 2 + 2) + '" fill="none" stroke="' + t.ground + '" stroke-width="4"/>';
      body += text(b + 8, by + bh - 6, m.s.total ? short(m.s.value) : (m.s.value > 0 ? "+" : "") + short(m.s.value), t.ink, "start", 14, 700);
      if (i < marks.length - 1 && !stacked) body += line(x(m.to), by + bh, x(m.to), by + row, t.soft, ' stroke-dasharray="2 3"');
    });
    return svg(w, marks.length * row + 6, "Steps from the opening to the closing figure", body) +
      (cut ? '<p class="hint">The bars start at ' + short(d0) + ", not zero, so that the changes can be seen.</p>" : "");
  }

  /* One hundred squares, shared out so they always add up to one hundred. */
  function waffle(d, o) {
    var t = theme(o), items = present(d.items), total = sum(values(items));
    if (items.some(function (x) { return x.value < 0; })) throw new Error("Shares cannot be negative.");
    if (!items.length || total <= 0) return empty();
    var parts = items.map(function (x, i) { var e = x.value / total * 100; return { x: x, i: i, whole: Math.floor(e), rest: e % 1 }; });
    var left = 100 - sum(parts.map(function (p) { return p.whole; }));
    parts.slice().sort(function (a, b) { return b.rest - a.rest; }).slice(0, left).forEach(function (p) { p.whole++; });
    var cols = o.width < 560 ? 10 : 20, size = Math.min(o.width / cols, 34), body = "", k = 0;
    parts.forEach(function (p) {
      var cells = "";
      for (var j = 0; j < p.whole; j++, k++) {
        cells += rect((k % cols) * size + 1.5, Math.floor(k / cols) * size + 1.5, size - 3, size - 3, color(p.x.color, o.dark), ' rx="2"');
      }
      if (cells) body += "<g" + tip(p.x.label + ", " + full(p.x.value) + ", " + percent(p.x.value / total)) + ">" + cells + "</g>";
    });
    return '<div style="max-width:' + n(cols * size) + 'px">' + svg(cols * size, 100 / cols * size, "One hundred squares", body) + "</div>" +
      legend(parts.map(function (p) {
        return { label: p.x.label, fill: color(p.x.color, o.dark), note: short(p.x.value) + ", " + percent(p.x.value / total) };
      })) + '<p class="hint">Each square is about ' + short(total / 100) + ".</p>";
  }

  function treemap(d, o) {
    var t = theme(o), w = o.width, items = present(d.items).sort(bigFirst), total = sum(values(items));
    if (items.some(function (x) { return x.value < 0; })) throw new Error("Tiles cannot be negative.");
    if (!items.length) return empty();
    var h = w < 560 ? 420 : 380, area = w * h / total, box = { x: 0, y: 0, w: w, h: h }, body = "", rest = items.slice();
    function worst(row, side) {
      var s = sum(row), r = 0;
      row.forEach(function (v) { r = Math.max(r, side * side * v / (s * s), s * s / (side * side * v)); });
      return r;
    }
    while (rest.length) {
      var side = Math.min(box.w, box.h), row = [rest[0].value * area], count = 1;
      while (count < rest.length && worst(row.concat(rest[count].value * area), side) <= worst(row, side)) row.push(rest[count++].value * area);
      var thick = sum(row) / side, at = 0;
      row.forEach(function (v, i) {
        var long = v / thick, wide = box.w >= box.h;
        var r = wide ? { x: box.x, y: box.y + at, w: thick, h: long } : { x: box.x + at, y: box.y, w: long, h: thick };
        at += long;
        var it = rest[i], c = color(it.color, o.dark), ink = inkOn(c);
        body += "<g" + tip(it.label + ", " + it.group + ", " + full(it.value) + ", " + percent(it.value / total)) + ">" +
          rect(r.x + 1, r.y + 1, r.w - 2, r.h - 2, c, ' rx="3"');
        var name = fit(it.label, r.w - 18, 14);
        if (r.h > 46 && (name === it.label || name.length > 7)) body += text(r.x + 10, r.y + 22, name, ink, "start", 14) + (r.w > 62 ? text(r.x + 10, r.y + 42, short(it.value), ink, "start", 16, 700) : "");
        else if (r.h > 22 && r.w > 44) body += text(r.x + 8, r.y + r.h / 2 + 5, r.w > 150 ? fit(it.label, r.w - 74, 13) + " " + short(it.value) : short(it.value), ink, "start", 13);
        body += "</g>";
      });
      if (box.w >= box.h) { box.x += thick; box.w -= thick; } else { box.y += thick; box.h -= thick; }
      rest = rest.slice(count);
    }
    var groups = {};
    items.forEach(function (x) { groups[x.group] = { c: x.color, v: ((groups[x.group] || {}).v || 0) + x.value }; });
    return svg(w, h, "What we own, sized by value", body) + legend(Object.keys(groups).map(function (g) {
      return { label: g, fill: color(groups[g].c, o.dark), note: short(groups[g].v) };
    }));
  }

  function pies(d, o) {
    var t = theme(o), list = d.pies || [];
    if (!list.length) return empty();
    return '<div class="pies">' + list.map(function (p) {
      var slices = present(p.slices), total = sum(values(slices)), at = -Math.PI / 2, body = "";
      if (slices.some(function (s) { return s.value < 0; })) throw new Error("Pie slices cannot be negative.");
      if (!slices.length) return "<div><h4>" + esc(p.title) + "</h4>" + empty() + "</div>";
      var used = {}, fills = slices.map(function (s) {
        var c = color(s.color, o.dark);
        for (var i = 0; used[c] && i < 12; i++) c = i % 2 ? mix(c, "#0d2b38", 0.22) : mix(c, "#ffffff", 0.3);
        used[c] = 1;
        return c;
      });
      slices.forEach(function (s, i) {
        var share = s.value / total, c = fills[i], words = tip(s.label + ", " + full(s.value) + ", " + percent(share));
        if (share > 0.9999) { body += '<circle cx="100" cy="100" r="96" fill="' + c + '"' + words + "/>"; }  /* an arc cannot draw a whole circle */
        else {
          var end = at + share * Math.PI * 2;
          body += '<path d="M100 100L' + n(100 + 96 * Math.cos(at)) + " " + n(100 + 96 * Math.sin(at)) + "A96 96 0 " + (share > 0.5 ? 1 : 0) +
            " 1 " + n(100 + 96 * Math.cos(end)) + " " + n(100 + 96 * Math.sin(end)) + 'Z" fill="' + c + '" stroke="' + t.ground + '" stroke-width="1.5"' + words + "/>";
          at = end;
        }
        if (share >= 0.09) {
          var m = share > 0.9999 ? 0 : at - share * Math.PI, r = share > 0.9999 ? 0 : 62;
          body += text(100 + r * Math.cos(m), 105 + r * Math.sin(m), percent(share, 0), inkOn(c), "middle", 14, 700);
        }
      });
      return "<div><h4>" + esc(p.title) + '</h4><div class="pie">' + svg(200, 200, p.title, body) + "</div>" + legend(slices.map(function (s, i) {
        return { label: s.label, fill: fills[i], note: short(s.value) };
      })) + "</div>";
    }).join("") + "</div>";
  }

  function lines(d, o) {
    var t = theme(o), w = o.width, all = [];
    (d.series || []).forEach(function (s) { s.values.forEach(function (v) { if (v !== null) all.push(finite(v, s.label)); }); });
    if (!all.length || all.every(function (v) { return !v; })) return empty();
    var tk = ticks(Math.min(0, Math.min.apply(null, all)), Math.max(0, Math.max.apply(null, all)), 4);
    var left = 58, h = w < 520 ? 250 : 300, top = 14, bottom = h - (d.xTitle ? 46 : 28), count = d.x.length;
    var y = scale(tk[0], tk[tk.length - 1], bottom, top), x = scale(0, Math.max(1, count - 1), left + 14, w - 16), body = "";
    tk.forEach(function (v) { body += line(left, y(v), w, y(v), v === 0 ? t.soft : t.line) + text(left - 8, y(v) + 4, short(v), t.soft, "end", 12); });
    var every = Math.ceil(count / Math.max(2, Math.floor((w - left) / 44)));
    d.x.forEach(function (lab, i) { if (i % every === 0) body += text(x(i), bottom + 19, lab, t.soft, "middle", 12); });
    if (d.xTitle) body += text((left + w) / 2, h - 4, d.xTitle, t.soft, "middle", 13);
    d.series.forEach(function (s, k) {
      var c = color(s.color, o.dark), path = "", pen = false;
      s.values.forEach(function (v, i) {
        if (v === null) { pen = false; return; }
        path += (pen ? "L" : "M") + n(x(i)) + " " + n(y(v)); pen = true;
      });
      body += '<path d="' + path + '" fill="none" stroke="' + c + '" stroke-width="3" stroke-linejoin="round"' + (k ? ' stroke-dasharray="7 4"' : "") + "/>";
      s.values.forEach(function (v, i) {
        if (v !== null) body += '<circle cx="' + n(x(i)) + '" cy="' + n(y(v)) + '" r="4" fill="' + c + '"' +
          tip(s.label + ", " + (d.xTitle ? d.xTitle.toLowerCase() + " " : "") + d.x[i] + ", " + full(v)) + "/>";
      });
    });
    return legend(d.series.map(function (s, k) { return { label: s.label + (k ? " (dashed)" : ""), fill: color(s.color, o.dark) }; })) +
      svg(w, h, d.series.map(function (s) { return s.label; }).join(" and "), body);
  }

  var STATUS = { "On track": ["good", "\u2713"], "Worth reviewing": ["watch", "!"], "Needs attention": ["bad", "\u25b2"], "Insufficient evidence": ["none", "?"] };
  function reportCard(d) {
    if (!(d.items || []).length) return empty();
    return '<div class="cards">' + d.items.map(function (i) {
      var s = STATUS[i.status];
      if (!s) throw new Error("'" + i.status + "' is not a known status.");
      return '<article class="card ' + s[0] + '"><header><h4>' + esc(i.area) + '</h4><span class="status"><span aria-hidden="true">' + s[1] + "</span> " +
        esc(i.status) + (i.grade ? " (" + esc(i.grade) + ")" : "") + '</span></header><p class="measure">' + esc(i.measure) +
        (i.estimated ? ' <span class="standing s-estimated">Estimated</span>' : "") + "</p><p>" + esc(i.finding) + '</p><p class="source"><b>Limit used.</b> ' + esc(i.rule) +
        ". <b>Basis.</b> " + esc(i.basis) + ". <b>Source.</b> " + esc(i.source) + ", " + esc(i.where) + "</p></article>";
    }).join("") + "</div>";
  }

  var FYR = {
    charts: { netWorthHistory: netWorthHistory, flow: flow, spent: spent, ranked: ranked, waterfall: waterfall, waffle: waffle,
      treemap: treemap, pies: pies, lines: lines, reportCard: reportCard },
    color: color, inkOn: inkOn, contrast: contrast, full: full, short: short, signed: signed, percent: percent, ticks: ticks,
    setCurrency: function (c) { currency = c; }
  };
  /* Draw one chart. An error becomes a message in its place, and its table still shows the numbers. */
  FYR.draw = function (chart, options) {
    try {
      var run = FYR.charts[chart.kind];
      if (!run) throw new Error("There is no chart called " + chart.kind + ".");
      var out = run(chart.data, options);
      if (/ (?:d|x|y|x1|x2|y1|y2|cx|cy|width|height|points)="[^"]*(?:NaN|Infinity|undefined)/.test(out)) throw new Error("Part of it is not a number.");
      return out;
    } catch (e) {
      return '<p class="broken" role="alert">This picture could not be drawn. ' + esc(e.message) + "</p>";
    }
  };

  /* ------------------------------------------------------------ browser only */
  FYR.mount = function (doc) {
    var report = JSON.parse(doc.getElementById("report-data").textContent), spots = [].slice.call(doc.querySelectorAll("[data-chart]"));
    FYR.setCurrency(report.currency);
    function paint(el) {
      var width = Math.max(260, Math.floor(el.clientWidth));
      if (el._width === width) return;
      el._width = width;
      el.innerHTML = FYR.draw(report.charts[el.getAttribute("data-chart")], { width: width, dark: !!el.closest(".band") });
    }
    spots.forEach(paint);
    if (root.ResizeObserver) {
      var ro = new root.ResizeObserver(function (list) { list.forEach(function (x) { paint(x.target); }); });
      spots.forEach(function (el) { ro.observe(el); });
    }
    var bubble = doc.createElement("div");
    bubble.className = "tip"; bubble.setAttribute("role", "status"); bubble.hidden = true;
    doc.body.appendChild(bubble);
    function hide() { bubble.hidden = true; }
    function show(e) {
      var el = e.target.closest && e.target.closest("[data-tip]");
      if (!el) return hide();
      bubble.textContent = el.getAttribute("data-tip"); bubble.hidden = false;
      var r = el.getBoundingClientRect(), px = e.type === "focusin" ? r.left + r.width / 2 : e.clientX, py = e.type === "focusin" ? r.top : e.clientY;
      var b = bubble.getBoundingClientRect(), wide = doc.documentElement.clientWidth;
      bubble.style.left = Math.max(6, Math.min(wide - b.width - 6, px - b.width / 2)) + "px";
      bubble.style.top = (py - b.height - 14 < 4 ? py + 20 : py - b.height - 14) + "px";
    }
    doc.addEventListener("pointermove", show); doc.addEventListener("pointerdown", show); doc.addEventListener("focusin", show);
    doc.addEventListener("focusout", hide); root.addEventListener("scroll", hide, { passive: true });
    doc.addEventListener("keydown", function (e) { if (e.key === "Escape") hide(); });
    root.addEventListener("beforeprint", hide);   /* tables print only if the reader opened them */
  };

  if (typeof module !== "undefined" && module.exports) module.exports = FYR;
  else { root.FYR = FYR; FYR.mount(root.document); }
})(typeof window !== "undefined" ? window : this);
