# Hermes model policy

The Owl Hermes profiles use explicit primary-model assignments:

- Talon: `openai-codex/gpt-6.3-astra` (also used by Talon's Wizard and delegated children)
- Star: `openai-codex/gpt-6.3-astra`
- Quill: `copilot/gpt-6.1-terra` with `agent.reasoning_effort: max` and
  `model.api_mode: codex_responses`
- Beryl: `custom:llama-qwen/qwen-3.6`

Talon and Star inherit the shared hosted helper policy. Web extraction and title
generation use `openai-codex/gpt-6-luna`, as do Star's delegated children. Talon
overrides only the delegation model, inheriting the shared `openai-codex`
delegation provider. Both use canonical `gpt-6-luna` for compression fallback.
Puppet removes the merged compression section for these profiles so Hermes
selects the account default window, automatic native compaction and local
thresholds without a maximum-window alias or pinned limits. Quill explicitly uses
`copilot/gpt-6-luna` for its helper and delegation routes so its employer-owned
Copilot credential boundary remains intact. Helper and delegation routes use
each provider/model's default reasoning effort. Quill's main-route `max` setting
must not be copied into auxiliary or delegation configuration.

Beryl is deliberately isolated from the hosted GPT policy. Its per-instance
auxiliary and delegation overrides keep primary inference, compression, web
extraction, title generation, and delegated children entirely on
`custom:llama-qwen/qwen-3.6`. New local-only profiles must set every auxiliary
and delegation override rather than inheriting the application defaults.

The deployed Hermes source follows the managed `nest` branch or its temporary
source-managed commit pin. Apply changes with the normal Puppet control-repo
deployment, then run Puppet on `owl`. Existing sessions can retain the model
selected when they started, so restart or switch each affected gateway only
after confirming there is no active turn.

After deployment, read both managed and effective configuration for Talon,
Star, and Quill. Verify the primary provider/model pair, all four helper and
delegation routes, Quill's Responses API mode and main-route max reasoning,
and the absence of helper/delegation reasoning overrides. Run a new-session
primary canary for each affected profile and at least one real hosted helper or
delegated-child canary. Confirm Telegram and dashboard continuity. For Quill,
also prove that its provider remains Copilot and no personal Codex credential
pool is inherited.

## Rollback

Use source rollback plus the normal deploy/apply sequence; do not rely on a
profile-local overlay. A primary-only rollback must keep provider and credential
boundaries unchanged and keep the Wizard and delegation aligned for
Talon. Roll back only the affected helper routes; Talon's delegation model is
independent of its auxiliary helpers. Retain provider-default reasoning and
keep Beryl's local routes unchanged in every rollback.
