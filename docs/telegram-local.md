# Owl Telegram transport

Owl hosts the single private Bot API and the multiplexed Hermes gateway.
Do not expose the local API over the LAN, route it through a proxy, or
export the TDLib store. Bot tokens appear in URLs and directory names.
The service shares the trusted gateway UID; profiles are application
boundaries, not separate Unix security principals. Verify port ownership
and the `inet telegram_local` rules before allowing any local route.

## Provisioning

Use the Telegram application from https://my.telegram.org/apps, not a bot
token. Encrypt `nest::service::telegram_bot_api::api_id` and
`nest::service::telegram_bot_api::api_hash` separately as strings using
Nest eyaml with hidden terminal input. Never pass them as command arguments.
After config publication, add these encrypted keys and include
`nest::service::telegram_bot_api` in the private Owl `nest::classes` list
(unique merge). Start with **no routes**. Apply through Nest Bolt and verify
the service, loopback socket, firewall and empty routing object. Install the
matching Hermes adapter before assigning any bot. Check the effective cloud
policy preserves pending updates and the configured bot identities match.

## One profile at a time

1. Use `nest::service::telegram_bot_api::routes`, a map keyed by Owl
   instance name. Keep previously migrated entries. An absent entry selects
   cloud; `paused` rejects new route acquisition and `local` selects Owl.
   A change on disk does not stop an existing poller. Drain the selected
   consumer and in-flight sends before maintenance, pause independent
   senders and stop the old polling generation. Verify no other webhook,
   poller or sender owns the bot. If a shared gateway restart is needed,
   preserve all active work and pending queues. Never probe with getUpdates.
2. Follow https://core.telegram.org/bots/api#logout. Call cloud `logOut`
   once from a trusted token-aware client with logging disabled. Require
   a positive acknowledgement; resolve uncertainty before proceeding.
   Never use a negative offset or discard pending updates. Apply `local`,
   verify the per-ID spool, limits and configured roots, then start one
   consumer. Verify getMe, update continuity, replies, edits, voice, media
   and notification callbacks before changing another bot. Only use a
   dedicated authorized fixture chat for large transfers. Record sizes,
   hashes and acknowledgements, not tokens, paths or private content.
3. On failure, stop expansion. For cloud rollback drain the local queue,
   stop the consumer and pause senders, log out locally with acknowledgement
   and respect the cloud lockout (at least ten minutes after cloud logout)
   and any retry_after. Apply `paused` to reset managed limits before
   removing the entry. Restore a single cloud consumer and check continuity.
   Never automatically fall back or repeat an unconfirmed upload.

Hermes copies authorized files into `/var/spool/telegram-media` and removes
staged files after use. Tmpfiles ages out abandoned files after six hours
at the next cleanup. TDLib runs its storage optimizer for downloads; this
is not a hard quota. Monitor free space during transfers. Do not recursively
clean the state directory: it also contains session and update databases.
