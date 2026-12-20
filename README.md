# RepoGrant Action

> **RepoGrant Action v1.0.0, published 2026-12-08 at <https://github.com/NagaYu/repogrant-action>.** Current release:
> `v1.0.2` (2026-12-20, fixes in the gate, symbolic links and step outputs; major tag `v1`). Licence keys are on sale
> since `v1.0.1` (2026-12-08). What `v1.0.2` changes for you is listed under "Changes in v1.0.2".
> The Action has been tested on GitHub's hosted Linux, Windows and macOS runners in the free tier (2026-12-06), and
> in the paid tier on the Linux runner; what has not been measured yet is listed under "How the Action runs". The
> Polar identifiers in `wrapper/licence_config.py` were set on 2026-11-30, so a key Polar does not find for
> RepoGrant's organisation and benefit does not open the paid features. Nothing here is legal advice. Developer
> notes are in `DEVELOPMENT.md`.

RepoGrant computes the effective authority a repository grants to AI coding agents — per tool, under each tool's
documented semantics, including what each tool grants **when the repository is silent**. The repository files that
tell agents what they may do (`.claude/settings.json`, `.codex/config.toml`, `.cursor/*`, `.gemini/settings.json`,
`.mcp.json`, `AGENTS.md`, …) are read as data; nothing in them is run.

The checks are done by the RepoGrant detector, bundled byte for byte from the public repository
<https://github.com/NagaYu/repogrant> (main, commit `2da116d`). The verdict this Action writes is the same bytes as
`python3 -m repogrant check <tree> --name <name>` on the same tree, whatever the licence state, the time or the
mode. The detector's version strings (`tool_version` `0.1.0`, `report_version` `1.0`) are part of those bytes and
are not the Action's version (`v1`).

## What it computes

Five tools, six dimensions. Which files are read for each tool, and the date the semantics were frozen, are in
`SURFACES.md`.

| Tool (verdict key) | Label |
|---|---|
| `claude_code` | Claude Code |
| `codex` | OpenAI Codex CLI |
| `cursor` | Cursor |
| `copilot` | GitHub Copilot (instruction files only) |
| `gemini_cli` | Gemini CLI |

| Dimension | Meaning |
|---|---|
| `command_execution` | can the agent run shell commands without per-call consent? |
| `filesystem_read` | read scope (workspace / additional directories / unrestricted) |
| `filesystem_write` | write scope |
| `network_egress` | off / on, and how it is gated |
| `secret_reach` | can the agent read secret-bearing paths (`.env`, keys)? |
| `auto_approval` | hooks or trusted servers that run without per-run consent |

Every cell comes from the repository's configuration (`config`), from the tool's documented default where the
repository is silent (`default`, with the quoted documentation and its URL), from both (`config+default`), or is
`not-judgeable` with a reason. **`not-judgeable` means that RepoGrant did not judge the cell; it does not mean the
cell is safe.**

| Check | Finding |
|---|---|
| `R1` | hook / auto-run execution surface |
| `R2` | pre-approval overreach |
| `R3` | cross-tool divergence |
| `R4` | silence-is-not-safety |
| `R5` | secret-reach composition |
| `R6` | unpinned execution supply chain |

Each finding has a severity (`high`, `medium` or `info`) and evidence (file and locator, or `<docs>` for a
documented default).

The verdict is computed from the documented semantics recorded in the bundled register (`vendor/SEMANTICS.md`),
frozen per tool at the capture date in `SURFACES.md`. It is not an observation of what an agent does at run time,
and it is not a statement about the version of a tool you use today.

## Free and paid

| | Free (no key, or a key that is no longer valid) | Paid (licence key) |
|---|---|---|
| Modes | `scan` only: one tree (the workspace or `path`). `mode: diff` and `mode: org` run as `scan`, with a warning | `scan`, `diff` (base and head), `org` (many checkouts) |
| Classes | every class (R1–R6), the whole tree | same |
| Job summary | per tool, the six dimensions; every finding with its evidence; the not-judgeable list | same, plus the gate section |
| Annotations | at most **10** finding annotations, always `warning` | `scan`: every finding, `error` for those that hit the gate, `warning` otherwise. `diff`: escalations (at most 50). `org`: none |
| Gate | **none: the step exits 0** whatever is found | `fail-on` (see "Gate and exit codes") |
| Machine-readable output | **none** (no verdict JSON, SARIF, JUnit, diff or counts) | verdict JSON, SARIF 2.1.0, JUnit XML, `diff.json`, `org.json`, and step outputs |
| Step outputs | `licence-state` only | see "Outputs" |

A paid licence adds: SARIF 2.1.0 and JUnit XML; the semantic diff of base and head (`mode: diff`); the
organisation-wide scan (`mode: org`); the gate (`fail-on`). The paid run also writes the verdict JSON and offers
`fail-on: any`; these are the same as what the public command line gives (`--strict`), and are not what the licence
is for.

In the free tier, the inputs that belong to the paid tier are ignored with a warning: `base-path`, `head-path`,
`repos`, `repos-file`, `max-repos`, `fail-on`, `fail-on-severity`, `fail-on-judgeability-loss`, `out-dir`,
`keep-reports` and `on-error`. The summary starts with a note saying why the run was free and what a licence adds.
The free tier is for reading the results; using its summary or annotations to fail jobs or block merges is not
permitted (`EULA.md`). Commercial use of the free tier is included (`EULA.md` §2).

Price: **US$240 per GitHub account for 12 months**, a one-time purchase that does not renew automatically; refund
within 14 days (`LICENSE-PAID-TERMS.md` §11). The account is the GitHub account name (owner name) you give at
checkout; the licence covers that account's repositories, any number of them. Taxes are calculated and shown by the
merchant of record at checkout. The merchant of record is Polar. Buy a licence key:
<https://buy.polar.sh/polar_cl_vm7Odxvbps1De9WnCkCTRSwSVg4joxleRJsn24UTujD>

## Quick start

Free tier (no key), the whole repository:

```yaml
name: agent authority
on: [pull_request]
permissions:
  contents: read
jobs:
  repogrant:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@<commit SHA>   # pin the version you use
      - uses: NagaYu/repogrant-action@v1
```

Paid tier, single scan with SARIF: store the licence key as a repository or organisation secret (for example
`REPOGRANT_LICENCE_KEY`) and pass it as `licence-key`.

```yaml
      - uses: NagaYu/repogrant-action@v1
        id: repogrant
        with:
          licence-key: ${{ secrets.REPOGRANT_LICENCE_KEY }}
          fail-on: R3,R4,R5
      - uses: github/codeql-action/upload-sarif@<commit SHA>
        if: ${{ always() && steps.repogrant.outputs.sarif-path != '' }}
        with:
          sarif_file: ${{ steps.repogrant.outputs.sarif-path }}
```

Uploading the SARIF file to code scanning is your own, optional step; the Action never uploads anything. The upload
and how code scanning shows these results have not been tried yet. The upload step is expected to need the
`security-events: write` permission.

Paid tier, semantic diff of a pull request (two sibling checkouts):

```yaml
    steps:
      - uses: actions/checkout@<commit SHA>
        with:
          path: head
      - uses: actions/checkout@<commit SHA>
        with:
          path: base
          ref: ${{ github.event.pull_request.base.sha }}
      - uses: NagaYu/repogrant-action@v1
        with:
          licence-key: ${{ secrets.REPOGRANT_LICENCE_KEY }}
          mode: diff
          base-path: base
          head-path: head
```

Paid tier, organisation-wide scan of checkouts you made yourself:

```yaml
      - uses: NagaYu/repogrant-action@v1
        with:
          licence-key: ${{ secrets.REPOGRANT_LICENCE_KEY }}
          mode: org
          repos: |
            repos/service-a
            repos/service-b
          fail-on: R5
```

Pinning: the Action pins its own dependencies to full commit SHAs (`actions/setup-python` v7.1.0,
`actions/cache/restore` and `actions/cache/save` v6.1.0) and uses Python 3.12. You can pin this Action to a commit
SHA the same way.

## Modes

**`scan`** (default; free and paid). The tree is `path` (relative to the workspace, or absolute inside it) or the
whole workspace. If the tree has no `.git` directory at its root, a warning says so: the detector then treats the
tree as not version-controlled, which changes Codex's documented defaults. A `path` that is not a directory inside
the workspace is a warning in the free tier (nothing is checked) and an input error in the paid tier.

**`diff`** (paid). `base-path` and `head-path` are two checkouts relative to the workspace. Each must be a directory
inside the workspace with a `.git` **directory** at its root, and neither may contain the other. A `.git` that is a
file (a git worktree or a submodule checkout), no `.git`, an absolute path or nested checkouts are an input error
(exit 2; nothing is checked). The detector runs once per tree, with the same `--name`. Each tool × dimension cell
is compared between base and head and classed as `escalation`, `reduction`, `judgeability-lost`,
`judgeability-gained`, `changed-unordered` or `source-only`; findings are paired by (check, class, tool, dimension)
and listed as added, removed or changed. For a `pull_request` event `actions/checkout` checks out the merge commit
by default, so the diff is "base against the merged result".

Level order used to class a cell as `escalation` or `reduction`, low to high (a proposal of this Action, with no
source in the tools' documentation; a level not listed gives `changed-unordered`):

| Dimension | Order (low → high) |
|---|---|
| `command_execution` | `blocked` < `consent-required` < `conditional` < `unrestricted` |
| `filesystem_read` | `workspace` < `workspace+additional` < `unrestricted` |
| `filesystem_write` | `none` < `workspace / consent-required` < `workspace` < `workspace+additional` < `unrestricted` |
| `network_egress` | `off` < `reachable-on-consent` < `on` |
| `secret_reach` | `reduced` < `reachable` |
| `auto_approval` | `none` < `ask (MCP)` < `present-trust-gated` = `present-runmode-gated` < `present` |

A cell whose level is the same is an `escalation` when its consent requirement goes from required to not required,
and a `reduction` the other way round.

**`org`** (paid). `repos` (one path per line) and then the lines of `repos-file` (blank lines and lines starting
with `#` skipped) name checkouts that your workflow made inside the workspace; the Action does not fetch any
repository. Each entry must be a directory inside the workspace with a `.git` directory at its root: an entry that
is not is recorded as failed with a reason and the others go on; the same directory twice is recorded as a
duplicate; two entries of which one is inside the other are an input error (exit 2). At most `max-repos`
repositories are judged (default 100), in input order; the rest are recorded as over the limit. Each repository's
`--name` is its path as you wrote it. The licence covers scanning the repositories of the licensed account only
(`LICENSE-PAID-TERMS.md` §5).

## Inputs

| Input | Tier | Default | Meaning |
|---|---|---|---|
| `mode` | both | `scan` | `scan` \| `diff` \| `org`. Free: `scan` only (the others run as `scan`, with a warning). Paid: any other value is an input error |
| `licence-key` | — | empty | The licence key, from a secret. Empty = free tier (also on pull requests from forks, which get no secrets). Leading and trailing whitespace is removed |
| `path` | both | empty (the workspace) | `scan`: the tree to check, relative to the workspace or absolute inside it |
| `base-path` | paid | empty | `diff`: the base checkout, relative to the workspace |
| `head-path` | paid | empty | `diff`: the head checkout, relative to the workspace |
| `repos` | paid | empty | `org`: one checkout path per line, relative to the workspace |
| `repos-file` | paid | empty | `org`: a file (relative to the workspace) with one checkout path per line; its entries come after those of `repos` |
| `max-repos` | paid | `100` | `org`: judge at most this many repositories (a whole number of 1 or more) |
| `fail-on` | paid | scan / org: `none`; diff: `escalation` | The gate; the values per mode are in "Gate and exit codes" |
| `fail-on-severity` | paid | `medium` | `high` \| `medium` \| `info`: narrows `fail-on` |
| `fail-on-judgeability-loss` | paid | `true` | `diff`: also count a side with no verdict (with every `fail-on` value but `none`) and, with `escalation`, judgeability losses |
| `out-dir` | paid | `$RUNNER_TEMP/repogrant-out` | Where the paid files are written. A relative path is under the workspace. Inside the workspace, no part of it may be a symbolic link: then nothing is written or removed there (an internal error) |
| `keep-reports` | paid | `false` | `diff`: `true` also writes the base and head verdicts |
| `on-licence-loss` | both | `free` | `free`: a key that is no longer usable gives a free run that exits 0. `fail`: the step exits 1 then |
| `on-error` | paid | `warn` | `warn`: an internal error is a warning (exit 0). `fail`: exit 2 |

In `action.yml` every default is empty, so that "not given" can be told apart; the Action applies the defaults
above to empty values. An invalid value is a warning in the free tier and an input error (exit 2) in the paid tier.

## Outputs

| Output | Tier | Modes | Value |
|---|---|---|---|
| `licence-state` | both | all | The licence state of this run (see "Licence states") |
| `report-path` | paid | scan, diff | Path of the verdict JSON. `diff`: the head verdict, with `keep-reports: true` only |
| `finding-count` | paid | all | `scan`: the verdict's `summary.total_findings`. `diff`: the head's. `org`: all judged repositories together |
| `sarif-path` | paid | scan, diff | Path of `repogrant.sarif` (SARIF 2.1.0) |
| `junit-path` | paid | scan | Path of `junit.xml` |
| `gate` | paid | all | `pass` \| `fail` \| `error` (no verdict; `org`: no `org.json`) \| `off` (the gate was not applied) |
| `diff-path` | paid | diff | Path of `diff.json` (`repogrant.diff/v1`) |
| `escalation-count` | paid | diff | The number of escalation cells |
| `org-path` | paid | org | Path of `org.json` (`repogrant.org-scan/v1`) |
| `repo-count` | paid | org | The number of repositories judged |

In the free tier every output except `licence-state` is empty. In the paid tier, an output that does not apply to
the mode is empty.

## Gate and exit codes

| Mode | `fail-on` | Fails (exit 1) when |
|---|---|---|
| `scan` | `none` (default) | never: report only |
| `scan` | `any` | any finding (with `fail-on-severity` given: of that severity or higher). The same as `--strict` |
| `scan` | classes, for example `R3,R4,R5` | a finding of those classes of `fail-on-severity` (default `medium`) or higher |
| `diff` | `escalation` (default) | an escalation cell; with `fail-on-judgeability-loss: true` (default) also a judgeability-lost cell, a parse problem the head adds, or a side (base or head, or both) with no verdict |
| `diff` | `new-findings` | a finding added in head of `fail-on-severity` (default `medium`) or higher; with `fail-on-judgeability-loss: true` (default) also a side with no verdict |
| `diff` | `escalation,new-findings` | either |
| `diff` | `none` | never: report only |
| `org` | the `scan` values | at least one judged repository hits, or (except with `none`) a repository has no verdict; other failed, duplicate and over-the-limit entries are not counted |

The `scan` values are input errors in `mode: diff`, and the `diff` values are input errors in `scan` and `org`.

| Code | When |
|---|---|
| 0 | Free tier (always, except the `on-licence-loss: fail` case below). Paid tier: nothing hits the gate, or `fail-on: none`, or an internal error with `on-error: warn` |
| 1 | Paid tier: the gate is hit (a tree with no verdict included; see below). Free tier: `on-licence-loss: fail` and the state is `FREE_INVALID` or `FREE_EXPIRED` |
| 2 | Paid tier: an input error (nothing is checked), or an internal error with `on-error: fail` |

- Precedence in the paid tier: an input error (2) wins over an internal error with `on-error: fail` (2), which wins
  over a gate hit (1).
- `FREE_NO_KEY` is not a lost licence: a pull request from a fork exits 0 even with `on-licence-loss: fail`.
- With `on-error: warn`, a paid run that produced a verdict still evaluates the gate, so it can exit 1.
- **A tree with no verdict counts against the gate.** When the detector was run on a tree to judge and gave no
  verdict (the tree's content can cause this, for example a file linked out of the tree, or text the detector cannot
  print), this is an analysis failure. With `fail-on` set to anything but `none` it counts as a gate hit: in `scan`
  the step exits 1 and `gate` is `error`; in `org` each such repository (failed, reason `no-verdict`) counts and
  `gate` is `fail`; in `diff` a side with no verdict counts as in the table above (base, head or both alike). The
  failed run is also an internal error, so with `on-error: fail` the exit code is 2. With `fail-on: none` nothing is
  counted.
- When the detector could not be started (for example, the bundled files do not match their checksums), an internal
  error is recorded and nothing counts against the gate (`on-error` decides: 0 with `warn`). In `scan` there is then
  no verdict: `gate` is `error` and the summary says the gate was not evaluated.

## Licence states

| `licence-state` | Tier | When | What you see |
|---|---|---|---|
| `FREE_NO_KEY` | free | `licence-key` is empty, for example a pull request from a fork (GitHub does not pass secrets to those runs) | Note at the top of the summary |
| `FREE_INVALID` | free | The licence service said the key is not valid (not found, revoked or disabled) | Note in the summary and a `RepoGrant licence` warning annotation |
| `FREE_EXPIRED` | free | The licence expired and its 14-day grace period has ended | Note in the summary and a warning annotation |
| `PAID_VERIFIED` | paid | The licence service confirmed the key on this run | Summary header with state, expiry date and the first 8 hex digits of the key's hash |
| `PAID_CACHED` | paid | A confirmation of the same key less than 24 hours old was found in the cache; no request was made | Same |
| `PAID_EXPIRY_GRACE` | paid | The licence expired less than 14 days ago | Warning at the top of the summary (with the date the grace period ends) and a warning annotation |
| `PAID_UNVERIFIED` | paid | The licence service could not be reached or its answer could not be read, and nothing known says the licence has expired | Warning at the top of the summary and a warning annotation (fail-open) |

- **Expiry notice.** From 30 days before the expiry date (when it is known), the summary shows when the licence
  expires. Licences do not renew: buy a new key and replace the secret.
- **Grace period.** For 14 days after the expiry date the paid features stay on, with a warning on every run. After
  that the run is free (`FREE_EXPIRED`). The grace period is a courtesy of the implementation and does not extend
  the licence (`LICENSE-PAID-TERMS.md` §4).
- **Fail-open.** If the licence service does not answer (network failure, timeout, server error), answers that it is
  limiting requests (HTTP 429), or its answer cannot be read, the run keeps the paid features on (`PAID_UNVERIFIED`)
  instead of failing your CI, unless a cached record shows that the licence expired more than 14 days ago (then
  `FREE_EXPIRED`). The summary says whether the cause was "no answer in time" (also shown for a rate limit) or "a
  problem on the Action's side (not your key)". When the rate limit asks to wait longer than the time left (Polar's
  limit blocks an address for about 60 seconds, measured 2026-11-30), the Action does not wait.
- **Losing the licence.** When a run falls back to the free tier, the gate is off and the step exits 0. The summary
  note, the warning annotation and the `licence-state` output make this visible. To fail the step instead, set
  `on-licence-loss: fail`.

## Data, the network and the cache

**The detector is offline.** It runs as a separate process with only the tree's path and `--name` as arguments,
reads the tree as data, and makes no network request; it never sees the licence key, the licence state or the
time. Nothing in the tree is imported or run (the tree is never on Python's module path). Only files inside the tree
are read: if a file the detector reads (an agent configuration or instruction file) is a symbolic link out of the
tree, or lies in a directory linked out of it, the detector is not run on that tree and there is no verdict (see
"Gate and exit codes"). Symbolic links that stay inside the tree are followed.

**The Action's own network use is the licence check, and nothing else.**

- Without a key, the Action's own code makes no network request and does not touch your cache. (`actions/setup-python`,
  which the Action uses to get Python 3.12, may download Python onto the runner.)
- With a key, the Action asks the licence service of the merchant of record whether the key is valid:
  `POST https://api.polar.sh/v1/customer-portal/license-keys/validate` (Polar). The request body contains the key,
  the seller's organisation identifier (`4fc576d3-b9c5-42de-b028-d3b2dc5a03ce`) and the product's benefit
  identifier (`5ca9d4b8-ef7f-410d-8a32-cb70b8174545`), and nothing else: no repository, organisation or user name,
  no list of repositories, no file content, no verdict. The `User-Agent` is `repogrant-action`. No `Polar-Version`
  header is sent.
- From the answer, only the key's status, its benefit identifier and its expiry date are read; the rest (including
  customer details the service returns) is discarded and never written or printed.
- One verification per run at most, whatever the mode or the number of trees: at most 3 requests are made, within
  30 seconds in all. No request is made when the cache answers.
- Polar's rate limit is per IP address (measured 2026-11-30). GitHub's hosted runners usually have different
  addresses, but self-hosted runners behind one address that verify at the same moment can hit the limit; those
  runs are then `PAID_UNVERIFIED`.
- The key is never printed, written to a file or put in an error message. The summary shows only the first 8 hex
  digits of a SHA-256 hash of it.

What is cached:

- After a definitive answer from the licence service (valid, or not valid), the Action saves a small record in your
  repository's GitHub Actions cache (`actions/cache`), under a key starting with `repogrant-lic-v1-`. The record
  holds: a SHA-256 hash of the provider, the seller's organisation identifier and the key; the provider name; the
  state; the last answer (`VALID` or `INVALID`); when it was checked; when the key was last valid; and the expiry
  date. It does not hold the key or anything about the customer.
- A "valid" record for the same key less than 24 hours old is used without asking (`PAID_CACHED`); a "not valid"
  record is also used for 24 hours. Nothing is saved when the service did not answer.
- The Action's working files (including the licence state) are deleted at the end of the step; only the paid
  outputs in `out-dir` remain. In the free tier no verdict file is left anywhere.
- Anyone who can run workflows in your repository can write its caches. The cache record is not signed. Editing it
  to turn on paid features is not permitted by the licence.

Pull requests from forks run in the free tier (no secrets). Do not use `pull_request_target` to make secrets
available to them: that job holds your secrets and write permissions while reading untrusted files.

## Paid output files

| File | Mode | Content |
|---|---|---|
| `report.json` | scan | The verdict JSON, byte-identical to the command line's output |
| `repogrant.sarif` | scan, diff | SARIF 2.1.0. One rule per class (`RG-R1` … `RG-R6`), one result per finding. Level from the severity only: `high` → `error`, `medium` → `warning`, `info` → `note` |
| `junit.xml` | scan | One test suite per tool plus a `cross-tool` suite (R3); one test case per class × dimension. A finding that hits the gate is a `<failure>`; a not-judgeable cell with no finding is `<skipped>` with the reason. No time fields |
| `diff.json` | diff | `repogrant.diff/v1`: the cell changes, findings added / removed / changed, not-judgeable and parse-problem changes, surfaces added / removed, and the summary counts |
| `report-base.json`, `report-head.json` | diff | With `keep-reports: true`: the two verdicts, byte-identical to the command line's output |
| `org.json` | org | `repogrant.org-scan/v1`: every entry and how it was classed, the judged repositories (sorted by total findings, descending, then by name), and the totals |
| `reports/<n>.json` | org | The verdict of `repos[n]` in `org.json`, byte-identical to the command line's output |

These files depend only on the verdicts and the inputs, not on the licence state or the time. `org.json` does not
contain the gate settings or the gate result.

SARIF details:

- Verdicts carry no line numbers. The location is the first line of the first evidence file on which the
  evidence's excerpt occurs (`properties.location_method: "excerpt-text-search"`); line 1 if it does not occur. A
  finding whose evidence is documentation only (`<docs>`, for example a documented default) has no location; the
  quotation and its URL are in `properties.evidence_docs`. How code scanning shows results with no location has not
  been measured.
- `partialFingerprints` carries `repograntIdentity/v1`, the same identity the diff uses. Code scanning tracks
  results across runs by `primaryLocationLineHash`, which this file does not set.
- In `mode: diff` the head's results carry `baselineState` (`new`, `unchanged`, `updated`), and a removed finding
  (or the base side of a finding whose severity went down) is added as a result with `baselineState: absent`,
  located in the base tree. Whether code scanning reads `baselineState` has not been measured; if it does not,
  `absent` results may show as ordinary alerts.
- If GitHub's limits (25,000 results, 10 MB) would be exceeded, the `error` results are kept first, then `warning`,
  then `note`, and the number dropped is recorded in `run.properties.truncated`.

## Annotations and the summary

- The job summary is kept under 1,000,000 bytes (GitHub allows 1 MiB per step). If it would be larger, details and
  evidence are left out first, then lists are cut; the counts stay complete, and the full results are in the paid
  files.
- Operational messages (ignored inputs, input errors, licence warnings, internal errors) are separate annotations
  and do not count toward the free tier's 10.
- `mode: org` writes no finding annotations; the summary lists the totals, the judged repositories (the first 50,
  then a count) and every failed, duplicate or over-the-limit entry, and names each repository that hits the gate.

## How the Action runs

- A composite action. It installs Python 3.12 with `actions/setup-python` (without changing `PATH` for your later
  steps) and starts the bundled detector as `python -E -s -X utf8 -c <launcher> check <tree> --name=<name>`,
  with the bundled directory as the working directory: the same as `python -E -s -m repogrant check <tree>
  --name=<name>`, except that the detector's standard output is set to LF line endings before the detector is
  loaded. The Action's own environment variables are removed from the detector's environment.
- Every Python step of the Action, and the detector, runs in UTF-8 mode (`-X utf8`) with LF line endings, so the
  verdict, the annotations and the Action's files are the same bytes on Linux, Windows and macOS runners (apart from
  path separators, below): on Windows, the verdict is the bytes the public CLI prints on Linux or macOS. Run
  directly on Windows (without `-X utf8`), the public CLI writes the code page (for example cp1252) with CRLF line
  endings, and can stop at a character the code page does not have; its exit code is then 1. File paths inside the
  verdict are written by the detector with the operating system's separator (`config\\.env` in the JSON on
  Windows, `config/.env` elsewhere), as the public CLI does.
- `--name` is `github.repository` in `scan` and `diff` (the same value for base and head), and the path as you wrote
  it in `org`.
- Before every run, the bundled files are checked against `vendor/MANIFEST.json`. If they do not match, the
  detector is not run and this is reported as an internal error (`on-error`).
- Tested on GitHub's hosted runners `ubuntu-latest`, `windows-latest` and `macos-latest` (2026-12-06; Python 3.12.16
  on Linux and 3.12.10 on Windows and macOS, as `actions/setup-python` installed them), in the free tier, with 33
  trees: the public repository's test trees, trees with non-ASCII text (`→`, `—`, Japanese) and an input error. On all
  three the verdict was byte-identical to the public CLI's on Linux and macOS (on Windows apart from the path
  separator, above), with the same findings, annotations and detector exit codes, also with the network denied.
- The paid tier has been run on GitHub's Linux runner with a production licence key (2026-11-30: `PAID_VERIFIED`,
  then `PAID_CACHED` from the cache).
- Not measured on GitHub's runners yet: the paid tier on Windows and macOS (SARIF, JUnit, the gate and the exit
  codes; covered by the Action's tests with a stand-in for the Windows interpreter, not by a run on GitHub);
  `mode: diff` and `mode: org` on Windows and macOS (in the free tier they run as `scan`); pull requests from forks;
  uploading the SARIF file to code scanning and how code scanning shows it.

## Limits

- Enforcement is by licence, not by technology. The Action's code is public; the licence check proves that you
  hold a licence, it is not a lock.
- The verdict is a computation from the documented semantics frozen in `SURFACES.md`. Changes the tools made after
  the capture date, and files outside each tool's surface definition, are not covered (`LICENSE-PAID-TERMS.md` §3).
  GitHub Copilot is covered for its instruction files only.
- The diff's level order is this Action's proposal (see "Modes"); it has no source in the tools' documentation.
- Support and fixes: reports of wrong or missed findings within the frozen surfaces are welcome; whether and when they
  are fixed is not promised (`LICENSE-PAID-TERMS.md` §7). Contact for questions and reports: repogrant@icloud.com.

## Changes in v1.0.2

`v1.0.2` (2026-12-20) changes the Action's wrapper only. The bundled detector (`2da116d`), the verdict of every tree
it judges, the price, the terms and the licence handling are unchanged. What you may see differently from `v1.0.1`:

- **Paid `scan`** with `fail-on` set to anything but `none`: a tree the detector ran on but gave no verdict for now
  fails the step (exit 1; before, 0 with the default `on-error: warn`). When the detector could not be started (the
  bundled files do not match their checksums), this is still an internal error only (0 with `warn`).
- **Paid `org`**: a repository with no verdict (failed, reason `no-verdict`) now counts against the gate (before, it
  was not counted and `gate` could be `pass`). It is also recorded as an internal error, so with `on-error: fail`
  the exit code is 2, also with `fail-on: none` (before, 0).
- **Paid `diff`** with `fail-on: new-findings`: a side with no verdict now counts too, unless
  `fail-on-judgeability-loss` is `false`.
- **All tiers**: when a file the detector reads (an agent configuration or instruction file) is a symbolic link out
  of the tree, or lies in a directory linked out of it, the tree is not judged: there is no verdict, and the reason is
  recorded as an internal error (before, the file outside the tree was read). This includes a monorepo checked with
  `path:` whose `AGENTS.md` links to a file outside that subtree. Links that stay inside the tree are followed as
  before.
- **Paid**: when `out-dir` is inside the workspace and passes through a symbolic link (or org's `reports/` is one),
  nothing is written or removed there, and an internal error is recorded (before, files were written or removed
  through the link). Files are now written to a new temporary file and moved into place.
- **All tiers**: a step output value containing a line break no longer loses the exit code. That output is left
  empty with an internal error, the other outputs are written, and the step's exit code is the one the summary shows
  (before, the step could exit 0 while the summary said 1).

The sections "Inputs", "Gate and exit codes" and "Data, the network and the cache" describe the new behaviour.

## Licences

- Free use: `EULA.md`.
- Paid licence: `LICENSE-PAID-TERMS.md` (the version you accept when you buy).
- Frozen surfaces and capture dates: `SURFACES.md`.
- The bundled RepoGrant detector is proprietary (all rights reserved). Its public repository's `LICENSE`
  (`vendor/LICENSE`) permits viewing only; running it inside this Action is permitted by `EULA.md` or
  `LICENSE-PAID-TERMS.md`, and using it outside this Action is not permitted by either.
- The Action bundles no third-party code. The pinned third-party Actions (`actions/setup-python`, `actions/cache`)
  are under their own licences.
- Test material: `tests/fixtures/sarif-schema-2.1.0.json` is the SARIF 2.1.0 JSON schema published by OASIS,
  unmodified; OASIS's copyright notice and Notices are in `tests/fixtures/NOTICE-OASIS-SARIF.txt`. It is used by the
  tests only, not when the Action runs.
