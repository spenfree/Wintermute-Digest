# Wintermute Digest — Setup Guide

An AI-curated news digest that learns what you like. Fetches ~300 articles from 21 sources, scores them with Claude, picks the 21 best stories, and emails you a formatted briefing twice a day. Thumbs-up/down buttons in the email feed back into the next run, so it adapts to your preferences over time.

## What You Get

- A daily HTML email with 21 curated stories (20 picks + 1 reserved slot)
- Each story has a 4-5 sentence AI-generated summary
- Articles scored by relevance, quality, sensationalism, and political bias
- Feedback loop that learns which sources and topics you prefer
- Runs on your Windows machine via Task Scheduler (no server needed)

## Prerequisites

- **Windows 10/11** with Python 3.10+
- **API keys** (all free tiers are sufficient):
  - [Anthropic API key](https://console.anthropic.com/) — for article scoring with Claude
  - [Mailgun API key](https://www.mailgun.com/) — for sending emails
  - [Guardian API key](https://open-platform.theguardian.com/access/) — for Guardian articles
- **Google account** — for the feedback loop (optional but recommended)

## Step 1 — Install Python Dependencies

```powershell
pip install requests feedparser anthropic
```

## Step 2 — Get Your API Keys

### Anthropic (Claude)

1. Go to [console.anthropic.com](https://console.anthropic.com/)
2. Create an account and add billing (usage will be ~$0.50/day with Haiku)
3. Go to **API Keys** and create a new key
4. Save it — you'll need it in Step 4

### Mailgun

1. Sign up at [mailgun.com](https://www.mailgun.com/) (free tier: 100 emails/day)
2. You'll get a **sandbox domain** like `sandboxXXXXX.mailgun.org`
3. Go to **Sending > Domains > your sandbox domain > Authorized Recipients**
4. Add the email address you want to receive the digest at and verify it
5. Copy your **API key** from **Settings > API Security**
6. Note your **domain** (the `sandboxXXXXX.mailgun.org` string)

### The Guardian

1. Go to [open-platform.theguardian.com/access](https://open-platform.theguardian.com/access/)
2. Register for a developer key (instant, free)
3. Copy the API key from the confirmation email

## Step 3 — Set Up the Project Folder

```powershell
# Create the folder
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\Documents\Wintermute"

# Copy the files into it
Copy-Item news_digest.py "$env:USERPROFILE\Documents\Wintermute\"
Copy-Item run_digest.bat "$env:USERPROFILE\Documents\Wintermute\"
```

## Step 4 — Configure the Script

Open `news_digest.py` and fill in the configuration section at the top:

```python
GUARDIAN_API_KEY  = "your-guardian-api-key"
ANTHROPIC_API_KEY = "sk-ant-..."
MAILGUN_API_KEY   = "your-mailgun-api-key"
MAILGUN_DOMAIN    = "sandboxXXXXX.mailgun.org"
RECIPIENT_EMAIL   = "you@example.com"
RECIPIENT_NAME    = "Your Name"
```

Alternatively, set these as environment variables — the script checks `os.environ` first.

### Customize Your Interest Profile

Edit the `INTEREST_PROFILE` string to match your reading preferences. This is passed directly to Claude as instructions, so write it in plain English:

```python
INTEREST_PROFILE = """
HIGH PRIORITY (relevance 7-10): [your top interests]
MEDIUM PRIORITY (relevance 4-7): [secondary interests]
LOW PRIORITY/SKIP (relevance 1-4): [what to filter out]
Quality standards: [what you value in journalism]
"""
```

### Customize Sources

Add or remove entries in `RSS_FEEDS`. Each entry is `"Display Name": "feed_url"`. If you add a source, also add it to `SOURCE_BIAS_DB` with an approximate bias score.

To reserve a guaranteed slot for a source, set `RESERVED_SOURCE`:

```python
RESERVED_SOURCE = "Stratfor"  # or "" to disable
```

## Step 5 — Test Run

```powershell
python "$env:USERPROFILE\Documents\Wintermute\news_digest.py"
```

You should see output like:

```
[INFO] === Wintermute Digest: 2026-04-03 ===
[INFO] RSS [BBC World]: 12 articles
...
[INFO] Fetched 297 candidate articles
...
[INFO] Email sent to you@example.com
[INFO] === Digest complete ===
```

Check your inbox. If using a Mailgun sandbox domain, check spam too.

## Step 6 — Schedule It

Register a Windows Task Scheduler job to run automatically:

```powershell
$pythonPath = (where.exe python | Select-Object -First 1).Trim()
$scriptPath = "$env:USERPROFILE\Documents\Wintermute\news_digest.py"
$action = New-ScheduledTaskAction -Execute $pythonPath -Argument $scriptPath -WorkingDirectory "$env:USERPROFILE\Documents\Wintermute"
$trigger1 = New-ScheduledTaskTrigger -Daily -At "05:30AM"
$trigger2 = New-ScheduledTaskTrigger -Daily -At "05:30PM"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable
Register-ScheduledTask -TaskName "WintermuteDigest" -Action $action -Trigger @($trigger1, $trigger2) -Settings $settings -Force
```

Verify:

```powershell
Get-ScheduledTask -TaskName "WintermuteDigest" | Select-Object TaskName, State
# Should show: State = Ready
```

To run once a day instead, remove the `$trigger2` line and pass just `$trigger1` (without the `@()` array wrapper).

To manually trigger a run, double-click `run_digest.bat` — output goes to `digest_log.txt`.

## Step 7 — Set Up the Feedback Loop (Optional)

The feedback loop lets the digest learn from your clicks. Without it, the digest still works — it just doesn't adapt.

### 7a. Create a Google Sheet

1. Go to [Google Sheets](https://sheets.google.com) and create a new spreadsheet
2. Name it **Wintermute Feedback**
3. Rename the first sheet tab to **feedback**
4. In row 1, add these headers across columns A-H:

| A | B | C | D | E | F | G | H |
|---|---|---|---|---|---|---|---|
| timestamp | article_id | rating | source | category | title | source_bias_score | bucket |

### 7b. Publish as CSV

1. Go to **File > Share > Publish to web**
2. Select the **feedback** sheet and **Comma-separated values (.csv)** format
3. Click **Publish**
4. Copy the URL — this is your `FEEDBACK_CSV_URL`

### 7c. Create the Apps Script Webhook

1. In your spreadsheet, go to **Extensions > Apps Script**
2. Delete the default code and paste:

```javascript
function doGet(e) {
  var p = e.parameter;
  var ss = SpreadsheetApp.openById("YOUR_SPREADSHEET_ID");
  var sheet = ss.getSheetByName("feedback");
  sheet.appendRow([
    new Date().toISOString(),
    p.id || "",
    p.rating || "",
    p.source || "",
    p.category || "",
    p.title || "",
    p.source_bias_score || "",
    p.bucket || ""
  ]);
  var url = p.url || "https://google.com";
  if (url.indexOf("http") !== 0) url = "https://google.com";
  return HtmlService.createHtmlOutput(
    '<html><head><meta http-equiv="refresh" content="0;url=' + url + '"></head>' +
    '<body>Redirecting...</body></html>'
  );
}
```

3. Replace `YOUR_SPREADSHEET_ID` with your sheet's ID (the long string in the URL between `/d/` and `/edit`)
4. Click **Deploy > New deployment**
5. Select **Web app** as the type
6. Set **Execute as: Me** and **Who has access: Anyone**
7. Click **Deploy** and authorize when prompted
8. Copy the deployment URL — this is your `FEEDBACK_WEBHOOK_URL`

### 7d. Add URLs to the Script

```python
FEEDBACK_WEBHOOK_URL = "https://script.google.com/macros/s/.../exec"
FEEDBACK_CSV_URL     = "https://docs.google.com/spreadsheets/d/e/.../pub?output=csv"
```

### How It Works

When you click thumbs-up or thumbs-down in the email:
1. The click hits the Apps Script webhook
2. Your rating is logged to the Google Sheet
3. You're redirected to the article (seamless — one click does both)

On the next digest run:
1. The script fetches the sheet as CSV
2. Computes per-source affinity scores (recent feedback weighted more heavily)
3. Passes source preferences to Claude's scoring prompt
4. Articles from sources you consistently like get a boost; disliked sources get penalized

## Architecture

```
[21 RSS Feeds + Guardian API]
         |
    fetch ~300 articles
         |
    deduplicate by title
         |
    [Claude Haiku] scores each article:
      - relevance (0-10)
      - quality (0-10)
      - sensationalism (0-10)
      - political bias (-5 to +5)
      - category
      - 4-5 sentence summary
      - feedback history influences scoring
         |
    select top 21:
      - 1 reserved slot (Stratfor)
      - 14 "Your Picks" (best combined score, one per source)
      - 4 "On the Radar" (different sources)
      - 2 "Wildcard" (serendipity / low-relevance surprises)
         |
    build HTML email
         |
    send via Mailgun
         |
    [User clicks thumbs up/down]
         |
    [Google Apps Script] logs to Sheet
         |
    [Next run reads sheet] → loop
```

## Cost

- **Claude API**: ~$0.30-0.50/day (Haiku model, ~300 articles scored per run, 2 runs/day)
- **Mailgun**: Free tier covers 100 emails/day (you send 2)
- **Guardian API**: Free tier covers 500 requests/day (you use ~6)
- **Google Sheets**: Free

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `Too few articles` | Check internet connection; some RSS feeds may be temporarily down |
| `Mailgun error 401` | Check your Mailgun API key |
| `Mailgun error 400` | Recipient not authorized on sandbox domain — add them in Mailgun dashboard |
| Email in spam | Expected with sandbox domains; upgrade to a custom Mailgun domain to fix |
| `Scoring error` | Check your Anthropic API key and billing status |
| Feedback not working | Verify the Google Sheet is published to web and the Apps Script is deployed |
| Task doesn't run | Check Task Scheduler — the PC must be on and connected to the internet at the scheduled time |

## Customization Ideas

- **Change story count**: Edit `STORIES_PER_DIGEST` (default: 20, plus 1 reserved)
- **Add sources**: Add entries to `RSS_FEEDS` and `SOURCE_BIAS_DB`
- **Remove Guardian**: Delete the `fetch_guardian()` call in `main()` if you don't want Guardian articles
- **Change schedule**: Modify the Task Scheduler triggers
- **Different AI model**: Change `claude-haiku-4-5-20251001` in `score_articles()` to another Claude model (Sonnet for better summaries at higher cost)
- **Remove reserved slot**: Set `RESERVED_SOURCE = ""`
