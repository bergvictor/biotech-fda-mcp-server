# biotech-fda-mcp-server

Standalone, MIT-licensed Model Context Protocol (MCP) server for querying ClinicalTrials.gov studies, OpenFDA drug shortages, FDA 510(k) device clearances and recalls, and OpenAlex research grants over `stdio`. No API keys are required.

## Instant Hosted Cloud Access (Zero Local Setup)

Skip local `uvx`/Python setup — query OpenFDA drug shortages, 510(k) device clearances & recalls directly over hosted MCP, pay per call in Base USDC with no API key, or run scheduled ClinicalTrials & FDA monitors with Card/PayPal:

| Access Mode | Pricing & Billing | Direct Live Endpoints |
| --- | --- | --- |
| **Free Preview Remote MCP** | **`$0`** (zero auth, zero install) | [`vimplement-tools.pages.dev/api/mcp`](https://vimplement-tools.pages.dev/api/mcp) — `15` zero-auth tools + `x402_bulk_data_query` |
| **Pure Pay-Per-Call x402 MCP / REST** | **`$0.005–$0.01 / call`** (Base USDC, no API key) | [`vimplement-tools.pages.dev/api/x402/mcp`](https://vimplement-tools.pages.dev/api/x402/mcp) · [`vimplement-tools.pages.dev/x402/`](https://vimplement-tools.pages.dev/x402/) (25 PaidByBots-verified Base USDC endpoints incl. [`/api/x402/fda-shortages`](https://vimplement-tools.pages.dev/api/x402/fda-shortages), [`/api/x402/fda-devices`](https://vimplement-tools.pages.dev/api/x402/fda-devices)) |
| **Managed Bulk API on Apify Store** | **`$2.50 / 1k`** (`$1–$4/1k` suite, Card/PayPal live) | [ClinicalTrials.gov Studies & Contacts](https://apify.com/vimplement/clinicaltrials-gov-studies-contacts-api) · [OpenFDA Medical Devices & Recalls](https://apify.com/vimplement/openfda-medical-devices-recalls-api) · [OpenFDA Drug Shortages & NDC Approvals](https://apify.com/vimplement/openfda-drug-shortages-ndc-approvals-api) |

## Tools

| Tool | Parameters | Defaults | Official Source |
| --- | --- | --- | --- |
| `search_clinical_trials` | `condition`, `intervention`, `phase`, `status`, `industry_only`, `limit` | `""`, `""`, `""`, `"RECRUITING"`, `False`, `10` | ClinicalTrials.gov API v2 (`/api/v2/studies`) |
| `search_fda_drug_shortages` | `query`, `status`, `limit` | `""`, `"Current"`, `10` | OpenFDA Drug Shortages (`/drug/shortages.json`) |
| `search_fda_devices_and_recalls` | `mode`, `query`, `recall_class`, `limit` | `"510k"`, `""`, `""`, `10` | OpenFDA 510(k) and Enforcement (`/device/510k.json`, `/device/enforcement.json`, `/drug/enforcement.json`) |
| `search_openalex_grants` | `query`, `country`, `grants_only`, `open_access_only`, `limit` | `""`, `""`, `True`, `False`, `10` | OpenAlex Works API (`/works`) |

All four tools are read-only, return compact JSON, and clamp `limit` to `1..50` (default `10`).

- `search_clinical_trials` returns studies ordered by `LastUpdatePostDate:desc` with NCT ID, title, lead sponsor and sponsor class, phases, status, enrollment, conditions, interventions, principal investigator, central and site contact emails and phones, and locations. `phase` accepts comma-separated values such as `EARLY_PHASE1`, `PHASE1`, `PHASE2`, `PHASE3`, `PHASE4`, or `NA`. `status` accepts comma-separated ClinicalTrials.gov overall statuses, or `""` / `"all"` for all statuses. Set `industry_only=True` to restrict results to `INDUSTRY` lead sponsors.
- `search_fda_drug_shortages` returns shortage records ordered by `update_date:desc` with generic and brand names, company, status, availability, dosage form, NDCs, initial and update dates, and shortage reason. `status` accepts `Current`, `Resolved`, `To Be Discontinued`, `Discontinued`, or `""` / `"all"` for all statuses.
- `search_fda_devices_and_recalls` supports `mode` values `510k`, `device_recalls`, and `drug_recalls`, returning normalized applicant or recalling firm, device or product description, clearance or report date, recall classification (`Class I`, `Class II`, `Class III`), reason, and K-number or recall number. `recall_class` applies to `device_recalls` and `drug_recalls` (accepts `Class I`, `Class II`, `Class III`, `I`, `II`, or `III`).
- `search_openalex_grants` queries OpenAlex works with polite-pool `mailto` identification, filtering funded works via non-null `awards.id` when `grants_only=True`. Returns OpenAlex ID, DOI, title, publication date, citation count, open-access PDF URL, funders, award IDs, corresponding authors, institutions, countries, and a reconstructed abstract snippet. `country` accepts comma-separated ISO-2 institution country codes (such as `US`, `GB`, `NO`).

## Local `stdio` vs Hosted Remote MCP, x402, Apify & Automation Packages

Use this free MIT server for interactive ClinicalTrials.gov, OpenFDA, and OpenAlex lookups (`<=50` records per call) in Claude or Cursor. When you need unattended daily cron schedules, stateful `onlyNew` deduplication across new trials, clearances, shortages, and recalls, bulk CSV/JSON exports, or Slack/Teams/n8n webhook alerts:

| Option | Pricing | What You Get |
| --- | --- | --- |
| **Local `stdio` MCP (this repo)** | `$0` (MIT, zero keys) | Interactive ClinicalTrials.gov v2, OpenFDA shortages/510(k)/recalls & OpenAlex grant queries inside Claude Desktop, Cursor, or Claude Code (`<=50` records/call) |
| **Zero-Auth Instant Remote MCP & x402 (Base USDC)** | `$0` MCP preview · `$0.005–$0.01/call` Base USDC (`eip155:8453`, zero API key) | **15 live hosted tools** (Healthy on Glama & Official MCP Registry `v1.24.0`) at [vimplement-tools.pages.dev/api/mcp](https://vimplement-tools.pages.dev/api/mcp) ([Quickstart](https://vimplement-tools.pages.dev/mcp-server/)) · **15 x402 endpoints** (OpenAPI 3.0.3), including [`/api/x402/fda-shortages`](https://vimplement-tools.pages.dev/api/x402/fda-shortages) (`$0.005`) & [`/api/x402/fda-devices`](https://vimplement-tools.pages.dev/api/x402/fda-devices) (`$0.005`) · [x402 Docs](https://vimplement-tools.pages.dev/x402/) · [OpenAPI 3.0.3](https://vimplement-tools.pages.dev/api/x402/openapi.json) · [`/.well-known/x402`](https://vimplement-tools.pages.dev/.well-known/x402) |
| **Hosted Apify PPE Actors** | `$2.50 / 1,000` (`$1.50/1k` Gold · `$0.00005` start · `$5/mo` free Apify credit, `$0` idle) | [ClinicalTrials.gov Studies & Contacts (`$2.50/1k`)](https://apify.com/vimplement/clinicaltrials-gov-studies-contacts-api) · [OpenFDA Medical Devices & Recalls (`$2.50/1k`)](https://apify.com/vimplement/openfda-medical-devices-recalls-api) · [OpenFDA Drug Shortages & NDC Approvals (`$2.50/1k`)](https://apify.com/vimplement/openfda-drug-shortages-ndc-approvals-api) — cron schedules, `onlyNew` dedup & bulk CSV/JSON |
| **Live Browser Checkers, Guide & n8n** | `$0` (no signup / MIT JSON) | Checkers: [ClinicalTrials Finder](https://vimplement-tools.pages.dev/clinical-trials-finder/) · [FDA 510(k) & Recall Lookup](https://vimplement-tools.pages.dev/fda-device-lookup/) · [FDA Drug Shortages](https://vimplement-tools.pages.dev/fda-drug-shortages/) · [Python & n8n OpenFDA Monitor Guide](https://vimplement-tools.pages.dev/guides/openfda-drug-shortages-medical-device-recalls-python-n8n/) · [n8n Workflows #11, #12, #18 & #21](https://vimplement-tools.pages.dev/n8n-templates/) |
| **Done-For-You 48-Hour Automation Packages** | `$499–$1,499` fixed (`$299` single-pipeline starter, `$0` retainer) | [Done-For-You 48-Hour n8n / Slack / CRM Automation Packages](https://vimplement-tools.pages.dev/automation-packages/) · [Biotech/FDA quick setup (`$299`) into Slack, Teams, Sheets, CRM, or n8n](https://vimplement-tools.pages.dev/dfy-setup/?preset=biotech) |

### Zero-Auth Instant Remote MCP (`15` Live Tools) & x402 Base USDC Pay-Per-Call

Skip local `uvx`/Python installs by connecting directly to our hosted **15-tool Streamable HTTP Remote MCP** (Healthy on Glama & Official MCP Registry `v1.24.0`, zero API key required — see [MCP Server Quickstart](https://vimplement-tools.pages.dev/mcp-server/)):

```bash
claude mcp add --transport http vimplement-live https://vimplement-tools.pages.dev/api/mcp
```

Cursor / Claude Desktop `mcp.json`: `{"mcpServers": {"vimplement-live": {"url": "https://vimplement-tools.pages.dev/api/mcp"}}}`

For direct pay-per-call bulk JSON on Base Mainnet USDC (`eip155:8453`, **15 endpoints**, `$0.005–$0.01/call`, zero accounts or API keys): [`/api/x402/fda-shortages`](https://vimplement-tools.pages.dev/api/x402/fda-shortages) (`$0.005`, up to 50 OpenFDA drug shortages/approvals) and [`/api/x402/fda-devices`](https://vimplement-tools.pages.dev/api/x402/fda-devices) (`$0.005`, up to 50 OpenFDA 510(k) clearances or recall reports) — see [x402 Docs](https://vimplement-tools.pages.dev/x402/), [OpenAPI 3.0.3 Spec](https://vimplement-tools.pages.dev/api/x402/openapi.json), and [`/.well-known/x402`](https://vimplement-tools.pages.dev/.well-known/x402).

## Installation

Run directly with `uvx`:

```bash
uvx --from git+https://github.com/bergvictor/biotech-fda-mcp-server biotech-fda-mcp
```

Or install with `pip` inside a virtual environment (Python 3.10+):

```bash
python -m venv .venv
.venv/bin/pip install git+https://github.com/bergvictor/biotech-fda-mcp-server.git
```

Or run with Docker:

```bash
docker run -i --rm ghcr.io/bergvictor/biotech-fda-mcp-server:0.1.0
```

## Client Configuration

### Claude Desktop

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "biotech-fda-mcp": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/bergvictor/biotech-fda-mcp-server", "biotech-fda-mcp"]
    }
  }
}
```

### Cursor

Add the same `mcpServers` entry to `.cursor/mcp.json` (project) or `~/.cursor/mcp.json` (global):

```json
{
  "mcpServers": {
    "biotech-fda-mcp": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/bergvictor/biotech-fda-mcp-server", "biotech-fda-mcp"]
    }
  }
}
```

### Claude Code

```bash
claude mcp add biotech-fda-mcp -- uvx --from git+https://github.com/bergvictor/biotech-fda-mcp-server biotech-fda-mcp
```

## Development

```bash
git clone https://github.com/bergvictor/biotech-fda-mcp-server.git
cd biotech-fda-mcp-server
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -v
```

## License

[MIT](LICENSE)

## Related Tools & Guides

- Guide — OpenFDA Drug Shortages & Medical Device Recalls Monitor in Python & n8n (2026): [vimplement-tools.pages.dev/guides/openfda-drug-shortages-medical-device-recalls-python-n8n](https://vimplement-tools.pages.dev/guides/openfda-drug-shortages-medical-device-recalls-python-n8n/)
- Live browser checker (OpenAlex research papers & grants): [vimplement-tools.pages.dev/research-grants-lookup](https://vimplement-tools.pages.dev/research-grants-lookup/)
- Pharma, Biotech & FDA API suite overview: [vimplement-tools.pages.dev/pharma-biotech-fda-api](https://vimplement-tools.pages.dev/pharma-biotech-fda-api/)
- Guide — Connecting Claude Code & Cursor to live public data APIs via MCP: [vimplement-tools.pages.dev/guides/claude-code-mcp-data-apis](https://vimplement-tools.pages.dev/guides/claude-code-mcp-data-apis/)
- Done-For-You 48-Hour n8n / Slack / CRM Automation Packages (`$499–$1,499`): [vimplement-tools.pages.dev/automation-packages](https://vimplement-tools.pages.dev/automation-packages/)
- Zero-Auth 15-tool Remote MCP Quickstart & 22-tool hosted MCP toolkit (`v1.24.0` on Official MCP Registry & Glama): [vimplement-tools.pages.dev/mcp-server](https://vimplement-tools.pages.dev/mcp-server/) · [github.com/bergvictor/vimplement-mcp-toolkit](https://github.com/bergvictor/vimplement-mcp-toolkit)
