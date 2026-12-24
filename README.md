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

1. Connect the Instagram Business account to a Facebook Page and create/configure
   a Meta app for Instagram content publishing using Facebook Login.
2. Add these repository Actions secrets under **Settings > Secrets and
   variables > Actions**:
   - `INSTAGRAM_USER_ID`: the Instagram professional account ID.
   - `INSTAGRAM_ACCESS_TOKEN`: a Facebook Page access token with the
     `instagram_basic`, `instagram_content_publish`, and `pages_read_engagement`
     permissions.
3. Keep the repository public. Meta must be able to fetch the generated JPEG
   from its raw GitHub URL.
4. Ensure the connected Page has completed any required Page Publishing
   Authorization.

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
