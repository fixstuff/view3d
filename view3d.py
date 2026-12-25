#!/usr/bin/env python3
"""One self-contained HTML file to look at a 3D model: rotate, zoom, hide parts, see-through, IPB, measure.

  view3d.py MODEL.glb  OUT.html [options]     any model; each named node is a part
  view3d.py BOARD.kicad_pcb OUT.html [options]     a KiCad board: parts in 3D, every layer as a sharp picture

  --title T   --sub T        heading and the line under it
  --config F.json            {"facts": [[name, value]...], "notes": [...], "builds": [{"name", "hide": [ref...]}...],
                              "parts": {id: {"name","group","value","desc"}}, "up": "y"|"z", "scale": mm per model unit}
  --schematic F.kicad_sch    put the schematic in the page too (default for a board: the one beside it; "none" for none)
  --px N                     pixels per mm in the layer pictures (default 52)
Needs numpy and Pillow; boards also need kicad-cli and pdftoppm. Nothing is fetched, now or when the page is opened."""
import argparse, atexit, base64, collections, concurrent.futures as cf, gzip, html, io, json, math, os, re, struct, subprocess as sp, sys, tempfile
import numpy as np
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import schematic

def read_glb(path):
    b = open(path, "rb").read()
    if b[:4] != b"glTF": sys.exit(f"{path}: not a .glb file")
    n = struct.unpack("<I", b[12:16])[0]; return json.loads(b[20:20 + n]), b[28 + n:]

def matrix(n):
    if "matrix" in n: return np.array(n["matrix"], float).reshape(4, 4).T
    x, y, z, w = n.get("rotation", (0, 0, 0, 1)); m = np.eye(4)
    m[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    m[:3, :3] = m[:3, :3] @ np.diag(n.get("scale", (1, 1, 1))); m[:3, 3] = n.get("translation", (0, 0, 0)); return m

def parts_of(path, up="y", scale=1000):
    """-> [(name, {material: (points mm z-up, normals, triangles)})], materials"""
    j, blob = read_glb(path); D = {5126: "<f4", 5123: "<u2", 5125: "<u4", 5121: "u1", 5122: "<i2", 5120: "i1"}; K = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
    def acc(i):
        a = j["accessors"][i]; v = j["bufferViews"][a["bufferView"]]; t = np.dtype(D[a["componentType"]]); k = K[a["type"]]; o = v.get("byteOffset", 0) + a.get("byteOffset", 0); st = v.get("byteStride") or t.itemsize * k
        r = np.ndarray((a["count"], k), t, blob, o, (st, t.itemsize)); return np.array(r[:, 0] if k == 1 else r)
    S = np.eye(4) * scale; S[3, 3] = 1
    if up == "y": S = S @ np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1.]])
    out = collections.OrderedDict(); seen = collections.Counter()
    def walk(i, m, part):
        n = j["nodes"][i]; m = m @ matrix(n); nm = n.get("name", "")
        if part is None and nm and not nm.startswith("=>") and (len(n.get("children", [])) < 2 or "mesh" in n or not any(j["nodes"][c].get("name") for c in n["children"])):
            seen[nm] += 1; part = nm if seen[nm] == 1 else f"{nm} ({seen[nm]})"
        if "mesh" in n:
            key = part or j["meshes"][n["mesh"]].get("name") or f"part {i}"; q = out.setdefault(key, {})
            for p in j["meshes"][n["mesh"]]["primitives"]:
                if p.get("mode", 4) != 4: continue
                v = acc(p["attributes"]["POSITION"]).astype(float); t = (acc(p["indices"]) if "indices" in p else np.arange(len(v))).astype(np.int64).reshape(-1, 3)
                w = v @ m[:3, :3].T + m[:3, 3]
                if np.linalg.det(m[:3, :3]) < 0: t = t[:, ::-1]
                if "NORMAL" in p["attributes"]: nn = acc(p["attributes"]["NORMAL"]).astype(float) @ np.linalg.inv(m[:3, :3])
                else:
                    w = w[t].reshape(-1, 3); t = np.arange(len(w)).reshape(-1, 3); e = np.cross(w[1::3] - w[::3], w[2::3] - w[::3]); nn = np.repeat(e, 3, 0)
                nn = nn / np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-12); q.setdefault(p.get("material", -1), []).append((w, nn, t))
        for c in n.get("children", []): walk(c, m, part)
    for r in j["scenes"][j.get("scene", 0)]["nodes"]: walk(r, S, None)
    mats = []
    for m in j.get("materials", []):
        p = m.get("pbrMetallicRoughness", {}); mats.append([round(c, 4) for c in p.get("baseColorFactor", (.6, .6, .6, 1))])
    mats.append([.5, .5, .5, 1]); res = []
    for k, q in out.items():
        g = {}
        for mi, L in q.items():
            o = 0; T = []
            for w, _, t in L: T.append(t + o); o += len(w)
            g[mi % len(mats)] = (np.concatenate([l[0] for l in L]), np.concatenate([l[1] for l in L]), np.concatenate(T))
        if g: res.append((k, g))
    return res, mats

# ---------------------------------------------------------------- KiCad board
def blocks(s, kind, ind=1):
    t = "\t" * ind; return re.findall(r"\n%s\(%s\b[\s\S]*?\n%s\)" % (t, kind, t), s)
num = r"([-\d.]+)"
def arc(a, m, b, n=24):
    (x1, y1), (x2, y2), (x3, y3) = a, m, b; d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-9: return [a, b]
    s = [x * x + y * y for x, y in (a, m, b)]; cx = (s[0] * (y2 - y3) + s[1] * (y3 - y1) + s[2] * (y1 - y2)) / d; cy = (s[0] * (x3 - x2) + s[1] * (x1 - x3) + s[2] * (x2 - x1)) / d
    r = math.hypot(x1 - cx, y1 - cy); A, M, B = (math.atan2(y - cy, x - cx) for x, y in (a, m, b)); w = (B - A) % (2 * math.pi)
    if (M - A) % (2 * math.pi) > w: w -= 2 * math.pi
    return [(cx + r * math.cos(A + w * k / n), cy + r * math.sin(A + w * k / n)) for k in range(n + 1)]
def outline(s):
    segs, loops = [], []
    for kind in ("gr_line", "gr_arc", "gr_rect", "gr_circle", "gr_poly"):
        for b in blocks(s, kind):
            if '"Edge.Cuts"' not in b: continue
            p = {k: (float(x), float(y)) for k, x, y in re.findall(r"\((start|mid|end|center) %s %s\)" % (num, num), b)}
            if kind == "gr_line": segs.append([p["start"], p["end"]])
            elif kind == "gr_arc": segs.append(arc(p["start"], p["mid"], p["end"]))
            elif kind == "gr_rect": (a, c), (d, e) = p["start"], p["end"]; loops.append([(a, c), (d, c), (d, e), (a, e)])
            elif kind == "gr_poly": loops.append([(float(x), float(y)) for x, y in re.findall(r"\(xy %s %s\)" % (num, num), b)])
            else: r = math.dist(p["center"], p["end"]); loops.append([(p["center"][0] + r * math.cos(k * math.pi / 32), p["center"][1] + r * math.sin(k * math.pi / 32)) for k in range(64)])
    near = lambda a, b: math.dist(a, b) < .02
    while segs:
        c = segs.pop(0); go = True
        while go and not near(c[0], c[-1]):
            go = False
            for i, g in enumerate(segs):
                if near(g[0], c[-1]) or near(g[-1], c[-1]): g = segs.pop(i); c += (g if near(g[0], c[-1]) else g[::-1])[1:]; go = True; break
        loops.append(c[:-1] if near(c[0], c[-1]) else c)
    area = lambda l: abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(l, l[1:] + l[:1]))) / 2
    loops.sort(key=area, reverse=True); return loops
def copper(s, names, cx, cy):
    """what is joined to what: nets, tracks, vias, pads and pours, in mm, centred on the board, y up"""
    tab = {k: v for k, v in re.findall(r'\n\t\(net (\d+) "((?:[^"\\]|\\.)*)"\)', s)}; ids = {}; lay = {n: i for i, (n, *_) in enumerate(names)}
    def net(b):
        m = re.search(r'\n\t+\(net (?:(\d+)(?: "((?:[^"\\]|\\.)*)")?|"((?:[^"\\]|\\.)*)")\)', b); n = m and (m[3] if m[3] is not None else m[2] if m[2] is not None else tab.get(m[1], ""))
        return ids.setdefault(html.unescape(n), len(ids)) if n else -1
    pt = lambda x, y: [round(float(x) - cx, 3), round(cy - float(y), 3)]; segs = []; vias = []; pads = []; pours = {}
    for kind in ("segment", "arc"):
        for b in blocks(s, kind):
            p = {k: (float(x), float(y)) for k, x, y in re.findall(r"\((start|mid|end) %s %s\)" % (num, num), b)}; l = re.search(r'\(layer "([^"]+)"', b)[1]; w = float(re.search(r"\(width %s" % num, b)[1])
            if l in lay: segs.append([net(b), lay[l], w] + [v for q in ([p["start"], p["end"]] if kind == "segment" else arc(p["start"], p["mid"], p["end"], 10)) for v in pt(*q)])
    for b in blocks(s, "via"):
        a = re.search(r"\(at %s %s\)" % (num, num), b); d = re.search(r"\(size %s" % num, b); vias.append([net(b), *pt(a[1], a[2]), float(d[1]) if d else .6])
    for f in re.split(r"\n\t\(footprint ", s)[1:]:
        f = f.split("\n\t)")[0]; X, Y, A = spot(f); ref = html.unescape((re.search(r'\(property "Reference" "((?:[^"\\]|\\.)*)"', f) or [0, ""])[1])
        for n, shape, b in re.findall(r'\n\t\t\(pad "([^"]*)" (?:smd|thru_hole|connect) (\w+)([\s\S]*?)\n\t\t\)', f):
            a = re.search(r"\(at %s %s(?: %s)?\)" % (num, num, num), b); z = re.search(r"\(size %s %s\)" % (num, num), b); on = re.search(r"\(layers ([^)]*)\)", b)[1]; u, v = float(a[1]), float(a[2])
            mask = sum(1 << i for k, i in lay.items() if f'"{k}"' in on or "*.Cu" in on or "F&B.Cu" in on and k in ("F.Cu", "B.Cu")); fn = re.search(r'\(pinfunction "((?:[^"\\]|\\.)*)"', b)
            if mask: pads.append([ref, n, html.unescape(fn[1]) if fn else "", net(b), *pt(X + u * math.cos(A) + v * math.sin(A), Y - u * math.sin(A) + v * math.cos(A)), float(z[1]), float(z[2]), round(math.radians(float(a[3] or 0)), 4), int(shape in ("circle", "oval")), mask])
    for b in blocks(s, "zone"):
        k = net(b)
        if k >= 0: pours[k] = sorted(set(pours.get(k, [])) | {lay[l] for l in re.findall(r'\(filled_polygon\s*\(layer "([^"]+)"', b) if l in lay})
    return dict(nets=list(ids), segs=segs, vias=vias, pads=pads, pours=pours)
def spot(f):                                                # where a footprint is; KiCad 9 | 10
    at = re.search(r"\n\t\t\(at %s %s(?: %s)?\)" % (num, num, num), f) or re.search(r"\n\t\t\(transform\s*\(translate %s %s\)(?:\s*\(rotate %s\))?" % (num, num, num), f)
    return float(at[1]), float(at[2]), math.radians(float(at[3] or 0))
def board(path, px, tmp):
    s = open(path).read(); L = outline(s)
    if not L: sys.exit("no board outline found")
    xs, ys = zip(*L[0]); x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    th = float((re.search(r"\(general[\s\S]*?\(thickness %s\)" % num, s) or [0, 1.6])[1]); holes, meta, vias = [], {}, []
    for f in re.split(r"\n\t\(footprint ", s)[1:]:
        f = f.split("\n\t)")[0]; g = lambda k: html.unescape((re.search(r'\(property "%s" "((?:[^"\\]|\\.)*)"' % k, f) or [0, ""])[1]); ref = g("Reference")
        X, Y, A = spot(f); sh = re.search(r'\(sheetname "/?([^"]*?)/?"\)', f)
        extra = {k: v for k, v in re.findall(r'\(property "([^"]+)" "((?:[^"\\]|\\.)+)"', f) if k not in ("Reference", "Value", "Footprint", "Datasheet", "Description") and not k.startswith("ki_")}
        meta[ref] = dict(value=g("Value"), desc=g("Description"), fp=f.split('"')[1].split(":")[-1], group=(sh and sh[1][:1].upper() + sh[1][1:]) or "Parts", side="bottom" if '(layer "B.Cu")' in f[:400] else "top", extra=extra)
        for p in re.findall(r'\n\t\t\(pad "[^"]*" (thru_hole|np_thru_hole)([\s\S]*?)\n\t\t\)', f):
            a = re.search(r"\(at %s %s(?: %s)?\)" % (num, num, num), p[1]); d = re.search(r"\(drill( oval)? %s(?: %s)?" % (num, num), p[1])
            if not d: continue
            u, v = float(a[1]), float(a[2]); w, h = float(d[2]), float(d[3] or d[2]); r = math.radians(float(a[3] or 0))
            hx, hy = X + u * math.cos(A) + v * math.sin(A), Y - u * math.sin(A) + v * math.cos(A)
            if w < .3: vias.append((hx, hy, w)); continue
            c, e = min(w, h) / 2, abs(w - h) / 2; t = (0 if w >= h else math.pi / 2)
            P = [(e * (1 if math.cos(q) >= 0 else -1) + c * math.cos(q), c * math.sin(q)) if e else (c * math.cos(q), c * math.sin(q)) for q in ((k + .5) * math.pi / 14 for k in range(28))]
            holes.append(([(hx + a_ * math.cos(r - t) + b_ * math.sin(r - t) - cx, cy - hy + a_ * math.sin(r - t) * 1 - b_ * math.cos(r - t)) for a_, b_ in P], p[0] == "thru_hole"))
    for b in blocks(s, "via"):
        a = re.search(r"\(at %s %s\)" % (num, num), b); vias.append((float(a[1]), float(a[2]), float(re.search(r"\(drill %s" % num, b)[1])))
    names = re.findall(r'\n\t\t\(\d+ "([^"]*\.Cu)" (\w+)(?: "([^"]+)")?', s); W, H = round((x1 - x0) * px), round((y1 - y0) * px)
    def pic(layer):                                         # plot on the full sheet, then cut out exactly the board
        f = f"{tmp}/{layer}"; r = sp.run(["kicad-cli", "pcb", "export", "pdf", "--layers", layer, "--mode-single", "--black-and-white", "--drill-shape-opt", "0", "-o", f + ".pdf", path], capture_output=True, text=True)
        if not os.path.exists(f + ".pdf"): sys.exit(f"kicad-cli could not plot {layer}: {r.stderr[-300:]}")
        sp.run(["pdftoppm", "-r", str(px * 25.4), "-gray", "-singlefile", "-x", str(round(x0 * px)), "-y", str(round(y0 * px)), "-W", str(W), "-H", str(H), f + ".pdf", f], check=True)
        return np.asarray(Image.open(f + ".pgm"))                # kept as bytes: a big board has ten of these at 60 million points
    ink = lambda v: 1 - v.astype(np.float32) / 255
    want = [n for n, *_ in names] + ["F.Mask", "B.Mask", "F.SilkS", "B.SilkS"]
    with cf.ThreadPoolExecutor(3) as ex: P = dict(zip(want, ex.map(pic, want)))
    from PIL import ImageDraw
    dots = Image.new("L", (W, H)); dr = ImageDraw.Draw(dots)
    for x, y, d in vias: u, v, r = (x - x0) * px, (y - y0) * px, d / 2 * px; dr.ellipse((u - r, v - r, u + r, v + r), fill=255)
    dots = np.asarray(dots); col = lambda h: np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32)
    def face(side):                                         # in strips, so the memory stays small
        out = np.empty((H, W, 3), np.uint8)
        for a in range(0, H, 256):
            cu, mk, sk = (ink(P[f"{side}.{k}"][a:a + 256])[..., None] for k in ("Cu", "Mask", "SilkS")); im = col("0d4a2d") * (1 - cu) + col("1a7146") * cu
            im = im * (1 - mk) + (col("b7a56d") * (1 - cu) + col("dcb65c") * cu) * mk; im = im * (1 - .45 * (dots[a:a + 256].astype(np.float32) / 255)[..., None]); im = im * (1 - sk * (1 - mk)) + col("f3f3ee") * sk * (1 - mk)
            out[a:a + 256] = im.clip(0, 255).astype(np.uint8)
        return out
    def enc(im, q=82):
        f = io.BytesIO(); Image.fromarray(im).save(f, "WEBP", quality=q, method=5); return "data:image/webp;base64," + base64.b64encode(f.getvalue()).decode()
    def mask(im):
        f = io.BytesIO(); Image.fromarray(((ink(np.arange(256)) * 7 + .5).astype(np.uint8) * 36)[im]).quantize(8).save(f, "PNG", optimize=True); return "data:image/png;base64," + base64.b64encode(f.getvalue()).decode()
    with cf.ThreadPoolExecutor(5) as ex: im = list(ex.map(lambda f: f(), [lambda: enc(face("F")), lambda: enc(face("B"))] + [lambda n=n: mask(P[n]) for n, *_ in names] + [lambda n=n: mask(P[n]) for n in ("F.SilkS", "B.SilkS")]))
    flip = lambda l: [(round(x - cx, 4), round(cy - y, 4)) for x, y in l]
    return dict(outline=flip(L[0]), cuts=[flip(l) for l in L[1:]], holes=[dict(p=[(round(a, 4), round(b, 4)) for a, b in p], plated=q) for p, q in holes], w=x1 - x0, h=y1 - y0, t=th, top=im[0], bottom=im[1], silk=im[-2:], **copper(s, names, cx, cy),
                layers=[dict(name=n, label=(u or n) + (" (plane)" if k == "power" else ""), img=im[2 + i]) for i, (n, k, u) in enumerate(names)]), meta, (cx, cy)

def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for q in ("model", "out"): a.add_argument(q)
    for q in ("--title", "--sub", "--config", "--schematic"): a.add_argument(q)
    a.add_argument("--px", type=float, default=52); o = a.parse_args(); C = json.load(open(o.config)) if o.config else {}
    tmp = tempfile.mkdtemp(prefix="view3d-"); atexit.register(sp.run, ["find", tmp, "-delete"]); B = None; meta = {}
    if o.model.endswith(".kicad_pcb"):
        g = tmp + "/parts.glb"
        with cf.ThreadPoolExecutor(2) as ex:
            f = ex.submit(board, o.model, o.px, tmp); r = sp.run(["kicad-cli", "pcb", "export", "glb", "-f", "--no-board-body", "--subst-models", "-o", g, o.model], capture_output=True, text=True); B, meta, (cx, cy) = f.result()
        if not os.path.exists(g): sys.exit("kicad-cli could not export the parts: " + r.stderr[-400:])
        for l in sorted(set(re.findall(r"(?:Could not add 3D model|File not found)[^\n]*", r.stdout + r.stderr))): print("no 3D model:", l)
        P, mats = parts_of(g); off = np.array([cx, -cy, 0])
        top = [m for k, d in P for w, _, _ in d.values() for m in [w[:, 2].min()] if meta.get(k, {}).get("side") == "top" and not re.match("J|P|X", k)]
        off[2] = float(np.median(top)) if top else B["t"]                                      # z = 0 is the top of the board
        lost = [r for r in meta if r not in dict(P) and not re.match("FID|H|TP|MH", r)]; print("parts shown:", len(P), " without a 3D model:", ", ".join(lost) or "none")
    else:
        P, mats = parts_of(o.model, C.get("up", "y"), C.get("scale", 1000)); lo = np.min([w.min(0) for _, d in P for w, _, _ in d.values()], 0); hi = np.max([w.max(0) for _, d in P for w, _, _ in d.values()], 0); off = (lo + hi) / 2; off[2] = lo[2]
    for k, v in C.get("parts", {}).items(): meta.setdefault(k, {}).update(v)
    ext = max(float(np.abs(w - off).max()) for _, d in P for w, _, _ in d.values()); q = ext / 32000; bufs = [[], [], []]; nv = ni = 0; plist = []
    for name, d in P:
        pr = []
        for m, (w, n, t) in d.items():
            bufs[0].append(np.round((w - off) / q).astype("<i2")); bufs[1].append(np.round(n * 127).astype("i1")); bufs[2].append(t.astype("<u4")); pr.append([m, nv, len(w), ni, t.size]); nv += len(w); ni += t.size
        e = meta.get(name, {}); plist.append(dict(id=name, name=e.get("name", name), group=e.get("group", "Parts"), value=e.get("value", ""), desc=e.get("desc", ""), fp=e.get("fp", ""), side=e.get("side", ""), extra=e.get("extra", {}), prims=pr))
    raw = b"".join(np.concatenate(b).tobytes() for b in bufs); geo = base64.b64encode(gzip.compress(raw, 9, mtime=0)).decode()
    sch = o.schematic or (os.path.splitext(o.model)[0] + ".kicad_sch" if B else ""); S = schematic.sheets(sch, tmp) if o.schematic not in ("", "none", None) or os.path.exists(sch) and o.schematic != "none" else []
    if S: print("schematic:", len(S), "sheets"); lone = {r for s in S for r, _ in s["parts"]} ^ {p["id"] for p in plist}; print("  only on the schematic or only in the model:", ", ".join(sorted(lone)) or "none")
    drawn = base64.b64encode(gzip.compress(json.dumps([s.pop("svg") for s in S]).encode(), 9, mtime=0)).decode() if S else ""
    facts = C.get("facts", []) + ([["Size", f"{B['w']:.1f} × {B['h']:.1f} × {B['t']:.1f} mm"], ["Copper layers", str(len(B["layers"]))]] if B else []) + [["Parts shown", str(len(P))]]
    title = o.title or os.path.splitext(os.path.basename(o.model))[0]
    data = dict(q=q, nv=nv, ni=ni, mats=mats, parts=plist, board=B, facts=facts, notes=C.get("notes", []), builds=C.get("builds", []), sheets=S)
    three = open(HERE + "/vendor/three.module.js").read(); i = three.rindex("export {"); names = three[i + 8:three.rindex("}")]
    orbit = open(HERE + "/vendor/OrbitControls.js").read(); m = re.match(r"import \{([^}]*)\} from 'three';", orbit); orbit = orbit[m.end():].replace("export { OrbitControls };", "return OrbitControls;")
    lib = three[:i] + "\nconst THREE = {" + names + "};\nconst OrbitControls = (() => { const {" + m[1] + "} = THREE;\n" + orbit + "\n})();\n"
    js = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = open(HERE + "/template.html").read()
    for k, v in (("@@TITLE@@", html.escape(title)), ("@@SUB@@", html.escape(o.sub or "")), ("/*@@LIB@@*/", lib.replace("</script", "<\\/script")), ("/*@@DATA@@*/null", js(data)), ("@@GEO@@", geo), ("@@SCH@@", drawn)):
        assert k in page, k; page = page.replace(k, v)
    open(o.out, "w").write(page); print(f"{o.out}: {len(page) / 1e6:.1f} MB, {ni // 3} triangles")
if __name__ == "__main__": main()
