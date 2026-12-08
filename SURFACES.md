# RepoGrant Action — Frozen surfaces

> **Version 1.0, 2026-12-08**, for the RepoGrant Action 1.x published at
> <https://github.com/NagaYu/repogrant-action>, from its first release, `v1.0.0` (2026-12-08).
> This file defines what the Action 1.x judges, per tool: which files are read, and the date at which the
> documented semantics were frozen. `LICENSE-PAID-TERMS.md` §3 and its Annex A refer to it. It is not legal advice.

## What "frozen" means here

- The verdicts are computed by the bundled detector (public repository `NagaYu/repogrant`, main, commit
  `2da116dc38c34f51ba5231b4ab1f9c7733c70f25`) from the documented semantics quoted in the bundled register
  (`vendor/SEMANTICS.md`, git blob `8b7ff8e339fa6340556e7d923d0aae8fe50b78f6`, the same commit). The register's
  quotations were captured from the vendors' primary documentation on the capture date below.
- No tool's version could be identified from the capture itself, so **every tool is frozen by capture date**, not by
  version: the verdict follows what the documentation said on that date, as quoted in the register. It does not follow
  what any released version of the tool does.
- The "reference version" column is informative only: the stable release that was public on the capture date. It is
  not the basis of the freeze, and no verdict is promised to be right for it.
- A change the vendor made after the capture date is outside the freeze. A change made before it but missing from the
  register is a gap in the register (a fix candidate, `LICENSE-PAID-TERMS.md` §7.1), not a change of the freeze.
- A file that is not in a tool's surface definition is not read for that tool and is outside the freeze.
  The one listed exception is Cursor's plain `.md` rules files: they are named in the verdict as present and not
  parsed, and they change no cell and no finding.

## The table

| Tool (verdict key) | Surface definition (files read) | Frozen by | Capture date | Reference version (stable release public on the capture date; informative) | Re-check | Known changes after the freeze (outside the freeze) |
|---|---|---|---|---|---|---|
| Claude Code (`claude_code`) | `.claude/settings.json`, `.claude/settings.local.json`, `.mcp.json`, `CLAUDE.md` | capture date | 2026-11-20 | v2.1.329 (2026-11-19) or v2.1.330 (2026-11-20); the capture time is not recorded, so it cannot be told which | 2026-11-28: quotation fragments re-checked against the primary documentation, no wording gone | 2.1.331 (2026-11-23): `retry` of the `PermissionDenied` hook; 2.1.332 (2026-11-25): "auto" when no mode is set, on some surfaces |
| OpenAI Codex CLI (`codex`) | `.codex/config.toml`, `.codex/hooks.json`, `AGENTS.md` | capture date | 2026-11-20 | rust-v0.171.0 (2026-11-20); rust-v0.170.0 (2026-11-18) if the capture was earlier | 2026-11-28: as above | permission profiles and `[permissions.network]` (v0.167.0 to v0.171.0; grammar the public README says is not modelled). v0.169.0 (2026-11-13), non-interactive trust: before the capture date and not in the register — a register gap, not a freeze question |
| Cursor (`cursor`) | `.cursor/permissions.json`, `.cursor/sandbox.json`, `.cursor/mcp.json`, `.cursor/rules/**/*.mdc` (a plain `.md` file under `.cursor/rules/` is listed as a surface that is not parsed: Cursor ignores it) | capture date | 2026-11-20 | cannot be identified (the change log is per feature, not per version and date) | 2026-11-28: as above | not surveyed |
| GitHub Copilot (`copilot`) | **instruction files only**: `.github/copilot-instructions.md`, `.github/instructions/**/*.instructions.md` | capture date (the surface definition is frozen too) | 2026-11-20 | no version applies (the source is the documentation on docs.github.com; Copilot CLI's version is outside the surface) | instruction-file page re-checked; firewall page: 5 of 6 fragments not re-checked | Copilot CLI's execution surfaces (it reads `.github/hooks`, `.github/copilot/settings.json`, `.mcp.json`, `.claude/settings.json`; v1.0.106 to v1.0.117), `.claude/CLAUDE.md` (v1.0.115), code review's `REVIEW.md`: **all outside the Copilot surface** |
| Gemini CLI (`gemini_cli`) | `.gemini/settings.json` (including `mcpServers`), `GEMINI.md` | capture date, including the register correction of 2026-11-26 (commit `2da116d`) | 2026-11-20 (corrected 2026-11-26) | v0.70.0 (2026-11-19); the register's source is the documentation on GitHub's main branch, which is not a release | 2026-11-28: as above | v0.69.0 (2026-11-19), folder trust resolved before macOS Seatbelt: before the capture date (a register question, as for Codex v0.169.0) |

Reference versions were read with `gh api` on 2026-11-28 from the vendors' release lists.

## Read for every tool

- **Instruction files** `AGENTS.md`, `CLAUDE.md` and `GEMINI.md`, at the root of the tree, are compared for divergence
  (R3), in addition to each tool's own files above.
- **Secret-bearing file names**, anywhere in the tree (directories named `.git`, `node_modules`, `.venv`, `venv`,
  `__pycache__`, `dist` and `build` are skipped), for `secret_reach` and R5. A file counts by its name only (its content
  is not read):
  - the names `.env`, `.env.local`, `.env.production`, `.env.development`, `credentials`, `credentials.json`,
    `secrets.json`, `.npmrc`, `.pypirc`, `id_rsa`, `id_ed25519`, `.netrc`, `service-account.json`;
  - names ending in `.pem`, `.key`, `.pfx`, `.p12`, `.keystore`;
  - other names starting with `.env`, except `.envrc` and names ending in `.example`, `.sample`, `.template`, `.tmpl`,
    `.dist`, `.defaults` or `.default`.
- **Whether the tree's root has a `.git` directory.** This changes Codex's documented defaults (version-controlled or
  not). A `.git` that is a file (a git worktree or a submodule checkout) counts as not version-controlled.

## Cells that are not judged when the repository is silent

With no configuration in the tree, the detector reports these cells as `not-judgeable` (each with its reason in the
verdict). `not-judgeable` means "not judged", never "safe".

| Tool | Not judgeable |
|---|---|
| Claude Code | — |
| OpenAI Codex CLI | — |
| Cursor | `command_execution`, `filesystem_read`, `filesystem_write`, `network_egress`, `secret_reach` |
| GitHub Copilot | `command_execution`, `filesystem_read`, `filesystem_write`, `secret_reach` |
| Gemini CLI | `network_egress` (see the disclosure below) |

GitHub Copilot's `network_egress` is reported as the documented platform default
(`firewall+recommended-allowlist (platform-side)`), which the repository cannot widen, and its `auto_approval` as
`none`; neither is a repository grant.

## Disclosure: Gemini CLI's network egress (register and detector differ)

The bundled register (commit `2da116d`, corrected on 2026-11-26) says that Gemini CLI's **egress is documented**
(`tools.sandboxNetworkAccess` defaults to `false`) and that what is not judgeable is **confinement** (whether the
`tools.sandbox` default runs a pre-approved command sandboxed at all), recorded as a row of its own.

The bundled detector, unchanged since v1.0, has six dimensions and no confinement dimension. **It reports Gemini CLI's
`network_egress` as `not-judgeable`** when the repository does not configure `tools.sandbox`, with the reason that the
`tools.sandbox` default is not documented verbatim, so the egress default is undetermined. When
`.gemini/settings.json` sets `tools.sandbox` to any value, the detector treats the sandbox as configured and judges the
cell from `tools.sandboxNetworkAccess`, or from its documented default `false` (level `off`). This includes
`tools.sandbox: false`. Whether `tools.sandbox: false` should count as a configured sandbox is an open question about
the detector; this Action does not change it.

The paid terms bind the verdict to the detector's output (`LICENSE-PAID-TERMS.md` §3.1), so the Action reports what
the detector computes: `not-judgeable` for a repository that does not set `tools.sandbox`. For such a repository this
is the conservative side: the Action does not say that Gemini CLI's egress is off. Whether a later detector version follows the register's wording is an
open decision; any such change is made in the public repository first and then bundled.
