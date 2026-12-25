#!/usr/bin/env python3
"""Two boxes, one moved and turned: the page must hold both, at the right size and place."""
import base64, gzip, json, os, re, struct, subprocess, sys, tempfile
import numpy as np
here = os.path.dirname(os.path.abspath(__file__)); t = tempfile.mkdtemp()
v = np.array([[x, y, z] for x in (0, .01) for y in (0, .02) for z in (0, .03)], "<f4"); i = np.array([0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3], "<u2")
blob = v.tobytes() + i.tobytes()
j = dict(asset=dict(version="2.0"), scene=0, scenes=[dict(nodes=[0])], nodes=[dict(name="root", children=[1, 2]), dict(name="A", mesh=0), dict(name="B", mesh=0, translation=[.1, 0, 0], rotation=[0, 0, .5 ** .5, .5 ** .5])],
         meshes=[dict(primitives=[dict(attributes=dict(POSITION=0), indices=1)])], buffers=[dict(byteLength=len(blob))], bufferViews=[dict(buffer=0, byteLength=v.nbytes), dict(buffer=0, byteOffset=v.nbytes, byteLength=i.nbytes)],
         accessors=[dict(bufferView=0, componentType=5126, count=8, type="VEC3"), dict(bufferView=1, componentType=5123, count=36, type="SCALAR")])
js = json.dumps(j).encode(); js += b" " * (-len(js) % 4)
open(t + "/m.glb", "wb").write(b"glTF" + struct.pack("<II", 2, 28 + len(js) + len(blob)) + struct.pack("<I", len(js)) + b"JSON" + js + struct.pack("<I", len(blob)) + b"BIN\0" + blob)
subprocess.run([sys.executable, here + "/view3d.py", t + "/m.glb", t + "/m.html", "--title", "a <b>"], check=True, stdout=subprocess.DEVNULL)
s = open(t + "/m.html").read(); d = json.loads(re.search(r"const D = (\{.*?\}), B = D\.board", s)[1]); raw = gzip.decompress(base64.b64decode(re.search(r'id="geo" type="text/plain">([^<]+)', s)[1]))
p = np.frombuffer(raw, "<i2", d["nv"] * 3).reshape(-1, 3) * d["q"]
size = {q["id"]: np.concatenate([p[a:a + n] for _, a, n, _, _ in q["prims"]]) for q in d["parts"]}
assert set(size) == {"A", "B"}, size.keys()
assert np.allclose(np.ptp(size["A"], 0), [10, 30, 20], atol=.02), np.ptp(size["A"], 0)      # model is y-up, the page z-up
assert np.allclose(np.ptp(size["B"], 0), [20, 30, 10], atol=.02), np.ptp(size["B"], 0)      # turned a quarter about its length
assert abs(size["B"][:, 0].max() - size["A"][:, 0].min() - 100) < .02 and abs(p[:, 2].min()) < .02
assert "<title>a &lt;b&gt;</title>" in s and "@@" not in s and not re.search(r'(?:src|href)="https?:', s)
assert '<div class="grp" id="gPrint">' in s and s.count('addEventListener("beforeprint"') == 3             # printing works in all three views
sys.path.insert(0, here); import view3d
b = '''(kicad_pcb
\t(net 0 "")
\t(net 1 "A{slash}B")
\t(footprint "x"
\t\t(layer "F.Cu")
\t\t(at 110 100 90)
\t\t(property "Reference" "R1")
\t\t(pad "1" smd rect
\t\t\t(at 2 0 90)
\t\t\t(size 1 3)
\t\t\t(layers "F.Cu" "F.Mask")
\t\t\t(net 1 "A{slash}B")
\t\t\t(pinfunction "K")
\t\t)
\t\t(pad "" np_thru_hole circle
\t\t\t(at 0 0)
\t\t\t(size 1 1)
\t\t\t(layers "*.Cu")
\t\t)
\t)
\t(segment
\t\t(start 100 100)
\t\t(end 103 104)
\t\t(width 0.2)
\t\t(layer "B.Cu")
\t\t(net 1)
\t)
\t(via
\t\t(at 103 104)
\t\t(size 0.6)
\t\t(drill 0.3)
\t\t(layers "F.Cu" "B.Cu")
\t\t(net "A{slash}B")
\t)
)'''
c = view3d.copper(b, [("F.Cu", ""), ("B.Cu", "")], 100, 100)
assert c["segs"] == [[0, 1, .2, 0, 0, 3, -4]] and c["vias"] == [[0, 3, -4, .6]] and len(c["nets"]) == 1, c     # y up
assert len(c["pads"]) == 1 and c["pads"][0][:8] == ["R1", "1", "K", 0, 10, 2, 1, 3] and c["pads"][0][10] == 1, c["pads"]   # a quarter turn moves the pad up; the unplated hole is no pad
print("ok")
