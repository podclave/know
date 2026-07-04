---
description: Check this machine's connection to the team know brain
---
Verify this machine's connection to the team **know** brain:

1. Call the `list` tool on the know connector. If it returns facts (or an empty-brain message), the connector is working — tell me it's connected.
2. If it errors or the tool isn't available, the plugin's **Brain connector URL** isn't set. Tell me to configure it via the know plugin's settings: it's the full `https://<brain-host>/mcp/<secret>/<my-name>/` URL (the URL is the credential — treat it like a password).
3. **Orient me:** call the `summary` tool and show me what this brain covers — the type groups, top tags, open disputes, and stale count. If the brain is empty, suggest `/know:ingest` to seed it from existing docs.

Then briefly remind me of what's available: the tools `recall`, `save`, `list`, `supersede`, `contradictions`, `resolve`, `confirm`, `summary`, `whatsnew`, `viewer` (returns the brain's browser graph URL), and the commands `/know:recall`, `/know:commit`, `/know:ingest`, `/know:whatsnew`, `/know:review`, `/know:contradictions`, `/know:resolve`. Note that you save durable facts only after I approve them (you propose, I pick), that you'll occasionally nudge me to commit learnings, and that each session starts with an ambient brain summary when the connection is configured.
