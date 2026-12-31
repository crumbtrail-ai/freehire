"""Local answers for the services this installation uses outside itself.

Job boards (Greenhouse's public API), mail (SES v2), AI (OpenAI-compatible chat, embeddings), payments
(Stripe), Telegram, Expo push and customers' webhooks. Everything is kept in memory; GET /_mails and
GET /_calls show what arrived. Not for production use.
"""
import base64, email, hashlib, hmac, json, os, random, re, ssl, threading, time, urllib.parse, urllib.request
from email import policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = os.environ.get("APP_URL", "http://app:8080")
WHSEC = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
MAILS, CALLS, SUBS, SESSIONS = [], [], {}, {}
LOCK = threading.Lock()

COMPANIES = {  # board: (company, about, cities)
    "northwindlabs": ("Northwind Labs", "Logistics software for small carriers.", ["Berlin, Germany", "Remote - Germany", "Munich, Germany"]),
    "tidewater": ("Tidewater Systems", "Payments for ports and marinas.", ["London, United Kingdom", "Remote - UK", "Bristol, United Kingdom"]),
    "maplecore": ("Maplecore", "Cloud cost control.", ["Toronto, ON, Canada", "Remote, Canada", "Montreal, QC, Canada"]),
    "sundial": ("Sundial Health", "Scheduling for clinics.", ["New York, NY, United States", "Remote - US", "Austin, TX, United States"]),
    "kumquat": ("Kumquat", "A shop builder.", ["Lisbon, Portugal", "Porto, Portugal", "Remote - Europe"]),
    "ferrotype": ("Ferrotype", "Image tools for newsrooms.", ["Amsterdam, Netherlands", "Remote - Netherlands"]),
    "graniteworks": ("Granite Works", "Construction planning.", ["Warsaw, Poland", "Krakow, Poland", "Remote - Poland"]),
    "lumenrail": ("Lumen Rail", "Train maintenance data.", ["Paris, France", "Lyon, France", "Remote - France"]),
    "papercrane": ("Papercrane", "Contracts and signatures.", ["Dublin, Ireland", "Remote - Ireland"]),
    "voltahouse": ("Volta House", "Home energy.", ["Madrid, Spain", "Barcelona, Spain", "Remote - Spain"]),
    "quillstack": ("Quillstack", "Documentation hosting.", ["San Francisco, CA, United States", "Seattle, WA, United States", "Remote - US"]),
    "harborline": ("Harborline", "Freight insurance.", ["Singapore", "Sydney, NSW, Australia", "Remote - APAC"]),
}
ROLES = [
    ("Backend Engineer", "Engineering", ["Go", "PostgreSQL", "Kubernetes", "Kafka", "gRPC"]),
    ("Frontend Engineer", "Engineering", ["TypeScript", "React", "CSS", "GraphQL"]),
    ("Data Engineer", "Data", ["Python", "Airflow", "Spark", "SQL", "dbt"]),
    ("Data Scientist", "Data", ["Python", "pandas", "scikit-learn", "SQL"]),
    ("Machine Learning Engineer", "Data", ["Python", "PyTorch", "AWS", "Docker"]),
    ("Site Reliability Engineer", "Platform", ["Terraform", "Kubernetes", "Prometheus", "Linux"]),
    ("DevOps Engineer", "Platform", ["AWS", "Terraform", "Docker", "Ansible"]),
    ("iOS Developer", "Mobile", ["Swift", "SwiftUI", "Xcode"]),
    ("Android Developer", "Mobile", ["Kotlin", "Jetpack Compose"]),
    ("QA Automation Engineer", "Quality", ["Selenium", "Java", "Playwright"]),
    ("Product Manager", "Product", ["Jira", "SQL", "Figma"]),
    ("Product Designer", "Design", ["Figma", "Prototyping"]),
    ("Security Engineer", "Security", ["OWASP", "Python", "AWS"]),
    ("Rust Developer", "Engineering", ["Rust", "WebAssembly", "PostgreSQL"]),
    ("Full Stack Developer", "Engineering", ["Node.js", "React", "PostgreSQL", "Docker"]),
    ("Engineering Manager", "Engineering", ["Go", "Agile"]),
]
LEVELS = ["Junior ", "", "", "Senior ", "Senior ", "Staff ", "Lead "]
CUR = {"Germany": "EUR", "United Kingdom": "GBP", "UK": "GBP", "Canada": "CAD", "US": "USD", "United States": "USD", "Poland": "PLN", "Australia": "AUD", "Singapore": "SGD"}
EPOCH = 1796083200  # 2026-12-01


def posting(board, i):
    name, about, cities = COMPANIES[board]
    r = random.Random(f"{board}/{i}")
    title, team, skills = r.choice(ROLES)
    level = r.choice(LEVELS)
    city = r.choice(cities)
    pub = EPOCH + i * 47000 - (i % 7) * 3600 + r.randrange(3000)
    pub = min(pub, int(time.time()) - 600)
    some = r.sample(skills, max(2, len(skills) - r.randrange(2)))
    years = r.choice([1, 2, 3, 5, 8])
    html = (f"<p>{name} is hiring a {level}{title}. {about}</p><h3>What you will do</h3><ul><li>Build and run services used by thousands of customers.</li>"
            f"<li>Work with a team of {r.randrange(3, 12)} on {team.lower()} problems.</li><li>Review the work of others and write things down.</li></ul>"
            f"<h3>What we expect</h3><ul><li>{years}+ years of professional experience.</li>" + "".join(f"<li>Good knowledge of {s}.</li>" for s in some)
            + f"</ul><p>We offer {r.randrange(24, 32)} days of holiday and an office in {city}.</p>")
    cid = 100000 * (1 + sorted(COMPANIES).index(board)) + i
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(pub))
    d = {"id": cid, "title": f"{level}{title}", "absolute_url": f"https://boards.greenhouse.io/{board}/jobs/{cid}", "first_published": at, "updated_at": at,
         "content": html.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), "location": {"name": city}, "company_name": name,
         "metadata": [{"name": "Employment Type", "value": r.choice(["Full-time", "Full-time", "Contract", "Part-time"])}],
         "departments": [{"name": team, "child_ids": []}], "offices": [{"name": city, "location": city}], "pay_input_ranges": []}
    if r.random() < 0.6:
        lo = r.randrange(45, 140) * 1000
        cur = next((v for k, v in CUR.items() if k in city), "EUR")
        d["pay_input_ranges"] = [{"min_cents": lo * 100, "max_cents": int(lo * 1.3) * 100, "currency_type": cur, "title": "Annual salary range", "blurb": "<p>The annual base salary range.</p>"}]
    return d


def board_jobs(board):
    """Forty open postings each; now and then a new one opens and the oldest one goes."""
    step = int((time.time() - EPOCH) // 21600) + sorted(COMPANIES).index(board)
    first = step // 4
    return [posting(board, i) for i in range(first, first + 40)]


WORDS = "clear steady practical careful strong useful solid recent relevant direct".split()


def synth(schema, seed, defs=None, key="", depth=0):
    """A value that satisfies a JSON schema, the same one for the same question."""
    defs = defs or schema.get("$defs") or schema.get("definitions") or {}
    if "$ref" in schema:
        return synth(defs.get(schema["$ref"].split("/")[-1], {}), seed, defs, key, depth)
    for k in ("anyOf", "oneOf"):
        if k in schema:
            opts = [s for s in schema[k] if s.get("type") != "null"] or schema[k]
            return synth(opts[0], seed, defs, key, depth)
    r = random.Random(f"{seed}/{key}")
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return r.choice([e for e in schema["enum"] if e not in ("", None)] or schema["enum"])
    t = schema.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "null")
    if t == "object" or "properties" in schema:
        return {k: synth(v, seed, defs, f"{key}.{k}", depth + 1) for k, v in schema.get("properties", {}).items()}
    if t == "array":
        n = min(max(schema.get("minItems", 2), 2), schema.get("maxItems", 3))
        return [synth(schema.get("items", {}), seed, defs, f"{key}[{i}]", depth + 1) for i in range(n)]
    if t in ("integer", "number"):
        lo, hi = schema.get("minimum", 1), schema.get("maximum", 90)
        v = r.uniform(lo, hi)
        return int(v) if t == "integer" else round(v, 2)
    if t == "boolean":
        return r.random() < 0.5
    if t == "null":
        return None
    if schema.get("format") == "date":
        return "2024-03-01"
    return f"A {r.choice(WORDS)} and {r.choice(WORDS)} point about {key.split('.')[-1].split('[')[0].replace('_', ' ') or 'this'}."


def chat(body):
    msgs = body.get("messages", [])
    seed = hashlib.sha256(json.dumps(msgs, sort_keys=True).encode()).hexdigest()[:12]
    fmt = (body.get("response_format") or {}).get("json_schema")
    if fmt:
        text = json.dumps(synth(fmt.get("schema", {}), seed))
    elif (body.get("response_format") or {}).get("type") == "json_object":
        text = "{}"
    else:
        last = next((m.get("content") for m in reversed(msgs) if m.get("role") == "user"), "") or ""
        if isinstance(last, list):
            last = " ".join(p.get("text", "") for p in last)
        text = f"Here is a {random.Random(seed).choice(WORDS)} answer to: {last.strip()[:120]}"
    n_in = sum(len(str(m.get("content"))) for m in msgs) // 4
    use = {"prompt_tokens": n_in, "completion_tokens": len(text) // 4, "total_tokens": n_in + len(text) // 4}
    return "chatcmpl-" + seed, text, use


def embedding(text):
    v = [0.0] * 768
    for w in re.findall(r"[a-z0-9+#.]+", text.lower()):
        h = int(hashlib.md5(w.encode()).hexdigest(), 16)
        v[h % 768] += 1.0
        v[(h >> 32) % 768] += 0.5
    n = sum(x * x for x in v) ** 0.5 or 1.0
    return [round(x / n, 6) for x in v]


def stripe_hook(kind, obj):
    ts = int(time.time())
    payload = json.dumps({"id": "evt_" + hashlib.md5(f"{kind}{obj.get('id')}{ts}".encode()).hexdigest()[:20], "object": "event", "type": kind, "created": ts, "data": {"object": obj}})
    sig = hmac.new(WHSEC.encode(), f"{ts}.{payload}".encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(APP + "/api/v1/billing/stripe/webhook", payload.encode(), {"Content-Type": "application/json", "Stripe-Signature": f"t={ts},v1={sig}"})
    try:
        return urllib.request.urlopen(req, timeout=20).status
    except urllib.error.HTTPError as e:
        return e.code


def stripe(h, path, q, form):
    now = int(time.time())
    if path == "/v1/checkout/sessions" and h.command == "POST":
        sid = "cs_test_" + hashlib.md5(json.dumps(form, sort_keys=True).encode() + str(now).encode()).hexdigest()[:24]
        s = {"id": sid, "object": "checkout.session", "url": "https://checkout.stripe.com/c/pay/" + sid, "created": now, "status": "open", "payment_status": "unpaid", "mode": form.get("mode", "subscription"),
             "client_reference_id": form.get("client_reference_id"), "customer": form.get("customer"), "customer_email": form.get("customer_email"), "metadata": {k[9:-1]: v for k, v in form.items() if k.startswith("metadata[")},
             "currency": "usd", "amount_total": int(form.get("line_items[0][price_data][unit_amount]") or {"price_pro_year": 8400, "price_ultra_month": 2900}.get(form.get("line_items[0][price]"), 900)), "customer_details": {"email": form.get("customer_email")},
             "_price": form.get("line_items[0][price]", "price_pro_month"), "_submeta": {k[28:-1]: v for k, v in form.items() if k.startswith("subscription_data[metadata][")}}
        SESSIONS[sid] = s
        return 200, s
    if path == "/v1/checkout/sessions":
        mine = [s for s in SESSIONS.values() if (not q.get("customer") or s["customer"] == q["customer"]) and (not q.get("status") or s["status"] == q["status"])]
        return 200, {"object": "list", "data": mine, "has_more": False}
    m = re.match(r"/v1/prices/(\w+)", path)
    if m:
        cents, every = {"price_pro_month": (900, "month"), "price_pro_year": (8400, "year"), "price_ultra_month": (2900, "month")}.get(m[1], (0, ""))
        if not cents:
            return 404, {"error": {"code": "resource_missing", "message": "No such price"}}
        return 200, {"id": m[1], "object": "price", "active": True, "currency": "usd", "unit_amount": cents, "currency_options": {"usd": {"unit_amount": cents}, "eur": {"unit_amount": cents}}, "recurring": {"interval": every, "interval_count": 1}}
    if path == "/v1/customers" and h.command == "POST":
        key = h.headers.get("Idempotency-Key") or str(now)
        return 200, {"id": "cus_" + hashlib.md5(key.encode()).hexdigest()[:14], "object": "customer", "email": form.get("email"), "created": now}
    m = re.match(r"/v1/checkout/sessions/(\w+)", path)
    if m:
        s = SESSIONS.get(m[1])
        if s and path.endswith("/expire"):
            s["status"] = "expired"
        return (200, s) if s else (404, {"error": {"code": "resource_missing", "message": "No such session"}})
    if path == "/v1/subscriptions":
        subs = [s for s in SUBS.values() if s["customer"] == q.get("customer")]
        return 200, {"object": "list", "data": subs, "has_more": False}
    m = re.match(r"/v1/subscriptions/(\w+)", path)
    if m:
        s = SUBS.get(m[1])
        if not s:
            return 404, {"error": {"code": "resource_missing", "message": "No such subscription"}}
        if h.command == "POST" and "cancel_at_period_end" in form:
            s["cancel_at_period_end"] = form["cancel_at_period_end"] == "true"
            s["cancel_at"] = s["current_period_end"] if s["cancel_at_period_end"] else 0
        return 200, s
    if path == "/v1/billing_portal/sessions":
        return 200, {"id": "bps_1", "url": "https://billing.stripe.com/p/session/" + str(form.get("customer"))}
    return 200, {"object": "list", "data": [], "has_more": False}


def pay(sid):
    """The buyer presses Pay on the checkout page."""
    s = SESSIONS.get(sid)
    if not s:
        return 404, {"error": "no such session"}
    now = int(time.time())
    cus = s["customer"] or "cus_" + sid[-14:]
    if s["mode"] == "payment":
        s.update(status="complete", payment_status="paid", customer=cus, payment_intent="pi_" + sid[-20:])
        return 200, {"checkout": stripe_hook("checkout.session.completed", s)}
    end = now + (365 if s["_price"].endswith("_year") else 30) * 86400
    sub = {"id": "sub_" + sid[-14:], "object": "subscription", "status": "active", "currency": "usd", "customer": cus, "current_period_end": end, "cancel_at": 0, "canceled_at": 0, "cancel_at_period_end": False, "created": now,
           "metadata": s["_submeta"], "latest_invoice": {"id": "in_" + sid[-14:], "status": "paid", "billing_reason": "subscription_create"},
           "items": {"object": "list", "data": [{"id": "si_" + sid[-14:], "current_period_end": end, "quantity": 1, "price": {"id": s["_price"]}}]}}
    SUBS[sub["id"]] = sub
    s.update(status="complete", payment_status="paid", customer=cus, subscription=sub["id"])
    return 200, {"checkout": stripe_hook("checkout.session.completed", s), "subscription": stripe_hook("customer.subscription.created", sub)}


def ses(body):
    c = body.get("Content", {})
    m = {"from": body.get("FromEmailAddress"), "to": (body.get("Destination") or {}).get("ToAddresses") or [], "at": time.time()}
    if c.get("Raw"):
        msg = email.message_from_bytes(base64.b64decode(c["Raw"]["Data"]), policy=policy.default)
        part = msg.get_body(("plain", "html"))
        m.update(subject=str(msg["Subject"]), text=part.get_content() if part else "", to=m["to"] or [a.strip() for a in str(msg["To"]).split(",")])
    else:
        s = c.get("Simple", {})
        b = s.get("Body", {})
        m.update(subject=s.get("Subject", {}).get("Data"), text=(b.get("Text") or b.get("Html") or {}).get("Data", ""))
    with LOCK:
        MAILS.append(m)
        del MAILS[:-3000]
    return 200, {"MessageId": "0100" + hashlib.md5(json.dumps(m, default=str).encode()).hexdigest()}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def out(self, code, obj, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps({k: v for k, v in obj.items() if not k.startswith("_")} if isinstance(obj, dict) else obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def stream(self, rid, text, use, model):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def ev(s):
            b = f"data: {s}\n\n".encode()
            self.wfile.write(f"{len(b):x}\r\n".encode() + b + b"\r\n")
        base = {"id": rid, "object": "chat.completion.chunk", "created": int(time.time()), "model": model}
        words = text.split(" ")
        for i in range(0, len(words), 6):
            ev(json.dumps({**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": ("" if i == 0 else " ") + " ".join(words[i:i + 6])}, "finish_reason": None}]}))
            time.sleep(0.02)
        ev(json.dumps({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}))
        ev(json.dumps({**base, "choices": [], "usage": use}))
        ev("[DONE]")
        self.wfile.write(b"0\r\n\r\n")

    def handle_any(self):
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            raw = b""
            while (n := int(self.rfile.readline().split(b";")[0], 16)):
                raw += self.rfile.read(n)
                self.rfile.readline()
            self.rfile.readline()
        else:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        host = (self.headers.get("Host") or "").split(":")[0]
        p = u.path
        if not p.startswith("/_") and p != "/health":
            with LOCK:
                CALLS.append({"at": time.time(), "host": host, "method": self.command, "path": self.path[:300], "body": raw[:400].decode("utf-8", "replace")})
                del CALLS[:-3000]
        try:
            js = json.loads(raw) if raw[:1] in b"{[" and raw else {}
        except ValueError:
            js = {}
        if p == "/health":
            return self.out(200, {"ok": True})
        if p == "/_mails":
            return self.out(200, [m for m in MAILS if (not q.get("to") or q["to"].lower() in [t.lower() for t in m["to"]]) and m["at"] > float(q.get("after", 0))][-50:])
        if p == "/_calls":
            return self.out(200, CALLS[-int(q.get("n", 100)):])
        if p.startswith("/_pay/"):
            return self.out(*pay(p[6:]))
        if host == "boards-api.greenhouse.io":
            m = re.match(r"/v1/boards/([^/]+)(/jobs)?(?:/(\d+))?$", p)
            if not m or m[1] not in COMPANIES:
                return self.out(404, {"status": 404, "error": "Not Found"})
            if m[3]:
                j = next((j for j in board_jobs(m[1]) if str(j["id"]) == m[3]), None)
                return self.out(200, {**j, "questions": [{"label": "Why do you want to join?", "required": True, "fields": [{"name": "question_1", "type": "textarea"}]}]}) if j else self.out(404, {"status": 404, "error": "Not Found"})
            if m[2]:
                jobs = board_jobs(m[1])
                return self.out(200, {"jobs": jobs, "meta": {"total": len(jobs)}})
            return self.out(200, {"name": COMPANIES[m[1]][0], "content": f"<p>{COMPANIES[m[1]][1]}</p>"})
        if host == "api.stripe.com":
            return self.out(*stripe(self, p, q, dict(urllib.parse.parse_qsl(raw.decode("utf-8", "replace")))))
        if host == "api.telegram.org":
            return self.out(200, {"ok": True, "result": {"message_id": len(CALLS), "date": int(time.time()), "chat": {"id": js.get("chat_id", 0)}}})
        if host == "exp.host":
            n = len(js) if isinstance(js, list) else 1
            return self.out(200, {"data": [{"status": "ok", "id": f"push-{len(CALLS)}-{i}"} for i in range(n)]})
        if p.startswith("/v2/email/"):
            return self.out(*ses(js)) if p.endswith("/outbound-emails") else self.out(200, {})
        if p.endswith("/chat/completions"):
            time.sleep(0.15)
            rid, text, use = chat(js)
            if js.get("stream"):
                return self.stream(rid, text, use, js.get("model"))
            return self.out(200, {"id": rid, "object": "chat.completion", "created": int(time.time()), "model": js.get("model"), "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": use})
        if p == "/embed":
            i = js.get("inputs", [])
            return self.out(200, [embedding(t) for t in (i if isinstance(i, list) else [i])])
        return self.out(200, {"ok": True})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = handle_any


if __name__ == "__main__":
    tls = ThreadingHTTPServer(("", 443), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain("/ca/private/tls.pem", "/ca/private/tls.key")
    tls.socket = ctx.wrap_socket(tls.socket, server_side=True)
    threading.Thread(target=tls.serve_forever, daemon=True).start()
    print("outside: listening on 80 and 443", flush=True)
    ThreadingHTTPServer(("", 80), H).serve_forever()
