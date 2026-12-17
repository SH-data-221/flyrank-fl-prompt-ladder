import importlib, json, os, re, sys
d = sys.argv[1]; os.chdir(d); sys.path.insert(0, ".")
for f in os.listdir("."):
    if f.endswith(".db"): os.remove(f)
src = open("main.py", encoding="utf-8").read()
m = importlib.import_module("main")
from fastapi.testclient import TestClient
post = [r.path for r in m.app.routes if "POST" in getattr(r, "methods", set())]
wid = (re.findall(r"""['"](w(?:idget)?[_-]\w+)['"]""", src) or ["widget_123"])[0]
origin = (re.findall(r"https://acme[\w.-]*", src) or ["https://acme-books.example"])[0]
H = {"Origin": origin}
with TestClient(m.app) as c:
    p = post[0]
    def go(**kw):
        try: r = c.post(p, **kw); return r.status_code, r.text[:70].replace("\n", " ")
        except Exception as e: return "CRASH", type(e).__name__
    res = {"route": p, "widget": wid,
           "valid": go(json={"widget_id": wid, "fields": {"email": "a@b.co", "name": "A"}}, headers=H),
           "bad_email": go(json={"widget_id": wid, "fields": {"email": "nope"}}, headers=H),
           "malformed": go(content=b'{"widget_id":', headers={**H, "Content-Type": "application/json"}),
           "20KB": go(json={"widget_id": wid, "fields": {"email": "a@b.co", "name": "x" * 20000}}, headers=H),
           "evil_origin_preflight": c.options(p, headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}).headers.get("access-control-allow-origin"),
           "burst_codes": [go(json={"widget_id": wid, "fields": {"email": f"u{i}@b.co"}}, headers=H)[0] for i in range(8)]}
print(json.dumps(res))
