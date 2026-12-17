# Environment Audit

Audit performed at project start (2026-12-17) inside the Claude Code cloud execution container.
Every entry below was checked with a command; nothing is assumed.

## Host

| Item | Finding |
|---|---|
| OS | Ubuntu 24.04.5 LTS (container). The directive anticipated Fedora; the project does not depend on the distribution. |
| CPU / RAM / Disk | 4 vCPU, 15 GiB RAM, ~60 GB free |
| Working directory | `/home/user` was **empty**: no files, no Git repository, no prior HEALER work to preserve. |

## Toolchain (verified with `--version`)

| Tool | Version | Use |
|---|---|---|
| git | 2.43.0 | version control |
| gh (GitHub CLI) | 2.89.0 | GitHub REST access (GraphQL is not available in this environment) |
| Python | 3.13.18 | backend |
| uv | 0.11.32 | Python dependency/lock management |
| Node.js | 22.23.5 | web + mobile tooling |
| npm / pnpm / yarn | 10.9.9 / 10.28.0 / 1.22.22 | JS package managers (pnpm chosen for the JS workspace) |
| Docker Engine | 29.9.3 | daemon was not running; started manually with `dockerd` and verified with `docker ps` |
| PostgreSQL | 16.16 (upgraded from a pre-installed 16.15 build that could not load PostGIS: `undefined symbol: heap_datum_check`) | primary database |
| PostGIS | 3.4.2 (installed from Ubuntu repositories) | geospatial search |
| Redis | 7.0.15 | rate limiting / cache |
| Chromium + Playwright | pre-installed | end-to-end browser tests |

## GitHub access

| Check | Result |
|---|---|
| `gh auth status` | reports the `GH_TOKEN` as invalid for GraphQL, but REST `gh api user` succeeds as **`Truth-Within`** (the intended owner). |
| `Truth-Within/healer` | **does not exist / not accessible** to this session (`add_repo`: "you don't have access to truth-within/healer"). |
| Create repository via REST (`POST /user/repos`) | **HTTP 403 "Resource not accessible by integration"** — the session's integration token cannot create repositories. |

**Blocker:** the repository must be created by the owner (empty, private recommended) and the Claude GitHub App must be granted
access to it. See `PROGRESS.md` for the current publishing status.

## Network

Outbound traffic goes through an allow-listed proxy. Package registries (PyPI, npm) are reachable. Arbitrary websites
(e.g. regulator portals) are generally **not** reachable from this container, so regulatory research used web search
results and is recorded with sources and confidence levels in `docs/regulatory/UGANDA_REGULATORY_RESEARCH.md`.

## Not available

- No Android SDK / Xcode: the mobile app can be type-checked and bundled for web, but native Android/iOS builds cannot be produced here.
- No AI provider API keys: provider adapters are implemented and unit-tested against recorded protocol shapes; live calls are not verified.
- No payment provider (MTN MoMo / Airtel Money) sandbox credentials.
- No SMS/email delivery credentials.
