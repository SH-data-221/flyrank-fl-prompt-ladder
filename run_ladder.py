"""Runs the prompt ladder: baseline + 5 versions, one layer each, against Gemini. Saves every output."""
import json, sys, time
from pathlib import Path
from dotenv import dotenv_values
from openai import OpenAI

env = dotenv_values(sys.argv[1])
out = Path(sys.argv[2])
client = OpenAI(api_key=env["LLM_API_KEY"], base_url="https://generativelanguage.googleapis.com/v1beta/openai/")

GOAL = ("I need a backend endpoint that receives submissions from a newsletter signup form that is embedded on other "
        "people's websites, and stores them.")
CONTEXT = ("Context: Python 3.12, FastAPI, SQLite via the standard sqlite3 module (no ORM). The form posts JSON "
           "{\"widget_id\": str, \"fields\": {\"email\": str, \"name\": str (optional)}} from a different origin "
           "(e.g. https://acme-books.example) than the API. Each widget belongs to one customer (tenant) and has a list "
           "of allowed origins stored in a widgets table.")
FORMAT = ("Output format: (1) a 3-line summary of the design, (2) ONE complete runnable file `main.py`, "
          "(3) the exact curl command to test it. No other prose.")
CONSTRAINTS = ("Constraints: reject bodies over 16 KB with 413; reject malformed JSON and invalid email with 400 and a "
               "JSON error body (never a 500 or an HTML page); answer CORS preflight only for the widget's allowed "
               "origins; rate-limit to 5 submissions per IP per 10 seconds with 429 + Retry-After; never store the raw IP.")
VERIFY = ("Verification: after the code, write pytest tests using FastAPI's TestClient that prove each constraint "
          "(one test per constraint), and list any constraint you could not satisfy and why. Do not claim something "
          "works unless a test checks it.")
AUDIENCE = ("Audience: the reader is a junior backend intern who knows Python but has never handled cross-origin "
            "requests; add a short comment above each non-obvious line explaining why it is there.")

versions = [
    ("baseline", "none (the lazy prompt)", "Write backend code for a form."),
    ("v1", "clearer goal", f"Write backend code. {GOAL}"),
    ("v2", "real context", f"Write backend code. {GOAL}\n\n{CONTEXT}"),
    ("v3", "output format", f"Write backend code. {GOAL}\n\n{CONTEXT}\n\n{FORMAT}"),
    ("v4", "constraints", f"Write backend code. {GOAL}\n\n{CONTEXT}\n\n{CONSTRAINTS}\n\n{FORMAT}"),
    ("v5", "verification requirements", f"Write backend code. {GOAL}\n\n{CONTEXT}\n\n{CONSTRAINTS}\n\n{FORMAT}\n\n{VERIFY}"),
    ("v6-extra", "audience (tested, NOT kept)", f"Write backend code. {GOAL}\n\n{CONTEXT}\n\n{CONSTRAINTS}\n\n{FORMAT}\n\n{VERIFY}\n\n{AUDIENCE}"),
]
results = []
for name, layer, prompt in versions:
    for attempt in range(4):
        try:
            t = time.time()
            r = client.chat.completions.create(model="gemini-flash-lite-latest", messages=[{"role": "user", "content": prompt}], temperature=0)
            break
        except Exception as e:
            print(name, "retry", type(e).__name__, str(e)[:120]); time.sleep(5 * (attempt + 1))
    text = r.choices[0].message.content
    (out / f"{name}.md").write_text(text, encoding="utf-8")
    results.append({"name": name, "layer": layer, "prompt": prompt, "seconds": round(time.time() - t, 1),
                    "chars": len(text), "out_tokens": r.usage.completion_tokens})
    print(name, layer, len(text), "chars", r.usage.completion_tokens, "tokens")
(out / "runs.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
