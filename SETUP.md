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

## Surf log

`surf-log.md` is a plain text log of your sessions. Each entry has the date, spot, time,
how it went, your own words, and what the report and the forecast data said for those
hours. `rule-suggestions.md` compares the sessions with the rules in `spots.json` and
suggests changes once a few sessions agree. Nothing changes on its own.
`swell-angles.md` lists each spot's sessions with both swells' directions in degrees, and
sums up which directions and periods went with fun, ok and not fun sessions, to read a
Surfline forecast against.

Log a session with one line: spot, time, how it went, and anything else you want kept.
`VFW 7-8:30am, fun, Stretch` or `pleasure point yesterday 4pm, mushy, cole, vissla hood`.
Dates can be "yesterday", "saturday", "12/12" or left out for today; one time means a
90 minute session. Three ways to send it:

1. **Tell Claude**, in the surf-report chat.
2. **GitHub app**: Actions > Log a surf session > Run workflow, type the line, Run.
3. **iPhone Shortcut** (works with Siri: "Log surf"):
   1. On github.com: Settings > Developer settings > Fine-grained tokens > Generate.
      Repository access: only surf-report. Permissions: Actions, read and write.
   2. New Shortcut named **Log surf**:
      1. **Dictate Text** (or **Ask for Input**, Text).
      2. **Get Contents of URL**:
         `https://api.github.com/repos/ka-brian/surf-report/actions/workflows/log.yml/dispatches`
         Method POST. Headers: `Authorization` = `Bearer <your token>`,
         `Accept` = `application/vnd.github+json`. Request Body JSON:
         `ref` = `main`, and `inputs` (Dictionary) with `session` = the dictated text.
      3. (Optional) **Show Notification** "Logged".
   The entry shows up in `surf-log.md` about a minute later. If the line had no spot or
   time, the run fails and says what was missing (Actions tab).

Run it by hand: `python log_session.py "VFW 7am, fun, Stretch"`, then
`python suggest_rules.py` and `python swell_angles.py`. `python log_session.py --fill` looks up conditions for entries
added by hand (it works for sessions up to about 3 months back).
