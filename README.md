# ZForce Cricket Result Publisher

This workflow checks CricketData's currentMatches endpoint once a day
for completed senior India international Tests, ODIs, and T20Is. It makes
two requests, at offsets 0 and 25, because the free API paginates recent
matches. It excludes
Under-19, A-team, and unfinished matches. Results played before
24 December 2026 are intentionally ignored.

When CricketData includes a completed result, the workflow overlays the teams
and score on the supplied ZForce live-score template and publishes each match
once to the connected Instagram Business account. Test scores retain separate
innings. GitHub records each publication's source ID, Instagram media ID,
time, and match signature; the signature prevents reposting a manually
published result if CricketData adds it later.

It does not scrape Cricbuzz. CricketData is the structured post-match data
source used instead. The free plan provides 100 API hits/day. The workflow
uses two hits per daily check. CricketData's currentMatches endpoint may
retain only recent completed matches, so a long interruption could miss older
results.

The same daily workflow also checks
`data/india-fixtures-2026-2027.json` for matches scheduled for the next
calendar day in India Standard Time. It creates one announcement per fixture
using the supplied ZForce template and records successful Instagram media IDs
in `state/published-prematches.json` to avoid duplicate posts. Fixture dates,
opponents, venues, and source links are transcribed from the user-provided
`India_Cricket_Matches_2026_2027.xlsx`; update the JSON calendar when fixtures
change or new confirmed dates become available. The workbook has no start
times, so announcements include the date and venue but not a kickoff time, and
the daily schedule cannot guarantee a precise 24-hour lead time.

The result and scorecard are taken from CricketData; the workflow does not
use an AI model to invent match facts. The post caption credits CricketData.

## Before automatic publishing

1. Configure the Meta app for Instagram API with Unified Login through
   Facebook Login for Business, and connect @thezforce as the professional
   account. The configuration must request `instagram_basic` and
   `instagram_content_publish`.
2. In **API setup with Unified login**, add @thezforce as an Instagram Tester
   and accept the invitation in Instagram under **Settings > Apps and
   websites > Tester Invites**. Then use **Generate access tokens** to create
   a test token. Meta shows the token only once; do not paste it into chat or
   commit it to the repository.
3. Add these repository Actions secrets under **Settings > Secrets and
   variables > Actions**:
   - `INSTAGRAM_USER_ID`: the Instagram professional account ID.
   - `INSTAGRAM_ACCESS_TOKEN`: a Business Integration System User access
     token with `instagram_basic` and `instagram_content_publish`.
   - `CRICKETDATA_API_KEY`: the CricketData API key. The free plan has
     100 hits/day; this workflow uses two hits per daily check.
4. Keep the repository public. Meta must be able to fetch the generated JPEG
   from its raw GitHub URL.
5. Renew the system-user access token if Meta says it is expiring; the workflow
   does not refresh tokens automatically. The publisher uses Meta's
   `graph.facebook.com` API host for Unified Login.
6. To receive an email when a post publishes or a workflow fails, enable
   Google's 2-Step Verification, create a Gmail App Password for
   `zforcesportz@gmail.com`, and add it as a repository Actions secret under
   **Settings > Secrets and variables > Actions**:
   - `SMTP_APP_PASSWORD`: its Google App Password (not the account password).
   Notifications are sent to `zforcesportz@gmail.com`. No email is sent on a
   normal run when there is no post and no workflow error.

## Test Instagram publishing

The manual **Instagram Test Post** workflow publishes a repository JPEG or PNG
with the supplied caption. This is a real, visible post on @thezforce, not a
dry run. It only runs from `main` when `confirm_public_post` is checked.

The development-mode test token is for the tester account. Meta requires App
Review for advanced access to live Instagram data; production onboarding also
requires an HTTPS redirect URL and a webhook endpoint.

The scheduled workflow checks at 00:30 UTC daily (06:00 India Standard Time).
CricketData is a post-match data source, not a live feed, so the result may appear
later than 24 hours after the game. GitHub scheduled runs can also be delayed.
GitHub may disable scheduled workflows in public repositories after 60 days
without repository activity.

To test the local result parsing and image rendering:

```text
python -m unittest discover -s tests
```
