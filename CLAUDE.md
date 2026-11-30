# burnr8 — Advertising and SEO MCP Server

A FastMCP server with 115 tools: 66 Google Ads, 14 Meta Ads, 12 SEO intelligence, and 23 Reddit Ads tools.

## Setup

```bash
uv pip install burnr8
burnr8-setup          # Interactive wizard — prompts for credentials, saves to ~/.burnr8/.env
```

## Running

Registered globally in `~/.claude/.mcp.json`. Test manually:
```bash
PYTHONPATH=src .venv/bin/python -m burnr8.server
```

## Development

```bash
uv pip install -e ".[dev]"    # Install with dev deps
pytest tests/ -v              # Run tests
ruff check src/ tests/        # Lint
mypy src/burnr8/              # Strict type check
pip-audit                     # CVE scan
burnr8                        # Terminal dashboard (API usage + spend)
./scripts/ci-local.sh         # Run full CI pipeline locally before pushing
```

## Architecture

```
src/burnr8/
├── server.py       # FastMCP entry + resources + prompts
├── client.py       # GoogleAdsClient singleton (thread-safe, lazy init)
├── helpers.py      # run_gaql(), validators, micros↔dollars
├── errors.py       # @handle_google_ads_errors (catches + logs every tool call)
├── logging.py      # File logger + daily usage counter (~/.burnr8/logs/)
├── reports.py      # CSV export (save_report, get_storage_stats); ~/.burnr8/reports/; formula sanitization; 7-day auto-prune
├── dashboard.py    # Terminal dashboard (burnr8 command)
├── meta/           # Request-local Meta API client, media validation and management helpers
├── reddit/         # Reddit OAuth, account checks, previews and verified writes
├── seo/            # Google SEO clients and a crawler with public-address connections
└── tools/          # 19 modules, 115 exposed tools
```

## Google Ads Tool Categories (66 tools)

| Category | Tools | Key Operations |
|----------|-------|---------------|
| Accounts | 3 | list_accessible_accounts, get_account_info, get_api_usage |
| Campaigns | 5 | list/get/create/update + set_campaign_status |
| Ad Groups | 3 | list/create/update |
| Ads | 3 | list (with ad_strength), create RSA, set status |
| Keywords | 5 | list/add/remove/update + research_keywords |
| Negative Keywords | 4 | list/add (campaign + ad group level)/remove |
| Budgets | 4 | list/create/update + remove_orphan_budgets |
| Reporting | 5 | campaign/ad group/keyword perf, search terms, raw GAQL (all save CSV to ~/.burnr8/reports/) |
| Extensions | 6 | list account/campaign/ad-group assets; create account-level sitelinks; remove links |
| Conversions | 4 | list/get/create/update conversion actions (create covers web, upload, call and Google Play install/in-app purchase types) |
| Compound | 3 | quick_audit, launch_campaign, cleanup_wasted_spend |
| Adjustments | 11 | device bids, ad schedules, location targets, geo presence |
| Goals | 5 | conversion goals, campaign-level goal overrides |
| Competitive | 2 | impression share metrics, auction insights |

## Other Providers

- Meta tools cover account assets, paused Reels creation, inventory, Insights, previews, and verified status/budget changes.
- SEO tools cover Search Console, URL Inspection, sitemaps, PageSpeed/CrUX, public-site crawling, and paid/organic demand gaps. The crawler validates DNS when opening each connection and preserves the original TLS hostname.
- Reddit tools cover OAuth setup, reports, media/ad creation, budget/status changes and `reddit_get_pixel_health`. See [docs/reddit-ads.md](docs/reddit-ads.md). Pixel receipt is separate from campaign attribution.
- The setup wizard preserves existing provider credentials and settings, including `REDDIT_CAPI_ACCESS_TOKEN`, using an atomic 0600 update. Secret prompts are hidden. Provider clients do not follow redirects, and redact credentials from error metadata before truncating it.

## Common Workflows

- **Full audit**: Use `quick_audit` or `/project:audit` — pulls all data in one call
- **Fix wasted spend**: Use `cleanup_wasted_spend` then `add_negative_keywords`
- **Launch campaign**: Use `launch_campaign` — creates budget + campaign + ad group + keywords + RSA
- **Set up tracking**: Use `update_campaign` with `tracking_url_template`, `final_url_suffix`, and `url_custom_parameters`. Inherits: account → campaign → ad group → ad → keyword. Check `get_account_info` for account-level defaults.
- **Competitive analysis**: Use `get_competitive_metrics` for impression share, or `/project:competitors`
- **Check usage**: Use `get_api_usage` — shows ops count and version

## Safety

- Destructive tools require `confirm=true`: set_campaign_status, set_ad_status, remove_keyword, update_budget, remove_negative_keyword, remove_extension, remove_ad_schedule, remove_location_target, remove_orphan_budgets
- New campaigns always start PAUSED
- `run_gaql_query` is read-only escape hatch for any GAQL query
- All write tools require user approval via Claude Code permission rules

## Gotchas

- **GAQL metrics are not filterable**: `metrics.conversions = 0` in a WHERE clause will fail. Query without the filter and filter in Python.
- **Field masks need subfield paths**: For bidding strategies with targets (e.g. maximize_conversions), use `maximize_conversions.target_cpa_micros`, NOT bare `maximize_conversions`. The bare name sets all subfields to 0.
- **MAXIMIZE_CLICKS doesn't exist in API v23**: It's implemented via `target_spend` under the hood.
- **Device criteria may not exist**: Smart Bidding campaigns don't auto-create device criteria. `set_device_bid_adjustment` handles this by creating if missing.
- **Budget `explicitly_shared` matters**: Must be `False` for Maximize Conversions to work. `create_budget` and `launch_campaign` handle this.
- **`search_term_view` can't join `ad_group_criterion`**: These resources are incompatible in GAQL SELECT.
- **`conversion_action.tag_snippets` is not GAQL-selectable**: Don't include it in queries.
- **`end_hour=24` is valid**: Google Ads API uses 24 to mean end of day / midnight.
- **`tracking_url_template`**: Supported on campaigns, ad groups, ads, and keywords (read-only for keywords). Pass empty string `''` to clear in update operations. ValueTrack parameters like `{lpurl}`, `{campaignid}` are validated server-side by Google.
- **`url_custom_parameters`**: Accepted as `dict[str, str]` (e.g. `{"season": "winter"}`), converted to `CustomParameter` proto objects. Pass empty dict `{}` to clear in update operations. Keys map to `{_key}` tags in tracking URL templates.
- **`or` with empty collections**: `container.get("key") or default` silently drops empty lists/dicts/deques (they're falsy). Use `is None` checks.
- **v30 mutate pattern**: All mutate calls must use request objects via `build_mutate_request()` helper. `client.get_type()` returns a proto **instance**, not a class — direct kwargs were removed in SDK v30.
- **`campaign.start_date` / `campaign.end_date`**: Removed in newer API versions. Do not include in GAQL queries.
- **Enum names drift between API versions**: v23 has no `ConversionActionTypeEnum.STORE_VISIT` (its `STORE_VISITS` is read-only) and no plain `LEAD` category. Resolve only the member a call needs (`getattr`) instead of building whole maps, and test enum names against the installed library's real enums: `MockGoogleAdsClient` enums accept any name.
- **`conversion_action.most_recent_conversion_date`**: Not in v23 ("Unrecognized field").
- **GAQL rows name `type` fields `type_`**: `proto_to_dict` keys by the proto descriptor name, so any `.type` field (conversion action, device, ad group, ad, asset) arrives as `type_`. Conversions read both; other tools that read `get("type")` still get `None`.
- **Google Play conversion actions**: `GOOGLE_PLAY_DOWNLOAD` / `GOOGLE_PLAY_IN_APP_PURCHASE` need `app_id` and a linked Play account. Observed with `validate_only` on v23: installs reject `value_settings.always_use_default_value=false` (true is accepted); in-app purchases reject `always_use_default_value=true` (a `default_value` is accepted). A second action for the same app and type appears to fail on `app_id` with `request_error: UNKNOWN` ("The error code is not in this version").

## Bidding Strategies

create_campaign and update_campaign support all 9 strategies: MANUAL_CPC, MANUAL_CPM, MAXIMIZE_CLICKS, MAXIMIZE_CONVERSIONS, MAXIMIZE_CONVERSION_VALUE, TARGET_CPA, TARGET_ROAS, TARGET_IMPRESSION_SHARE, TARGET_SPEND. Each accepts relevant target params (target_cpa_dollars, target_roas, max_cpc_bid_ceiling_dollars).

## Resources (auto-loaded context)

- `burnr8://usage` — API ops today
- `burnr8://accounts` — accessible accounts
- `burnr8://accounts/{id}/performance` — 30-day campaign metrics
- `burnr8://accounts/{id}/keywords` — keyword health + quality scores
- `burnr8://accounts/{id}/structure` — campaigns, budgets, ad group counts

## Credentials (env vars)

- `GOOGLE_ADS_DEVELOPER_TOKEN`
- `GOOGLE_ADS_CLIENT_ID`
- `GOOGLE_ADS_CLIENT_SECRET`
- `GOOGLE_ADS_REFRESH_TOKEN`
- `GOOGLE_ADS_LOGIN_CUSTOMER_ID` (optional, for manager accounts — dashes auto-stripped)

## Workflow Rules

- **Never create git tags or GitHub releases.** Prepare everything (version bump PR, changelog, docs) but stop before `git tag` or `gh release create`. Mark as "user action required."
- **Never auto-merge PRs.** After creating a PR, report the URL and stop. Do not run `gh pr merge` unless the user explicitly asks.
- **Review code after significant changes.** After writing tests or modifying tool modules, spawn a code review agent before committing. Fix findings before pushing.
- **Security review before any release.** Before version bumps, spawn parallel security + production readiness audit agents. Fix all CRITICAL/HIGH findings before proceeding.
- **Use worktrees for parallel code-writing agents.** Spawn with `isolation: "worktree"` for independent implementation tasks. Research/review agents don't need worktrees. Merge worktree diffs after completion.
