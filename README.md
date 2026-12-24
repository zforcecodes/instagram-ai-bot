# ZForce Cricket Result Publisher

This workflow checks Cricsheet's recent men's match data once a day for the
India vs Sri Lanka 2nd T20I played on 24 December 2026. When Cricsheet includes
a completed result, it creates a 1080 x 1080 result graphic with the ZForce
logo and publishes it once to the connected Instagram Business account.

It does not scrape Cricbuzz. Cricsheet is the free post-match data source used
instead; its result availability can lag behind the game.

The result and scorecard are taken from Cricsheet data; the workflow does not
use an AI model to invent match facts. The post caption and graphic credit
Cricsheet under the Open Data Commons Attribution License.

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
4. Keep the repository public. Meta must be able to fetch the generated JPEG
   from its raw GitHub URL.
5. Renew the system-user access token if Meta says it is expiring; the workflow
   does not refresh tokens automatically. The publisher uses Meta's
   `graph.facebook.com` API host for Unified Login.

## Test Instagram publishing

The manual **Instagram Test Post** workflow publishes the repository logo with
a clear `TEST POST` caption. This is a real, visible post on @thezforce, not a
dry run. It only runs from `main` when `confirm_public_post` is checked.

The development-mode test token is for the tester account. Meta requires App
Review for advanced access to live Instagram data; production onboarding also
requires an HTTPS redirect URL and a webhook endpoint.

The scheduled workflow checks at 00:30 UTC daily (06:00 India Standard Time).
Cricsheet is a post-match data source, not a live feed, so the result may appear
later than 24 hours after the game. GitHub scheduled runs can also be delayed.
GitHub may disable scheduled workflows in public repositories after 60 days
without repository activity.
The workflow records successful publication so it does not intentionally post
the same match again.

To test the local result parsing and image rendering:

```text
python -m unittest discover -s tests
```
