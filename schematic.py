"""The sheets of a KiCad schematic as pictures, with where each part is on them."""
import glob, math, os, re, subprocess as sp

def sexpr(text):
    out = st = [[]]
    for quoted, bracket, word in re.findall(r'"((?:[^"\\]|\\.)*)"|([()])|([^\s()"]+)', text):
        if bracket == "(": st.append([])
        elif bracket: x = st.pop(); st[-1].append(x)
        else: st[-1].append(word or re.sub(r"\\(.)", r"\1", quoted))
    return out[0][0]

def all_(n, k): return [c for c in n if isinstance(c, list) and c and c[0] == k]
def get(n, k, i=1, d=None): return next((c[i] for c in all_(n, k) if len(c) > i), d)
def prop(n, *names): return next((p[2] for p in all_(n, "property") if p[1] in names), "")
def plain(s): return re.sub(r"[^\w]+", "_", s)
def nums(n, k): return [float(v) for c in all_(n, k)[:1] for v in c[1:] if isinstance(v, str)]

def extent(lib, name, unit):
    """box of one unit of a library symbol, y up"""
    pts = []
    for s in all_(lib.get(name, []), "symbol"):
        if s[1].rsplit("_", 2)[-2] not in ("0", unit): continue
        for g in s[2:]:
            if not isinstance(g, list): continue
            if g[0] == "circle": (x, y), r = nums(g, "center"), nums(g, "radius")[0]; pts += [(x - r, y - r), (x + r, y + r)]
            for k in ("start", "mid", "end"): pts += [tuple(nums(g, k)[:2])] if nums(g, k) else []
            if g[0] == "pin": pts.append(tuple(nums(g, "at")[:2]))
            for c in all_(g, "pts"): pts += [(float(p[1]), float(p[2])) for p in all_(c, "xy")]
    return pts or [(-1, -1), (1, 1)]

def place(pts, at, mirror):
    a = math.radians(at[2] if len(at) > 2 else 0); c, s = math.cos(a), math.sin(a); out = []
    for x, y in pts:
        y = -y; x, y = x * c + y * s, y * c - x * s
        if mirror == "x": y = -y
        if mirror == "y": x = -x
        out.append((x + at[0], y + at[1]))
    X, Y = zip(*out); return [round(v, 2) for v in (min(X), min(Y), max(X), max(Y))]

def sheets(root, tmp):
    """-> [{name, path, w, h, svg, parts: [[ref, [x0, y0, x1, y1]]], links: [[sheet index, box]]}] in page order"""
    files = {}; found = []
    def load(f):
        if f not in files: files[f] = sexpr(open(f, encoding="utf-8").read())
        return files[f]
    top = load(root); project = os.path.splitext(os.path.basename(root))[0]
    def here(n, path, key, d):                                       # what an instance is called on this very sheet
        ps = [p for i in all_(n, "instances") for pr in all_(i, "project") for p in all_(pr, "path") if p[1] == path]
        return get(ps[0], key, 1, d) if ps else d
    def walk(f, path, name, page, chain, way):
        doc = load(f); lib = {s[1]: s for l in all_(doc, "lib_symbols") for s in all_(l, "symbol")}; parts = []; links = []
        for s in all_(doc, "symbol"):
            ref = here(s, path, "reference", prop(s, "Reference")); unit = here(s, path, "unit", get(s, "unit", 1, "1")); name_ = get(s, "lib_name") or get(s, "lib_id")
            if not ref.startswith("#"): parts.append([ref, place(extent(lib, name_, unit), nums(s, "at"), get(s, "mirror"))])
        found.append(dict(name=name, path=path, page=page, parts=parts, links=links, way=way))
        for s in all_(doc, "sheet"):
            x, y = nums(s, "at")[:2]; w, h = nums(s, "size"); sub = path + "/" + get(s, "uuid"); g = os.path.join(os.path.dirname(f), prop(s, "Sheetfile", "Sheet file"))
            if g in chain or not os.path.exists(g): print("schematic sheet left out:", g); continue
            links.append([sub, [x, y, x + w, y + h]]); walk(g, sub, prop(s, "Sheetname", "Sheet name"), here(s, path, "page", "?"), chain + [g], way + [prop(s, "Sheetname", "Sheet name")])
    walk(root, "/" + get(top, "uuid"), "Overview", next((get(p, "page", 1, "1") for i in all_(top, "sheet_instances") for p in all_(i, "path") if p[1] == "/"), "1"), [root], [])
    r = sp.run(["kicad-cli", "sch", "export", "svg", "-o", tmp + "/sheets", root], capture_output=True, text=True); have = {plain(os.path.basename(f)[:-4]): f for f in glob.glob(glob.escape(tmp) + "/sheets/*.svg")}
    for s in found:                                                  # one file a sheet, named after the way to it (--pages has no effect here in KiCad 10)
        f = have.get(plain("-".join([project] + s["way"])))
        if not f: print(f"schematic left out: kicad-cli did not draw {s['name']}", r.stderr[-300:]); return []
        t = open(f, encoding="utf-8").read(); s["w"], s["h"] = map(float, re.search(r'viewBox="0\.0* 0\.0* ([\d.]+) ([\d.]+)"', t).groups())
        t = t[t.index(">", t.index("<svg")) + 1:t.rindex("</svg>")]                            # only the drawing
        t = re.sub(r"<(title|desc|text)\b.*?</\1>|<!--.*?-->", "", t, flags=re.S); s["svg"] = re.sub(r"\s+", " ", re.sub(r"(\.\d*?)0+(?=\D)", lambda m: "" if m[1] == "." else m[1], t))
    found.sort(key=lambda s: [int(v) if v.isdigit() else v for v in re.split(r"(\d+)", s["page"])]); at = {s["path"]: i for i, s in enumerate(found)}
    for s in found: s["links"] = [[at[p], b] for p, b in s["links"]]
    if len(found) > 1 and not found[0]["parts"] and not found[0]["links"]: found[0]["name"] = "Sheet 1"
    return [{k: s[k] for k in ("name", "w", "h", "svg", "parts", "links")} for s in found]
