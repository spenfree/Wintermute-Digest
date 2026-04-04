#!/usr/bin/env python3
"""
Wintermute Digest — AI-curated daily news briefing with adaptive feedback loop.

Fetches articles from 20+ RSS feeds and The Guardian API, scores them with Claude,
selects the best stories based on your interest profile and feedback history, and
sends a formatted HTML digest email via Mailgun.

See SETUP.md for configuration instructions.
"""
import os, re, sys, json, logging, hashlib, datetime, csv, io, requests, feedparser, anthropic
from urllib.parse import urlencode

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", handlers=[logging.StreamHandler(sys.stdout)])
log = logging.getLogger(__name__)

# =============================================================================
# CONFIGURATION — Fill in your own API keys and URLs
# =============================================================================
GUARDIAN_API_KEY  = os.environ.get("GUARDIAN_API_KEY", "YOUR_GUARDIAN_API_KEY")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "YOUR_ANTHROPIC_API_KEY")
MAILGUN_API_KEY   = os.environ.get("MAILGUN_API_KEY", "YOUR_MAILGUN_API_KEY")
MAILGUN_DOMAIN    = os.environ.get("MAILGUN_DOMAIN", "YOUR_MAILGUN_DOMAIN")
RECIPIENT_EMAIL   = os.environ.get("RECIPIENT_EMAIL", "you@example.com")
RECIPIENT_NAME    = os.environ.get("RECIPIENT_NAME", "Your Name")
SENDER_EMAIL      = "Wintermute Digest <mailgun@{}>".format(MAILGUN_DOMAIN)
STORIES_PER_DIGEST = 20

# Feedback loop (leave empty to disable — digest works without it)
FEEDBACK_WEBHOOK_URL = os.environ.get("FEEDBACK_WEBHOOK_URL", "")
FEEDBACK_CSV_URL     = os.environ.get("FEEDBACK_CSV_URL", "")

# =============================================================================
# RSS FEEDS — Add, remove, or replace with your preferred sources
# =============================================================================
RSS_FEEDS = {
    # --- Major wire / world news ---
    "BBC World":       "https://feeds.bbci.co.uk/news/world/rss.xml",
    "BBC Technology":  "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "NPR News":        "https://feeds.npr.org/1001/rss.xml",
    "Al Jazeera":      "https://www.aljazeera.com/xml/rss/all.xml",

    # --- Technology & Science ---
    "Ars Technica":    "https://feeds.arstechnica.com/arstechnica/index",
    "MIT Tech Review": "https://www.technologyreview.com/feed/",
    "Wired":           "https://www.wired.com/feed/rss",
    "Science Daily":   "https://www.sciencedaily.com/rss/all.xml",
    "Quanta Magazine": "https://www.quantamagazine.org/feed/",
    "Rest of World":   "https://restofworld.org/feed/latest",

    # --- Geopolitics & Policy ---
    "The Economist Leaders":     "https://www.economist.com/leaders/rss.xml",
    "The Economist Intl":        "https://www.economist.com/international/rss.xml",
    "The Economist Finance":     "https://www.economist.com/finance-and-economics/rss.xml",
    "Foreign Policy":  "https://foreignpolicy.com/feed/",
    "Foreign Affairs": "https://www.foreignaffairs.com/rss.xml",
    "Stratfor":        "https://worldview.stratfor.com/rss.xml",
    "Defense One":     "https://www.defenseone.com/rss/all/",

    # --- Long-form & Analysis ---
    "The Atlantic":    "https://feeds.feedburner.com/TheAtlantic",
    "Semafor":         "https://www.semafor.com/rss.xml",
    "Noema Magazine":  "https://www.noemamag.com/feed/",

    # --- Regional ---
    "Texas Monthly":   "https://www.texasmonthly.com/feed/",
}

# Set to a source name to guarantee one article from it every digest (or "" to disable)
RESERVED_SOURCE = "Stratfor"

# Guardian API sections to fetch (free API key required)
GUARDIAN_SECTIONS = ["world", "technology", "science", "politics", "us-news", "environment"]

# =============================================================================
# SOURCE BIAS DATABASE — Approximate political lean for transparency
# Scale: -5 (far left) to +5 (far right), 0 = center
# =============================================================================
SOURCE_BIAS_DB = {
    "BBC World": {"score": -1.0, "label": "Center-Left"},
    "BBC Technology": {"score": -1.0, "label": "Center-Left"},
    "NPR News": {"score": -1.5, "label": "Center-Left"},
    "Ars Technica": {"score": -1.0, "label": "Center-Left"},
    "MIT Tech Review": {"score": 0.0, "label": "Center"},
    "Wired": {"score": -1.0, "label": "Center-Left"},
    "Texas Monthly": {"score": 0.0, "label": "Center"},
    "The Economist Leaders": {"score": 1.0, "label": "Center-Right"},
    "The Economist Intl": {"score": 1.0, "label": "Center-Right"},
    "The Economist Finance": {"score": 1.0, "label": "Center-Right"},
    "Foreign Policy": {"score": -0.5, "label": "Center"},
    "Foreign Affairs": {"score": 0.0, "label": "Center"},
    "Al Jazeera": {"score": -1.5, "label": "Center-Left"},
    "Science Daily": {"score": 0.0, "label": "Neutral / Scientific"},
    "The Atlantic": {"score": -1.5, "label": "Center-Left"},
    "Stratfor": {"score": 0.0, "label": "Center"},
    "Defense One": {"score": 0.5, "label": "Center"},
    "Rest of World": {"score": -0.5, "label": "Center"},
    "Quanta Magazine": {"score": 0.0, "label": "Neutral / Scientific"},
    "Semafor": {"score": 0.0, "label": "Center"},
    "Noema Magazine": {"score": 0.0, "label": "Center"},
    "The Guardian": {"score": -2.5, "label": "Left"},
}

# =============================================================================
# INTEREST PROFILE — Customize this to match YOUR reading preferences
# This is passed directly to Claude as instructions for scoring articles
# =============================================================================
INTEREST_PROFILE = """
HIGH PRIORITY (relevance 7-10): international affairs/geopolitics, politics as hard news, technology/AI, space exploration, major science discoveries.
MEDIUM PRIORITY (relevance 4-7): business/economics with broad impact, remarkable human interest (NOT celebrity), Texas/regional with national implications, environment/energy policy.
LOW PRIORITY/SKIP (relevance 1-4): celebrity, entertainment, sports (unless historic), crime without policy angle, pure opinion, clickbait.
Quality standards: journalistic rigor, clear sourcing, news analysis over opinion, global/national significance.
"""

# =============================================================================
# CORE LOGIC — You probably don't need to change anything below this line
# =============================================================================

def strip_html(t): return re.sub(r"<[^>]+>", "", t or "").strip()
def make_id(src, title): return hashlib.md5("{}:{}".format(src, title).encode()).hexdigest()[:12]

def fetch_rss():
    arts = []
    for name, url in RSS_FEEDS.items():
        try:
            feed = feedparser.parse(url)
            for e in feed.entries[:12]:
                title = strip_html(getattr(e, "title", "")).strip()
                link  = getattr(e, "link", "").strip()
                summ  = strip_html(getattr(e, "summary", "") or getattr(e, "description", ""))[:500]
                if title and link:
                    arts.append({"id": make_id(name, title), "source": name, "title": title, "url": link, "summary": summ})
            log.info("RSS [{}]: {} articles".format(name, min(len(feed.entries),12)))
        except Exception as ex:
            log.warning("RSS failed {}: {}".format(name, ex))
    return arts

def fetch_guardian():
    arts = []
    for sec in GUARDIAN_SECTIONS:
        try:
            r = requests.get("https://content.guardianapis.com/search", params={"api-key": GUARDIAN_API_KEY, "section": sec, "show-fields": "trailText,headline", "page-size": 10, "order-by": "newest"}, timeout=10)
            for item in r.json().get("response", {}).get("results", []):
                title = (item.get("fields", {}).get("headline") or item.get("webTitle", "")).strip()
                summ  = strip_html(item.get("fields", {}).get("trailText", ""))[:500]
                link  = item.get("webUrl", "")
                if title and link:
                    arts.append({"id": make_id("The Guardian", title), "source": "The Guardian", "title": title, "url": link, "summary": summ})
        except Exception as ex:
            log.warning("Guardian {} failed: {}".format(sec, ex))
    return arts

def load_feedback():
    if not FEEDBACK_CSV_URL: return []
    try:
        r = requests.get(FEEDBACK_CSV_URL, timeout=10); r.raise_for_status()
        rows = []
        reader = csv.reader(io.StringIO(r.text))
        next(reader, None)
        for p in reader:
            if len(p) >= 4:
                rows.append({"timestamp": p[0], "article_id": p[1], "rating": p[2], "source": p[3],
                    "category": p[4] if len(p) > 4 else "", "title": p[5] if len(p) > 5 else "",
                    "source_bias_score": p[6] if len(p) > 6 else "", "bucket": p[7] if len(p) > 7 else ""})
        return rows
    except: return []

def feedback_context(history):
    if not history: return "No feedback history yet."
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    src = {}; cat = {}; liked = 0; disliked = 0
    for f in history:
        base = 1 if f["rating"] == "up" else -1
        if f["rating"] == "up": liked += 1
        else: disliked += 1
        try:
            ts = datetime.datetime.fromisoformat(f["timestamp"].replace("Z", "+00:00")).replace(tzinfo=None)
            age = (now - ts).days
        except: age = 999
        if age <= 7: weight = 2.0
        elif age <= 30: weight = 1.5
        else: weight = 1.0
        w = base * weight
        if f.get("source"): src[f["source"]] = src.get(f["source"], 0) + w
        if f.get("category"): cat[f["category"]] = cat.get(f["category"], 0) + w
    lines = ["Source affinities ({} total ratings):".format(liked + disliked)]
    if src: lines.append("  " + ", ".join("{}: {:+.0f}".format(s, v) for s, v in sorted(src.items(), key=lambda x: -x[1])))
    lines.append("Preferred topics:")
    if cat: lines.append("  " + ", ".join("{}: {:+.0f}".format(c, v) for c, v in sorted(cat.items(), key=lambda x: -x[1])))
    lines.append("Overall: {} liked, {} disliked".format(liked, disliked))
    return "\n".join(lines)

def score_articles(articles, fb_ctx):
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    seen = set(); unique = []
    for a in articles:
        k = a["title"].lower()[:60]
        if k not in seen: seen.add(k); unique.append(a)
    scores = {}
    for start in range(0, len(unique), 40):
        batch = unique[start:start+40]
        txt = "".join("\n{}. [{}] {}\n   {}\n".format(i, a['source'], a['title'], a.get('summary','')[:200]) for i, a in enumerate(batch))
        prompt = "Score news articles for {name}'s digest.\nINTEREST PROFILE:\n{profile}\nFEEDBACK:\n{fb}\nSOURCE AFFINITY: Weight source preference as a significant scoring factor. Articles from positively-rated sources should receive a relevance bonus of up to +2. Articles from negatively-rated sources should receive a relevance penalty of up to -2. This should influence but not dominate — a great article from a disliked source can still score well.\nARTICLES:{arts}\nReturn ONLY a JSON array (no markdown):\n[{{\"index\":0,\"relevance\":8,\"quality\":7,\"sensationalism\":2,\"bias_score\":-1.5,\"bias_label\":\"Center-Left\",\"category\":\"international\",\"is_serendipity\":false,\"summary\":\"4-5 sentence briefing on what the article covers and why it matters.\"}},...]\ncategory: international|politics|technology|ai|space|human_interest|business|science|regional|other\nFor each article, write a 4-5 sentence summary that briefs the reader on what happened, why it matters, and any key context. Write in a concise, informative tone.".format(name=RECIPIENT_NAME, profile=INTEREST_PROFILE, fb=fb_ctx, arts=txt)
        try:
            resp = client.messages.create(model="claude-haiku-4-5-20251001", max_tokens=8000, messages=[{"role":"user","content":prompt}])
            raw = re.sub(r"^```json\s*|\s*```$", "", resp.content[0].text.strip())
            for s in json.loads(raw):
                idx = start + s["index"]
                if idx < len(unique): scores[unique[idx]["id"]] = s
        except Exception as ex:
            log.error("Scoring error: {}".format(ex))
            for a in batch: scores[a["id"]] = {"relevance":5,"quality":5,"sensationalism":5,"bias_score":0.0,"bias_label":"Unknown","category":"other","is_serendipity":False}
    result = []
    for a in unique:
        s = scores.get(a["id"], {}); sb = SOURCE_BIAS_DB.get(a["source"], {"score":0.0,"label":"Unknown"})
        summary = s.get("summary", a.get("summary", ""))
        result.append({**a, "summary": summary, "relevance":s.get("relevance",5), "quality":s.get("quality",5), "sensationalism":s.get("sensationalism",5), "bias_score":s.get("bias_score",sb["score"]), "bias_label":s.get("bias_label",sb["label"]), "category":s.get("category","other"), "is_serendipity":s.get("is_serendipity",False)})
    return result

def select_stories(scored, count=10):
    for a in scored: a["combined"] = a["relevance"]*0.55 + a["quality"]*0.35 - a["sensationalism"]*0.10
    filtered = sorted([a for a in scored if a["quality"]>=4 and a["sensationalism"]<=8], key=lambda x: -x["combined"])
    selected = []; used = set()
    # Reserve best article from reserved source (if configured)
    if RESERVED_SOURCE:
        reserved = sorted([a for a in scored if a["source"] == RESERVED_SOURCE], key=lambda x: -x.get("combined", 0))
        if reserved:
            best = reserved[0]; best["bucket"] = "{} Brief".format(RESERVED_SOURCE); selected.append(best); used.add(best["id"])
    # Fill remaining slots from other sources
    en, tn = round(count*0.7), round(count*0.2); sn = count - en - tn
    src_used = set()
    for a in filtered:
        if len(selected) >= en + (1 if RESERVED_SOURCE else 0): break
        if a["id"] not in used and a["source"] not in src_used: a["bucket"]="Your Picks"; selected.append(a); src_used.add(a["source"]); used.add(a["id"])
    for a in [x for x in filtered if x["source"] not in src_used and x["id"] not in used][:tn]: a["bucket"]="On the Radar"; selected.append(a); src_used.add(a["source"]); used.add(a["id"])
    sp = [a for a in scored if a.get("is_serendipity") and a["source"] not in src_used and a["id"] not in used] or sorted([a for a in filtered if a["source"] not in src_used and a["id"] not in used], key=lambda x: x["relevance"])
    for a in sp[:sn]: a["bucket"]="Wildcard"; selected.append(a)
    return selected

def bias_color(s):
    if s<=-3: return "#2563EB"
    if s<=-1.5: return "#60A5FA"
    if s<=1.5: return "#6B7280"
    if s<=3: return "#F97316"
    return "#DC2626"

CAT_EM = {"international":"🌍","politics":"🏛️","technology":"💻","ai":"🤖","space":"🚀","human_interest":"❤️","business":"📈","science":"🔬","regional":"📍","other":"📰"}
BUCKET_META = {
    "{} Brief".format(RESERVED_SOURCE): {"color":"#8B0000","desc":"Geopolitical intelligence — reserved slot"} if RESERVED_SOURCE else {},
    "Your Picks":{"color":"#1E3A5F","desc":"Curated for your interests"},
    "On the Radar":{"color":"#2D6A4F","desc":"Rising signal across quality sources"},
    "Wildcard":{"color":"#6D3A7D","desc":"Outside the usual pattern — testing assumptions"},
}

def feedback_url(a, rating):
    if not FEEDBACK_WEBHOOK_URL: return a["url"]
    return "{}?{}".format(FEEDBACK_WEBHOOK_URL, urlencode({
        "id": a["id"], "rating": rating, "source": a["source"],
        "category": a.get("category", "other"), "title": a["title"],
        "source_bias_score": a.get("bias_score", 0),
        "bucket": a.get("bucket", ""), "url": a["url"]
    }))

def build_article_row(s):
    bc = bias_color(s.get("bias_score",0))
    q = min(max(int(s.get("quality",5)),1),10)
    qs = "●"*min(q,5)+"○"*(5-min(q,5))
    sm = (s.get("summary","") or "")
    cat = s.get("category","other")
    cat_em = CAT_EM.get(cat,"📰")
    cat_label = cat.replace("_"," ").title()
    bias_score = s.get("bias_score",0)
    bias_label = s.get("bias_label","")
    url = s["url"]
    title = s["title"]
    source = s["source"].upper()
    url_up = feedback_url(s, "up")
    url_down = feedback_url(s, "down")

    summary_html = ""
    if sm:
        summary_html = '<div style="font-size:13px;color:#4B5563;line-height:1.55;margin-bottom:8px;">{}</div>'.format(sm)

    return (
        '<tr><td style="padding:14px 0;border-bottom:1px solid #F3F4F6;">'
        '<table width="100%" cellpadding="0" cellspacing="0" border="0"><tr><td>'
        '<table cellpadding="0" cellspacing="0" border="0" style="margin-bottom:5px;"><tr>'
        '<td style="font-size:11px;color:#6B7280;font-weight:700;padding-right:10px;">{source}</td>'
        '<td style="font-size:11px;color:#9CA3AF;padding-right:10px;">{cat_em}&nbsp;{cat_label}</td>'
        '<td style="font-size:11px;color:{bc};font-weight:600;">{bias_score:+.1f}&nbsp;{bias_label}</td>'
        '</tr></table>'
        '<div style="margin-bottom:6px;">'
        '<a href="{url}" style="font-size:16px;font-weight:700;color:#111827;text-decoration:none;line-height:1.45;">{title}</a>'
        '</div>'
        '{summary_html}'
        '<table cellpadding="0" cellspacing="0" border="0"><tr>'
        '<td style="padding-right:12px;font-size:10px;color:#9CA3AF;">Quality:&nbsp;<span style="color:#F59E0B;letter-spacing:-1px;">{qs}</span></td>'
        '<td style="padding-right:6px;"><a href="{url_up}" style="font-size:20px;text-decoration:none;">&#128077;</a></td>'
        '<td style="padding-right:12px;"><a href="{url_down}" style="font-size:20px;text-decoration:none;">&#128078;</a></td>'
        '<td><a href="{url}" style="font-size:12px;color:#2563EB;text-decoration:none;font-weight:600;">Read&nbsp;&#8594;</a></td>'
        '</tr></table>'
        '</td></tr></table></td></tr>'
    ).format(
        source=source, cat_em=cat_em, cat_label=cat_label, bc=bc,
        bias_score=bias_score, bias_label=bias_label,
        url=url, title=title, summary_html=summary_html,
        qs=qs, url_up=url_up, url_down=url_down
    )

def build_email(stories):
    today = datetime.date.today().strftime("%A, %B %d, %Y")
    bucket_order = []
    if RESERVED_SOURCE: bucket_order.append("{} Brief".format(RESERVED_SOURCE))
    bucket_order.extend(["Your Picks", "On the Radar", "Wildcard"])
    buckets = {b: [] for b in bucket_order}
    for s in stories: buckets.get(s.get("bucket","Your Picks"), buckets["Your Picks"]).append(s)
    body = ""
    for bn in bucket_order:
        bs = buckets[bn]
        if not bs: continue
        m = BUCKET_META.get(bn, {"color":"#6B7280","desc":""})
        body += (
            '<tr><td style="padding:24px 0 8px 0;">'
            '<table width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            '<td style="border-left:4px solid {color};padding-left:12px;">'
            '<span style="font-size:12px;font-weight:700;color:{color};text-transform:uppercase;letter-spacing:1.5px;">{bn}</span><br>'
            '<span style="font-size:11px;color:#9CA3AF;">{desc}</span>'
            '</td></tr></table></td></tr>'
        ).format(color=m["color"], bn=bn, desc=m["desc"])
        for s in bs:
            body += build_article_row(s)

    num_sources = len(set(s["source"] for s in stories))
    header = (
        '<tr><td style="background:#111827;padding:28px 32px;">'
        '<div style="color:#F9FAFB;font-size:24px;font-weight:700;letter-spacing:-0.5px;">Wintermute Digest</div>'
        '<div style="color:#9CA3AF;font-size:13px;margin-top:5px;">{today}&nbsp;&nbsp;&middot;&nbsp;&nbsp;{n} stories&nbsp;&nbsp;&middot;&nbsp;&nbsp;{ns} sources</div>'
        '</td></tr>'
    ).format(today=today, n=len(stories), ns=num_sources)

    footer = (
        '<tr><td style="background:#F3F4F6;padding:20px 32px;border-top:1px solid #E5E7EB;">'
        '<p style="margin:0;font-size:11px;color:#9CA3AF;line-height:1.7;">'
        '&#128077; found it valuable? That trains tomorrow\'s picks.&nbsp;&nbsp;&#128078; skip it?&nbsp;Same deal.<br>'
        'Bias: &minus;5 far left &rarr; 0 center &rarr; +5 far right&nbsp;&middot;&nbsp;Quality &bull;&bull;&bull;&bull;&bull; = editorial rigor<br>'
        '<span style="color:#D1D5DB;">Wintermute&nbsp;&middot;&nbsp;Built for {name}</span>'
        '</p></td></tr>'
    ).format(name=RECIPIENT_NAME)

    return (
        '<!DOCTYPE html><html><head><meta charset="UTF-8"></head>'
        '<body style="margin:0;padding:0;background:#F9FAFB;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,sans-serif;">'
        '<table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#F9FAFB;">'
        '<tr><td align="center" style="padding:20px 16px;">'
        '<table width="600" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;background:#FFFFFF;border-radius:12px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,0.08);">'
        '{header}'
        '<tr><td style="padding:8px 32px 28px 32px;">'
        '<table width="100%" cellpadding="0" cellspacing="0" border="0">{body}</table>'
        '</td></tr>'
        '{footer}'
        '</table></td></tr></table></body></html>'
    ).format(header=header, body=body, footer=footer)

def send_email(html):
    today = datetime.date.today().strftime("%A, %b %d")
    r = requests.post(
        "https://api.mailgun.net/v3/{}/messages".format(MAILGUN_DOMAIN),
        auth=("api", MAILGUN_API_KEY),
        data={"from": SENDER_EMAIL, "to": [RECIPIENT_EMAIL], "subject": "Wintermute Digest · {}".format(today), "html": html},
        timeout=30
    )
    if r.status_code == 200:
        log.info("Email sent to {}".format(RECIPIENT_EMAIL))
    else:
        raise RuntimeError("Mailgun error {}: {}".format(r.status_code, r.text))

def main():
    log.info("=== Wintermute Digest: {} ===".format(datetime.date.today().isoformat()))
    articles = fetch_rss() + fetch_guardian()
    log.info("Fetched {} candidate articles".format(len(articles)))
    if len(articles) < 5:
        log.error("Too few articles.")
        sys.exit(1)
    fb = load_feedback()
    fb_ctx = feedback_context(fb)
    scored = score_articles(articles, fb_ctx)
    selected = select_stories(scored, STORIES_PER_DIGEST)
    log.info("Selected stories:")
    for s in selected:
        log.info("  [{:12}] [{:20}] {}".format(s["bucket"], s["source"], s["title"][:65]))
    html = build_email(selected)
    send_email(html)
    log.info("=== Digest complete ===")

if __name__ == "__main__":
    main()
