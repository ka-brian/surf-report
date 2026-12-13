# Daily surf text

Every morning GitHub Actions runs `surf_report.py`, publishes the web page to
GitHub Pages, and writes `summary.txt` (the text message). An iPhone Shortcut
automation then fetches that text and sends it to the group chat.

- Page: `https://ka-brian.github.io/surf-report/` (dated copies: `/2026-12-11.html`)
- Text: `https://ka-brian.github.io/surf-report/summary.txt`
- Manual run: repo → Actions → Daily surf report → Run workflow

## One-time GitHub setup
After the first workflow run creates the `gh-pages` branch:
Settings → Pages → Source: "Deploy from a branch" → `gh-pages` / `(root)` → Save.

## iPhone Shortcut (Shortcuts app → Automation → + → Time of Day)
1. Time: 6:30 AM, Daily. Choose **Run Immediately** (not "Run After Confirmation").
2. New Blank Automation, then add these actions:
   1. **Get Contents of URL**: `https://ka-brian.github.io/surf-report/summary.txt`
   2. **Get Text from Input** (input: Contents of URL)
   3. **Current Date**
   4. **Format Date**: Date Format = Custom, `EEE MMM d` (gives e.g. `Fri Dec 11`)
   5. **If** Text **contains** Formatted Date
   6. Inside the If: **Send Message**: message = Text, recipient = the group chat.
      Expand the action and turn **Show When Run** off.
   7. (Optional) Otherwise: **Show Notification** "Surf report didn't update today".
3. Test it with the ▶ button before relying on it.

The date check means a failed run sends nothing instead of yesterday's report.

WhatsApp: Shortcuts can't send to WhatsApp without a tap. Add a second automation
using **Send Message via WhatsApp** (it opens WhatsApp prefilled; you tap send),
or forward the iMessage by hand.

## Notes
- GitHub disables scheduled workflows in public repos after 60 days with no repo
  activity and emails a warning first; re-enable it from the Actions tab.
- Your Mac's launchd job (`com.surfreport.daily`, PDF + Mac notification) still
  works independently. Unload it if you no longer want it:
  `launchctl unload ~/Library/LaunchAgents/com.surfreport.daily.plist`

## Session log

`sessions.json` keeps the sessions you surfed, each with your rating (1-5), notes and a
snapshot of what the report said for that spot and time. Each daily run publishes its data
as `YYYY-MM-DD.json` next to the page, which `log_session.py` reads:

    python log_session.py --date 2026-12-13 --spot nob --start 07:30 --end 09:00 --rating 4 --notes "clean"

`python review_sessions.py` lists sessions where your rating and the report disagree, as
hints for rule changes in spots.json.
