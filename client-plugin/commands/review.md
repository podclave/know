---
description: Review stale facts in the know brain — re-confirm, update, or retire
argument-hint: [optional topic filter]
---
Walk me through the team **know** brain's stale facts$ARGUMENTS.

1. Call the `list` tool and collect the entries marked stale (optionally narrowed by
   my topic filter). If none, tell me the brain is fresh and stop.
2. For each stale fact, one at a time: show me its title, age, and content (use
   `recall` with the fact's title if I want the full text), then ask me to pick one:
   - **still true** → call `confirm` with the fact's id/title (re-stamps freshness
     under my name);
   - **changed** → ask me for the correction, `save` the corrected fact, then
     `supersede` the old one by id, noting what replaced it;
   - **obsolete** → `supersede` it by id;
   - **skip** → move on.
3. Never decide for me — every confirm/update/retire needs my explicit pick.
4. At the end, summarize what was confirmed/updated/retired/skipped.
