"""Stands in for the model service in browser tests. It knows three ideas in a few languages, nothing more."""
import json, re, struct, threading, time, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
IDEAS = [("feshe", "terminat", "end the lease", "kündig"), ("fiyat", "price", "preis"), ("izin", "holiday", "urlaub")]
class Handler(BaseHTTPRequestHandler):
    def answer(self, body, kind):
        self.send_response(200); self.send_header("content-type", kind); self.send_header("content-length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self): self.answer(json.dumps({"model": "bge-m3", "id": 3, "ready": True}).encode(), "application/json")
    def do_POST(self):
        out = b""
        for text in json.loads(self.rfile.read(int(self.headers["content-length"])))["texts"]:
            hits = [1.0 if any(w in text.lower() for w in idea) else 0.01 for idea in IDEAS]
            v = [0.42, 0.0, 0.0, 0.9] if "garden" in text.lower() else hits + [0.0]; v += [0.0] * 1020
            if max(v) <= 0.01: v[4 + zlib.crc32(text.encode()) % 300] = 1.0
            size = sum(x * x for x in v) ** 0.5
            out += struct.pack("<1024f", *(x / size for x in v))
        self.answer(out, "application/octet-stream")
    def log_message(self, *a): pass


class Writer(BaseHTTPRequestHandler):
    """Stands in for llama.cpp: copies the last sentence of the first passage and adds one that no passage contains."""
    def do_GET(self): self.send_response(200); self.send_header("content-length", "0"); self.end_headers()
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"]))); asked = body["messages"][-1]["content"]
        if "response_format" in body:
            wanted = body["response_format"]["json_schema"]["schema"]["properties"]
            if "answer" in wanted: last = re.findall(r"[^.\n]+\.", asked)[-1].strip(); out = {"question": f"What is known about this: {' '.join(last.split()[:3])}?", "answer": last}
            elif "answered" in wanted: out = {"answered": False}
            elif "missing" in wanted: out = {"missing": False}
            elif "grade" in wanted: want, given = re.findall(r">\n(.*?)\n</", asked, re.S); out = {"grade": "correct" if want.strip() in given else "wrong"}
            elif "title" in wanted: out = {"title": "Report on the lease", "questions": ["What does termination need?", "What is said about the garden, unanswerable?"]}
            elif "questions" in wanted: out = {"questions": ["Which price applies and when does the termination notice begin?"]}
            elif "question" in wanted: out = {"question": asked.split("Follow-up question: ")[1] if "Follow-up" in asked else asked.split("Question: ")[1] + " in other words" if "Question: " in asked else "Who owns the garden shed, unanswerable?"}
            else: passage, claim = asked.split("</passage>\n\nClaim: "); out = {"verdict": "supported" if (claim.split("? ", 1)[1] if claim.startswith("What is known about this") else claim).strip() in passage else "unsupported"}
            data = json.dumps({"choices": [{"message": {"content": json.dumps(out)}}], "usage": {"prompt_tokens": 9, "completion_tokens": 3}}).encode()
            self.send_response(200); self.send_header("content-length", str(len(data))); self.end_headers(); self.wfile.write(data); return
        if asked.startswith("Findings:"):
            first = re.search(r"^\[1\] (.*)$", asked, re.M)[1]; return self.say(f"{first} [1]", 0.005)
        question = asked.split("Question: ")[1]; passage = re.search(r">\n(.*?)\n</passage>", asked, re.S)[1]; last = re.findall(r"[^.\n]+\.", passage)[-1].strip()
        text = "NOT_FOUND" if "unanswerable" in question else f"{last} [1] 99 € [1]"; slow = "slowly" in asked.split("</passage>")[-1]
        if "Topic of the report" in asked and text != "NOT_FOUND": text = f"{last} [1] " + text
        if slow: text = (last + " [1] ") * 30
        self.say(text, 0.05 if slow else 0.005)
    def say(self, text, wait):
        self.send_response(200); self.send_header("content-type", "text/event-stream"); self.end_headers()
        try:
            for i in range(0, len(text), 6):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": text[i:i + 6]}}]}).encode() + b"\n\n"); self.wfile.flush(); time.sleep(wait)
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError: pass
    def log_message(self, *a): pass
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 8120), Writer).serve_forever, daemon=True).start()
ThreadingHTTPServer(("127.0.0.1", 8110), Handler).serve_forever()
