"""Flask app: serves the single-page UI and the JSON / server-sent-event API.

Local:   python -m yfinder.app            (http://127.0.0.1:8770)
Server:  gunicorn "yfinder.app:create_app()" -w 1 --threads 16 -b 127.0.0.1:8060
         behind nginx at /y-finder/ (see deploy/).
"""
from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from xml.sax.saxutils import escape

from flask import Flask, Response, abort, jsonify, redirect, request, send_file, send_from_directory, stream_with_context

from . import agent, catalog, downloads, explore, fit, gl_style, handbooks, janitor, models, previews, refine, session, watch, websearch
from .config import (ACCESS_CODE, DAILY_CAP, PRICES, RATE_PER_HOUR, RUNTIME_DIR, price_for,
                     STATIC_DIR, UPLOAD_MAX_BYTES, openai_key)
from .config import REFINE_RATE_PER_HOUR, REFINE_DAILY_CAP
from . import studies, projects, shares, usage
from .config import PUBLIC_BASE
from .config import STUDIES_RATE_PER_HOUR, STUDIES_DAILY_CAP

_studies_rate: dict[str, deque] = defaultdict(deque)
_today_usage = usage.day()  # the daily caps carry over a restart or a deploy
_studies_day = {'date': time.strftime('%Y-%m-%d'), 'n': int(_today_usage.get('studies', 0))}


def _allow_studies():
    now = time.time()
    with _rate_lock:
        today = time.strftime('%Y-%m-%d')
        if _studies_day['date'] != today:
            _studies_day.update(date=today, n=0)
        if _studies_day['n'] >= STUDIES_DAILY_CAP:
            return 'Similar studies reached today\'s usage limit. Try again tomorrow.'
        q = _studies_rate[_client_ip()]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= STUDIES_RATE_PER_HOUR:
            return 'Many study searches this hour. Please wait a few minutes.'
        q.append(now)
        _studies_day['n'] += 1
    return None

_rate: dict[str, deque] = defaultdict(deque)
_day = {"date": time.strftime("%Y-%m-%d"), "n": int(_today_usage.get("chat", 0)) + int(_today_usage.get("paid", 0))}
_rate_lock = threading.Lock()
_refine_rate: dict[str, deque] = defaultdict(deque)
_refine_day = {'date': time.strftime('%Y-%m-%d'), 'n': int(_today_usage.get('refine', 0))}


def _allow_refine():
    now = time.time()
    with _rate_lock:
        today = time.strftime('%Y-%m-%d')
        if _refine_day['date'] != today:
            _refine_day.update(date=today, n=0)
        if _refine_day['n'] >= REFINE_DAILY_CAP:
            return 'Refinement reached today\'s usage limit. Try again tomorrow.'
        q = _refine_rate[_client_ip()]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= REFINE_RATE_PER_HOUR:
            return 'Many refinements this hour. Please wait a few minutes.'
        q.append(now)
        _refine_day['n'] += 1
    return None


_dl_rate: dict[str, deque] = defaultdict(deque)
_fb_rate: dict[str, deque] = defaultdict(deque)
FEEDBACK_DIR = RUNTIME_DIR / "feedback"   # one JSON line per Yes or No under an answer


def _allow_feedback() -> str | None:
    """At most 30 votes per hour from one address."""
    ip, now = _client_ip(), time.time()
    with _rate_lock:
        q = _fb_rate[ip]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= 30:
            return "Too much feedback from your address this hour; thank you, that is enough."
        q.append(now)
    return None


FEEDBACK_MAX_BYTES = 20 * 1024 * 1024   # the file stops growing here; move it away to start a new one


def _feedback_row(body: dict, ip: str) -> dict:
    """What is kept from a vote: named fields only, each cut short. Never the conversation, never the address."""
    try:
        turn = int(body.get("turn") or 0)
    except (TypeError, ValueError, OverflowError):
        turn = 0
    return {"t": round(time.time(), 1), "id": re.sub(r"[^A-Za-z0-9]", "", str(body.get("id") or ""))[:24] or None,
            "vote": body.get("vote"), "comment": str(body.get("comment") or "")[:500],
            "question": str(body.get("question") or "")[:300], "model": str(body.get("model") or "")[:40],
            "demo": str(body.get("demo") or "")[:60] or None, "turn": turn, "sid": str(body.get("sid") or "")[:64],
            "who": hashlib.sha256(ip.encode()).hexdigest()[:12]}


_cog_rate = defaultdict(deque)


def _allow_cog_tile():
    ip, now = _client_ip(), time.time()
    with _rate_lock:
        q = _cog_rate[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= 240:
            return 'Too many preview tiles; retry in a minute'
        q.append(now)
    return None


def _allow_download() -> str | None:
    """At most 20 downloads per hour from one address, so nobody can use the server as a file mirror."""
    ip, now = _client_ip(), time.time()
    with _rate_lock:
        q = _dl_rate[ip]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= 20:
            return "Too many downloads from your address this hour; try again later."
        q.append(now)
    return None


# Visit counts (POST /api/event): one daily total per step name, in the usage tally as ev_<name>. Nothing else is kept:
# no text, no links, no addresses, no identifiers. The front end sends each name at most once per page load.
EVENT_NAMES = frozenset(('landing', 'example_opened', 'question_asked', 'first_recommendation', 'source_opened',
                         'guide_saved', 'share_created', 'return_visit'))
EVENT_RATE_PER_HOUR = 60
EVENT_MAX_BYTES = 200
BOT_AGENTS = re.compile(r'bot|crawl|spider|slurp|headless|lighthouse|preview|python|curl|wget|httpclient|java/|go-http|'
                        r'okhttp|node-fetch|axios|scrapy|phantom|selenium|playwright|puppeteer', re.I)
_ev_rate: dict[str, deque] = {}
_EV_SALT = os.urandom(16)  # the rate limit keys on a salted hash, new at each start: the address itself is not held


def _event_key() -> str:
    return hashlib.sha256(_EV_SALT + _client_ip().encode()).hexdigest()[:16]


def _allow_event() -> bool:
    """At most EVENT_RATE_PER_HOUR counted steps per hour from one address, tracked in memory only."""
    key, now = _event_key(), time.time()
    with _rate_lock:
        if len(_ev_rate) > 1000:  # forget quiet visitors so the table stays small
            for k in [k for k, q in _ev_rate.items() if not q or now - q[-1] > 3600]:
                del _ev_rate[k]
        q = _ev_rate.setdefault(key, deque())
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= EVENT_RATE_PER_HOUR:
            return False
        q.append(now)
    return True


def _not_counted() -> bool:
    """Robots, scripts and browsers that ask not to be tracked (Do Not Track, Global Privacy Control) are not counted."""
    h = request.headers
    return bool(BOT_AGENTS.search(h.get('User-Agent', '')) or not h.get('User-Agent') or h.get('DNT') == '1'
                or h.get('Sec-GPC') == '1')


# Cloudflare's published ranges (cloudflare.com/ips, checked 2026-11-10). CF-Connecting-IP is believed only from them.
CLOUDFLARE_NETS = [ipaddress.ip_network(n) for n in (
    "173.245.48.0/20 103.21.244.0/22 103.22.200.0/22 103.31.4.0/22 141.101.64.0/18 108.162.192.0/18 190.93.240.0/20 "
    "188.114.96.0/20 197.234.240.0/22 198.41.128.0/17 162.158.0.0/15 104.16.0.0/13 104.24.0.0/14 172.64.0.0/13 "
    "131.0.72.0/22 2400:cb00::/32 2606:4700::/32 2803:f800::/32 2405:b500::/32 2405:8100::/32 2a06:98c0::/29 "
    "2c0f:f248::/32").split()]


def _from_cloudflare(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return any(ip.version == n.version and ip in n for n in CLOUDFLARE_NETS)


def _client_ip() -> str:
    """The visitor's address for the rate limits. nginx sets X-Real-IP to the peer it accepted (and already swaps in
    the visitor behind Cloudflare when its real-ip module is on). CF-Connecting-IP is a header anyone can send to the
    server directly, so it counts only when the peer really is Cloudflare."""
    peer = (request.headers.get("X-Real-IP") or request.remote_addr or "?").split(",")[0].strip()
    cf = (request.headers.get("CF-Connecting-IP") or "").split(",")[0].strip()
    return cf if cf and _from_cloudflare(peer) else peer


def _allow_turn() -> str | None:
    """Return an error message when this request is over a limit, else None."""
    now = time.time()
    with _rate_lock:
        today = time.strftime("%Y-%m-%d")
        if _day["date"] != today:
            _day.update(date=today, n=0)
        if _day["n"] >= DAILY_CAP:
            return "Y-finder reached today's usage limit. Please try again tomorrow."
        q = _rate[_client_ip()]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= RATE_PER_HOUR:
            return "You have sent many messages this hour. Please wait a few minutes."
        q.append(now)
        _day["n"] += 1
    return None


def _check_code():
    if ACCESS_CODE and request.headers.get("X-Access-Code", "") != ACCESS_CODE:
        abort(Response(json.dumps({"error": "Access code required"}), 401, mimetype="application/json"))


_warm_lock = threading.Lock()
_warm_started = False


def _warm_loop():
    """Read the harvested index's kinds and access classes now and every 10 minutes (a cheap check unless the
    nightly build replaced the file), so the first Catalog filter click of the day does not wait for the scan."""
    from .catalog_index import warm
    while True:
        try:
            warm()
        except Exception:  # a build in progress or a missing index: try again later
            pass
        time.sleep(600)


def _start_warm() -> bool:
    global _warm_started
    if os.environ.get("YFINDER_WARM", "1") == "0":
        return False
    with _warm_lock:
        if _warm_started:
            return False
        threading.Thread(target=_warm_loop, name="yfinder-index-warm", daemon=True).start()
        _warm_started = True
    return True


def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = UPLOAD_MAX_BYTES + 1024 * 64

    @app.errorhandler(shares.ShareError)
    def share_error(err):
        return jsonify(error=err.message), err.status

    def project_body():
        if (request.content_length or 0) > shares.MAX_REQUEST:
            abort(Response(json.dumps({'error': 'This project is too large to share or export.'}), 413, mimetype='application/json'))
        # Also bound streaming requests without a Content-Length.
        raw = request.stream.read(shares.MAX_REQUEST + 1)
        if len(raw) > shares.MAX_REQUEST:
            raise shares.ShareError('This project is too large to share or export.', 413)
        try:
            return projects.validate(json.loads(raw))
        except (ValueError, TypeError, RecursionError):
            raise shares.ShareError('Choose a valid Y-finder project file with version 1.', 400) from None

    @app.post('/api/share')
    def share_create():
        _check_code()
        j = shares.save(project_body(), _client_ip())
        j['url'] = (PUBLIC_BASE.rstrip('/') + '/' if PUBLIC_BASE else '') + '?p=' + j['id']
        return jsonify(j), 201

    @app.route('/api/share/<path:ident>', methods=['GET', 'PUT', 'DELETE'])
    def share_item(ident):
        _check_code()
        if request.method == 'GET':
            return jsonify(shares.get(ident)), 200, {'Cache-Control': 'no-store'}
        token = request.headers.get('X-Delete-Token', '')
        if request.method == 'DELETE':
            shares.delete(ident, token)
            return jsonify(ok=True)
        j = shares.save(project_body(), _client_ip(), ident, token)
        j['url'] = (PUBLIC_BASE.rstrip('/') + '/' if PUBLIC_BASE else '') + '?p=' + j['id']
        return jsonify(j)

    @app.post('/api/project/notebook')
    def project_notebook():
        _check_code()
        return jsonify(projects.notebook(project_body()))
    catalog.load()  # build the search index at startup, not on the first request
    janitor.start()  # periodic cleanup of expired sessions, downloads and old layers (YFINDER_JANITOR=0 turns it off)
    _start_warm()  # the harvested index's filter values, read before the first Catalog click (YFINDER_WARM=0 turns it off)

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.path.startswith("/api/"):
            resp.headers["X-Robots-Tag"] = "noindex"   # JSON answers are not pages
        return resp

    def _asset_version() -> str:
        """Content hash of the front-end files. Cloudflare caches .js and .css for hours regardless of our
        headers, so asset URLs carry ?v=<hash> and change whenever the files change."""
        h = hashlib.sha1()
        files = sorted(STATIC_DIR.glob("*.js")) + sorted((STATIC_DIR / "js").glob("*.js"))
        for p in files + [STATIC_DIR / "app.css", STATIC_DIR / "demos" / "index.json"]:
            if p.exists():
                h.update(p.name.encode() + b"\0" + p.read_bytes())
        return h.hexdigest()[:10]

    @app.get("/")
    def index():
        v = _asset_version()
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        # every page script (static/*.js and static/js/*.js) and the stylesheet
        html = re.sub(r'src="(static/(?:js/)?[\w.-]+\.js)"', rf'src="\1?v={v}"', html)
        html = html.replace('href="static/app.css"', f'href="static/app.css?v={v}"')
        html = html.replace("</head>", f'<script>window.YF_VERSION="{v}";window.YF_PRICES={json.dumps(PRICES)};</script>\n</head>', 1)
        resp = Response(html, mimetype="text/html")
        resp.headers["Cache-Control"] = "no-cache"
        if any(k in request.args for k in ("p", "watch", "session")):
            resp.headers["X-Robots-Tag"] = "noindex"   # private links: a shared project, a watch, an old session link
        return resp

    @app.get("/static/<path:name>")
    def static_files(name):
        resp = send_from_directory(STATIC_DIR, name)
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.post("/api/feedback")
    def feedback():
        """A Yes or No under an answer, with an optional comment. Stored without the conversation (the question's first
        300 characters only), to build the evaluation set from real use. A No followed by a comment arrives as two
        rows with the same id; the later row replaces the earlier one when the file is read."""
        _check_code()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            body = {}
        if body.get("vote") not in ("up", "down"):
            return jsonify(error="vote must be up or down"), 400
        limit = _allow_feedback()
        if limit:
            return jsonify(error=limit), 429
        path = FEEDBACK_DIR / "feedback.jsonl"
        try:
            FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size >= FEEDBACK_MAX_BYTES:
                return jsonify(error="The feedback file is full. Thank you all the same."), 429
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(_feedback_row(body, _client_ip()), ensure_ascii=False) + "\n")
        except OSError:
            return jsonify(error="Could not store the feedback"), 500
        return jsonify(ok=True)

    @app.post("/api/event")
    def event():
        """Visit counts: {"e": one of EVENT_NAMES} adds 1 to today's ev_<name> total, with no cost. The body holds only
        the name; nothing about the visitor is stored. No access code: sendBeacon cannot send headers."""
        raw = request.stream.read(EVENT_MAX_BYTES + 1)
        if len(raw) > EVENT_MAX_BYTES:
            return jsonify(error="Too large"), 413
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            body = None
        name = body.get("e") if isinstance(body, dict) else None
        if not isinstance(name, str) or name not in EVENT_NAMES:
            return jsonify(error="Unknown step"), 400
        if _not_counted():
            return "", 204
        if not _allow_event():
            return jsonify(error="Too many"), 429
        usage.add("ev_" + name)
        return "", 204

    @app.get("/design")
    def design():
        """Design notes: how Y-finder was built and tested, and what it costs."""
        resp = send_from_directory(STATIC_DIR, "design.html")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    # Example pages: plain HTML built ahead of time from recorded demos (scripts/build_examples.py), for search
    # engines and link previews. Relative redirect: the app sits under /y-finder/ behind nginx.
    examples_dir = STATIC_DIR / "examples"

    def _example_file(name, cache="no-cache"):
        resp = send_from_directory(examples_dir, name)
        resp.headers["Cache-Control"] = cache
        return resp

    @app.get("/examples")
    def examples_redirect():
        return redirect("examples/", 301)

    @app.get("/examples/")
    def examples_index():
        return _example_file("index.html")

    @app.get("/examples/<name>")
    def example_page(name):
        if re.fullmatch(r"[a-z0-9_]{1,40}\.jpg", name):
            return _example_file(name, "public, max-age=86400")
        if re.fullmatch(r"[a-z0-9_]{1,40}", name) and name != "index":
            return _example_file(name + ".html")
        abort(404)

    @app.get("/sitemap.xml")
    def sitemap():
        resp = send_from_directory(examples_dir, "sitemap.xml", mimetype="application/xml")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.get("/healthz")
    def healthz():
        cat = catalog.load()
        return jsonify(ok=True, items=len(cat.items), key=bool(openai_key()))

    @app.get("/api/config")
    def config():
        cat = catalog.load()
        model = models.current()  # not offered as a choice; only priced, for the cost line of restored answers
        return jsonify(catalog=cat.metadata(),
                       access_code=bool(ACCESS_CODE), handbooks=handbooks.count(), handbook_refs=handbooks.refs(),
                       handbook_ondemand=handbooks.can_generate(), watch_email=watch.smtp_ready(),
                       watch_consent=watch.CONSENT_TEXT, web_search=websearch.provider(),
                       share_days=shares.SHARE_DAYS,
                       prices={**PRICES, model: price_for(model)}
                       if price_for(model) else PRICES)

    @app.post("/api/chat")
    def chat():
        _check_code()
        body = request.get_json(silent=True) or {}
        text = (body.get("message") or "").strip()
        if not text:
            return jsonify(error="Empty message"), 400
        if len(text) > 6000:
            return jsonify(error="Message is too long (6,000 characters max). Attach long text as a file."), 400
        model = agent.LOCAL_MODEL if agent.is_local(agent.LOCAL_MODEL) else models.current()  # the newest Terra model,
        # or the local model when YFINDER_LOCAL_MODEL and YFINDER_LOCAL_BASE_URL are set; a "model" sent by the browser is ignored
        limit = _allow_turn()
        if limit:
            return jsonify(error=limit), 429
        s = session.get(body.get("sid"))
        if not s.lock.acquire(blocking=False):
            return jsonify(error="Still working on your previous message."), 409

        def gen():
            hint = body.get('refine')
            kwargs = {'refine': hint} if hint is not None else {}
            if body.get('mode') == 'paid':
                kwargs['mode'] = 'paid'
            turn = agent.run_turn(s, text, model=model, web=bool(body.get("web", True)), **kwargs)
            try:
                yield f"data: {json.dumps({'type': 'session', 'sid': s.sid})}\n\n"
                for ev in turn:
                    if ev.get("type") == "done":
                        usage.add("paid" if kwargs.get("mode") == "paid" else "chat", ev.get("cost_usd"))
                        next(turn, None)  # let the turn end here, so a browser leaving now is not tallied again
                    yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
            finally:
                # A browser that leaves mid-turn stops the stream before "done": closing the turn now lets it tally
                # the model calls already made (agent.run_turn, "chat_stopped").
                turn.close()
                s.lock.release()

        return Response(stream_with_context(gen()), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post('/api/studies')
    def similar_studies():
        _check_code()
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get('sid'), str):
            return jsonify(error='Give a valid session.'), 400
        s = session.peek(body['sid'])
        if not s or not s.graph or not s.graph.get('nodes'):
            return jsonify(error='Ask a research question first.'), 400
        if not s.studies_lock.acquire(blocking=False):
            return jsonify(error='A study search is already running.'), 409
        limit = _allow_studies()
        if limit:
            s.studies_lock.release()
            return jsonify(error=limit), 429

        released = False
        def release():
            nonlocal released
            if not released:
                released = True
                s.studies_lock.release()

        def gen():
            try:
                for ev in studies.run(s):
                    s.last = time.time()
                    if ev.get('type') == 'studies':
                        usage.add('studies', (ev.get('result') or {}).get('cost_usd'))
                    yield 'data: ' + json.dumps(ev, ensure_ascii=False) + '\n\n'
            except Exception:
                app.logger.exception('Study search failed')
                yield 'data: ' + json.dumps(dict(type='error', message='Could not find studies. Please try again.')) + '\n\n'
            finally:
                release()
        response = Response(stream_with_context(gen()), mimetype='text/event-stream',
                            headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})
        response.call_on_close(release)
        return response

    @app.post('/api/refine')
    def refine_question():
        _check_code()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error='Expected a JSON object.'), 400
        try:
            q = refine.validate(body.get('question'), body.get('direction', 'fit'))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        if body.get('sid') is not None and not isinstance(body['sid'], str):
            return jsonify(error='Invalid session.'), 400
        s = session.get(body.get('sid'))
        if not s.refine_lock.acquire(blocking=False):
            return jsonify(error='Still refining your previous question.'), 409
        limit = _allow_refine()
        if limit:
            s.refine_lock.release()
            return jsonify(error=limit), 429

        def gen():
            try:
                yield 'data: ' + json.dumps(dict(type='session', sid=s.sid)) + '\n\n'
                for ev in refine.run(s, q, body.get('direction', 'fit'), body.get('draft') is True):
                    if ev.get('type') == 'done':
                        usage.add('refine', ev.get('cost_usd'))
                    yield 'data: ' + json.dumps(ev, ensure_ascii=False, default=str) + '\n\n'
            except Exception as e:
                app.logger.exception('Refinement failed')
                yield 'data: ' + json.dumps(dict(type='error', message='Could not refine this question. Please try again.')) + '\n\n'
            finally:
                s.refine_lock.release()
        return Response(stream_with_context(gen()), mimetype='text/event-stream',
                        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

    @app.post("/api/upload")
    def upload():
        _check_code()
        f = request.files.get("file")
        if not f or not f.filename:
            return jsonify(error="No file"), 400
        name = os.path.basename(f.filename)[:120]
        raw = f.read(UPLOAD_MAX_BYTES + 1)
        if len(raw) > UPLOAD_MAX_BYTES:
            return jsonify(error="File is larger than 12 MB"), 400
        try:
            text = _extract_text(name, raw)
        except ValueError as e:
            return jsonify(error=str(e)), 400
        if len(text.strip()) < 40:
            return jsonify(error="Could not read text from this file. Try a PDF with selectable text, DOCX or TXT."), 400
        s = session.get(request.form.get("sid"))
        if not s.lock.acquire(blocking=False):
            return jsonify(error="Wait for the current answer to finish, then attach the file."), 409
        try:
            s.proposal = {"name": name, "text": text, "used": False}
        finally:
            s.lock.release()
        return jsonify(sid=s.sid, name=name, words=len(text.split()))

    @app.post("/api/session/<sid>/proposal/clear")
    def clear_proposal(sid):
        s = session.peek(sid)
        if s and s.lock.acquire(blocking=False):
            try:
                s.proposal = None
            finally:
                s.lock.release()
        return jsonify(ok=True)

    @app.get("/api/catalog/news")
    def catalog_news():
        from .catalog_news import read_news
        return jsonify(read_news())

    @app.get("/api/catalog/search")
    def catalog_search():
        q = request.args.get("q", "")
        kind = request.args.get("kind", "any")
        access = request.args.get("access", "any")
        source = request.args.get("source", "any")
        source = source if source in ("any", "GeoLibre", "GEE community", "Planetary Computer", "Earth Engine", "Curated", "Licensed", "STAC", "ArcGIS Online", "ArcGIS Hub", "NASA Earthdata", "HDX", "OpenGeoMetadata", "AWS Open Data", "World Bank", "Harvard Dataverse") else "any"
        kind = kind if kind in ("any", "dataset", "tool", "method") else "any"
        access = access if access in ("any", "open", "yale", "request", "paid", "unknown") else "any"
        s = session.peek(request.args.get("sid", "")) if request.args.get("sid") else None
        limit = min(int(request.args.get("limit", 30) or 30), 60)
        try:
            offset = max(0, min(int(request.args.get("offset", 0) or 0), 5000))
        except ValueError:
            offset = 0
        if source == "Harvard Dataverse":  # a live search of the repository, not harvested cards
            words = q.strip()[:200]
            if 0 < len(words) < 3:
                return jsonify(results=[], live=True, more=False)
            from . import sources
            per = min(limit, 30)
            try:  # no words: the newest datasets with map files, so the chip never opens on an empty list
                found = sources.dataverse(words or sources.DATAVERSE_MAP_QUERY, limit=per, start=min(offset, 1000),
                                          newest=not words)
            except Exception:
                return jsonify(error="Harvard Dataverse did not answer. Try again in a moment.", results=[]), 502
            sc = s.scope if s and s.scope else None
            cards = []
            for it in found:
                if not it.get("ref"):
                    continue
                it = dict(it, id=it["ref"], kind="dataset")
                it.pop("data_type", None)  # a repository dataset may hold maps or tables: no Table badge here
                cards.append(catalog.card(it, fit.assess(it, sc) if sc else None))
            return jsonify(results=cards, live=True, more=len(found) >= per and offset + per <= 1000)
        cat = catalog.load()
        if not q.strip() and (source != "any" or access != "any" or kind != "any"):
            # browse one source or one filter, e.g. everything collected in GeoLibre or every card with Yale access
            limit = min(int(request.args.get("limit", 30) or 30), 150)
            items = cat.browse(source, kind=kind, access=access, limit=limit + 1, offset=offset)
            sc = s.scope if s and s.scope else None
            return jsonify(results=[catalog.card(it, fit.assess(it, sc) if sc else None) for it in items[:limit]],
                           more=len(items) > limit)
        # words: the best matches in one list (the ranking depends on the list's length, so it is not paged)
        options = {'semantic': False} if request.args.get('keywords_only') == '1' else {}
        res = cat.search(q, kind=kind, access=access, limit=limit, scope=s.scope if s else None, source=source, **options)
        return jsonify(results=res, more=False)

    @app.get("/api/catalog/item")
    def catalog_item():
        it = catalog.load().get(request.args.get("id", ""))
        if not it:
            return jsonify(error="Not found"), 404
        s = session.peek(request.args.get("sid", "")) if request.args.get("sid") else None
        return jsonify(item=catalog.card(it, fit.assess(it, s.scope) if s and s.scope else None))

    @app.post("/api/map_layer")
    def map_layer():
        """Draw a catalog service from a card button, without a chat turn."""
        _check_code()
        b = request.get_json(silent=True) or {}
        from . import services
        item = catalog.load().get(str(b.get('ref') or '')[:200]) or {}
        chosen = services.choose(item) if not item.get('service') and not item.get('geolibre') else None
        if chosen and chosen['kind'] == 'file':
            limit = _allow_download()
            if limit:
                return jsonify(error=limit), 429
        s = session.get(str(b.get("sid") or "") or None)
        if not s.lock.acquire(blocking=False):
            return jsonify(error="Wait for the current answer to finish."), 409
        try:
            res, events, summary = agent.h_map_catalog_layer(s, {"ref": str(b.get("ref") or "")[:200]})
        except agent.ToolError as e:
            return jsonify(error=str(e), sid=s.sid), 400
        finally:
            s.lock.release()
        return jsonify(sid=s.sid, events=events, summary=summary, result=res)

    @app.post("/api/download")
    def download():
        """Download a data file from a link for this session and draw it (the Layers panel's "Add from a link")."""
        _check_code()
        limit = _allow_download()
        if limit:
            return jsonify(error=limit), 429
        b = request.get_json(silent=True) or {}
        s = session.get(str(b.get("sid") or "") or None)
        if not s.lock.acquire(blocking=False):
            return jsonify(error="Wait for the current answer to finish."), 409
        try:
            res, events, summary = agent.h_download_data(s, {"url": str(b.get("url") or "")[:2000],
                                                             "title": str(b.get("title") or "")[:100]})
        except agent.ToolError as e:
            return jsonify(error=str(e), sid=s.sid), 400
        finally:
            s.lock.release()
        return jsonify(sid=s.sid, events=events, summary=summary, result=res)

    @app.route("/api/session/<sid>/previews", methods=["GET", "POST"])
    def session_previews(sid):
        """Map previews of the recommended datasets (POST starts any that are missing, e.g. after a demo loads)."""
        s = session.peek(sid)
        if not s:
            return jsonify(error="Not found"), 404
        if request.method == "POST":
            _check_code()
            body = request.get_json(silent=True) or {}
            if 'refs' in body:
                refs = body['refs']
                if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
                    return jsonify(error='Choose dataset references to redraw.'), 400
                if refs:
                    previews.start(s, refs=refs[:25])
            else:
                previews.start(s)
        return jsonify(previews.public(s))

    @app.route("/api/session/<sid>/explore", methods=["GET", "POST"])
    def session_explore(sid):
        """Y-finder's exploration of the previews (POST {"action": "start" | "pause" | "resume" | "stop"})."""
        s = session.peek(sid)
        if not s:
            return jsonify(error="Not found"), 404
        if request.method == "POST":
            _check_code()
            action = str((request.get_json(silent=True) or {}).get("action") or "")
            if action not in ("start", "pause", "resume", "stop"):
                return jsonify(error="Unknown action"), 400
            if action == "start":
                live = explore.public(s).get("status") in ("running", "paused", "waiting")
                if not live and s.explore_runs >= explore.MAX_RUNS:
                    return jsonify(explore.public(s) | {"error": "Y-finder explored this conversation's data several times already."}), 429
                if not live:
                    s.explore_runs += 1
            return jsonify(explore.control(s, action))
        return jsonify(explore.public(s))

    @app.get("/api/session/<sid>/sample/<name>")
    def session_sample(sid, name):
        """A small CSV slice made for a preview (kept only for this session)."""
        p = downloads.sample_path(sid, name) if session.peek(sid) else None
        if not p:
            return jsonify(error="Not found"), 404
        return send_file(p, mimetype="text/csv", as_attachment=True, download_name=name, max_age=0)

    @app.get("/api/session/<sid>")
    def session_state(sid):
        _check_code()
        s = session.peek(sid)
        if not s:
            return jsonify(error="Not found"), 404
        st = s.public()
        st["picks"] = agent._ui_picks(s)
        return jsonify(st)

    @app.post("/api/session/<sid>/scope")
    def edit_scope(sid):
        """Let the user edit the scope in the Frame tab; picks are re-checked immediately."""
        s = session.peek(sid)
        if not s:
            return jsonify(error="Not found"), 404
        if not s.lock.acquire(blocking=False):
            return jsonify(error="Wait for the current answer to finish, then edit the scope."), 409
        try:
            return _edit_scope(s, request.get_json(silent=True) or {})
        finally:
            s.lock.release()

    def _edit_scope(s, body):
        merged = dict(s.scope or {})
        for k in ("time_start", "time_end", "unit_of_analysis", "extent_name"):
            if k in body:
                merged[k] = str(body[k])[:80]
        if "spatial_resolution_m" in body:
            v = body["spatial_resolution_m"]
            merged["spatial_resolution_m"] = float(v) if v not in (None, "", 0, "0") else None
        if not merged.get("bbox"):
            return jsonify(error="Ask Y-finder to set a study area first"), 400
        merged["assumed"] = [a for a in merged.get("assumed") or []
                             if not ({"time": {"time_start", "time_end"}, "resolution": {"spatial_resolution_m"},
                                      "unit": {"unit_of_analysis"}}.get(a, set()) & body.keys())]
        s.scope = merged
        for p in s.picks:
            p["fit"] = fit.assess(p["meta"], s.scope, (s.graph or {}).get("question"))
        agent._coverage(s)
        previews.start(s)  # the study area or window changed: previews follow
        return jsonify(scope=s.scope, picks=agent._ui_picks(s), graph=s.graph)

    @app.post("/api/session/restore")
    def session_restore():
        """Bring back a conversation saved in the browser after its server session expired or the server restarted.

        A session that is still in memory is never overwritten."""
        _check_code()
        if (request.content_length or 0) > 2_000_000:
            return jsonify(error="This conversation is too large to restore."), 413
        b = request.get_json(silent=True) or {}
        sid = str(b.get("sid") or "")
        live = session.peek(sid) if sid else None
        if live:
            return jsonify(sid=live.sid, restored=False)
        s = session.get(sid or None)
        if not s.lock.acquire(blocking=False):
            return jsonify(error="Busy"), 409
        try:
            agent.restore(s, b)
        finally:
            s.lock.release()
        return jsonify(sid=s.sid, restored=True)

    @app.post("/api/session/<sid>/reset")
    def reset(sid):
        session.reset(sid)
        return jsonify(ok=True)

    @app.get("/api/session/<sid>/graph.graphml")
    def graphml(sid):
        s = session.peek(sid)
        if not s or not s.graph:
            return jsonify(error="No graph yet"), 404
        return Response(_graphml(s.graph, s.scope), mimetype="application/graphml+xml",
                        headers={"Content-Disposition": "attachment; filename=yfinder_influence_graph.graphml"})

    @app.get("/api/cog/<int:z>/<int:x>/<int:y>.png")
    def cog_tile(z, x, y):
        from . import cog
        if not cog.request_args_allowed(request.args):
            return jsonify(error="Only a session and preview key are accepted"), 400
        s = session.peek(request.args.get('sid', ''))
        try:
            cog.lookup(s, request.args.get('key', ''))
        except ValueError as e:
            return jsonify(error=str(e)), 404
        # The existing per-address limiter also bounds uncached tile requests.
        error = _allow_cog_tile()
        if error:
            return jsonify(error=error), 429
        try:
            raw = cog.tile(s, request.args.get('key', ''), z, x, y)
            return Response(raw, mimetype='image/png', headers={'Cache-Control': 'private, max-age=60'})
        except ValueError as e:
            return jsonify(error=str(e)), 503 if 'busy' in str(e) or 'timed out' in str(e) else 400
        except Exception:
            return jsonify(error='Could not render this raster preview'), 422

    @app.get("/api/layers/<lid>.geojson")
    @app.get("/api/layers/<lid>/<name>.geojson")  # same file under a readable name: GeoLibre names layers by file
    def layer(lid, name=None):
        p = session.layer_path(lid)
        if not p:
            abort(404)
        resp = send_file(p, mimetype="application/geo+json")
        resp.headers["Access-Control-Allow-Origin"] = "*"  # GeoLibre and other viewers load these by URL
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp

    @app.get("/api/gl_style.json")
    def gl_style_doc():
        """A layer's Map view style for GeoLibre (Full GIS), built from the spec in `s`; nothing is stored."""
        try:
            doc = gl_style.build(gl_style.decode(request.args.get("s", "")))
        except ValueError:
            return jsonify(error="Not a Y-finder style"), 400
        resp = jsonify(doc)
        resp.headers["Access-Control-Allow-Origin"] = "*"  # GeoLibre fetches it from its own site
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp

    @app.get("/api/handbook")
    def handbook():
        ref = request.args.get("ref", "")
        hb = handbooks.get(ref)
        if hb:
            return jsonify(handbook=hb)
        if request.args.get("generate") == "1" and handbooks.can_generate():
            _check_code()
            limit = _allow_turn()
            if limit:
                return jsonify(error=limit), 429
            it = catalog.load().get(ref)
            s = session.peek(request.args.get("sid", "")) if request.args.get("sid") else None
            meta = it or (s.seen.get(ref) if s else None)
            if not meta:
                return jsonify(error="Unknown dataset"), 404
            try:
                return jsonify(handbook=handbooks.generate(ref, meta))
            except Exception as e:  # model or network failure
                return jsonify(error=f"Could not write a handbook: {str(e)[:200]}"), 502
        return jsonify(error="No handbook yet", can_generate=handbooks.can_generate()), 404

    @app.get("/api/handbook.md")
    def handbook_md():
        ref = request.args.get("ref", "")
        p = handbooks._path(ref)
        if not handbooks.get(ref):
            abort(404)
        return send_file(p, mimetype="text/markdown", as_attachment=True, download_name=f"{handbooks.slug(ref)}-SKILL.md")

    @app.get("/api/handbook.toml")
    def handbook_toml():
        hb = handbooks.get(request.args.get("ref", ""))
        if not hb:
            abort(404)
        return Response(handbooks.to_llmfind_toml(hb), mimetype="application/toml",
                        headers={"Content-Disposition": f"attachment; filename={handbooks.slug(hb['ref'])}.toml"})

    @app.post("/api/demo/<demo_id>/load")
    def demo_load(demo_id):
        """Start a live session at the end state of a recorded demo, so the viewer can keep asking.

        Inline demo layers are saved to this server's layer store (so GeoLibre can load them by URL);
        the response maps recorded layer ids to the new descriptors for the replay."""
        if not re.fullmatch(r"[a-z0-9_-]{1,40}", demo_id):
            abort(404)
        p = STATIC_DIR / "demos" / f"{demo_id}.json"
        if not p.exists():
            abort(404)
        demo = json.loads(p.read_text(encoding="utf-8"))
        layer_map = {}
        for e in (ev for st in demo["steps"] for ev in st.get("events", []) if ev["type"] == "layer"):
            d = e["layer"]
            if d.get("kind") == "geojson" and d["id"] in demo.get("layers", {}) and d["id"] not in layer_map:
                layer_map[d["id"]] = session.save_layer(demo["layers"][d["id"]], d["title"], d.get("source", ""), d.get("style", "default"))
        fs = demo["final_state"]
        s = session.get(None)
        s.graph, s.scope, s.picks, s.methods = fs["graph"], fs["scope"] or {}, fs["picks"], fs["methods"]
        s.next_steps = fs.get("next_steps", [])
        s.studies = studies.restore(fs.get('studies', []))
        s.prev_response_id, s.model, s.turns = fs.get("prev_response_id"), fs.get("model"), 1
        s.citations = set()
        # Recordings are trusted server files, unlike browser restore bodies.
        for rid, result in list(fs.get('refines', {}).items())[-10:]:
            result['checks'] = {int(i): c for i, c in result['checks'].items()}
            s.refines[rid] = result
        s.layers = [layer_map.get(l["id"], l) for l in fs.get("layers", [])]
        for p_ in s.picks:  # make the demo's sources count as already seen
            s.seen[p_["ref"]] = p_.get("meta") or {}
        return jsonify(sid=s.sid, layers=layer_map)

    watch.register(app, _check_code, _allow_turn)
    return app


def _extract_text(name: str, raw: bytes) -> str:
    low = name.lower()
    if low.endswith(".pdf"):
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(raw))
            return "\n".join((p.extract_text() or "") for p in reader.pages[:40])
        except Exception as e:
            raise ValueError(f"Could not read this PDF ({type(e).__name__})")
    if low.endswith(".docx"):
        import docx
        try:
            d = docx.Document(io.BytesIO(raw))
            return "\n".join(p.text for p in d.paragraphs)
        except Exception as e:
            raise ValueError(f"Could not read this Word file ({type(e).__name__})")
    if low.endswith((".txt", ".md", ".rtf", ".tex")):
        return raw.decode("utf-8", errors="ignore")
    raise ValueError("Use a PDF, DOCX, TXT or MD file")


def _graphml(g: dict, scope: dict) -> str:
    """GraphML with the attribute names Research Architect reads (label, description, data_coverage, rationale)."""
    keys = [("label", "node"), ("description", "node"), ("role", "node"), ("observable", "node"), ("core", "node"),
            ("data_coverage", "node"), ("rationale", "edge")]
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">']
    for k, dom in keys:
        out.append(f'  <key id="{k}" for="{dom}" attr.name="{k}" attr.type="string"/>')
    out.append('  <key id="question" for="graph" attr.name="question" attr.type="string"/>')
    out.append('  <key id="scope" for="graph" attr.name="scope" attr.type="string"/>')
    out.append('  <graph id="G" edgedefault="directed">')
    out.append(f'    <data key="question">{escape(g.get("question", ""))}</data>')
    out.append(f'    <data key="scope">{escape(json.dumps(scope or {}))}</data>')
    for n in g["nodes"]:
        out.append(f'    <node id="{escape(n["id"])}">')
        vals = {"label": n["label"], "description": n.get("observable", ""), "role": n.get("role", ""),
                "observable": n.get("observable", ""), "core": str(bool(n.get("core"))).lower(),
                "data_coverage": n.get("data_coverage", "uncovered")}
        for k, v in vals.items():
            out.append(f'      <data key="{k}">{escape(str(v))}</data>')
        out.append("    </node>")
    for i, e in enumerate(g["edges"]):
        out.append(f'    <edge id="e{i}" source="{escape(e["source"])}" target="{escape(e["target"])}">'
                   f'<data key="rationale">{escape(e.get("note", ""))}</data></edge>')
    out.append("  </graph>")
    out.append("</graphml>")
    return "\n".join(out)


app = None
if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8770"))
    create_app().run(host="127.0.0.1", port=port, threaded=True, debug=False)
