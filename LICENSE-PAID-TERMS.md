# RepoGrant Action — Paid Licence Terms

> **Version 1.0, 2026-12-08.** These terms apply to paid licences for the RepoGrant Action published at
> <https://github.com/NagaYu/repogrant-action>, from its first release, `v1.0.0` (2026-12-08).
> They are **not legal advice** and have not been reviewed by a lawyer. Statements about how the Action behaves
> describe the released version (see `README.md`).

Version: 1.0, 2026-12-08. The version shown at checkout is the one that applies (§15.1).

## 1. Parties, acceptance and definitions

1.1 These terms are between the copyright holder of RepoGrant, NagaYu ("**we**", "**us**"), and the person or organisation that buys a licence ("**you**"). Licences are sold
through a merchant of record (Polar), which is the seller of record for the purchase. By
completing the purchase you accept these terms.

1.2 Definitions.

- "**Action**": the RepoGrant GitHub Action, major version 1 (`v1.x` releases) published at
  <https://github.com/NagaYu/repogrant-action>, including the bundled RepoGrant detector, the bundled register of documented semantics
  (`vendor/SEMANTICS.md`) and its other bundled files.
- "**Licence key**": the key issued to you for the purchase (a Polar licence key of benefit
  `5ca9d4b8-ef7f-410d-8a32-cb70b8174545`, organisation `4fc576d3-b9c5-42de-b028-d3b2dc5a03ce`).
- "**Account**": one GitHub organisation account or one GitHub personal account, named by you at checkout by its
  GitHub account name (the owner name, as in `github.com/<owner>/<repository>`).
- "**Paid features**": the parts of the Action that work only with a valid licence key, as described in
  `README.md`: SARIF 2.1.0 and JUnit XML; the semantic diff of base and head (`mode: diff`); the organisation-wide
  scan (`mode: org`); the gate (`fail-on`, exit codes 1 and 2); the other paid files and step outputs; annotations
  without the free tier's cap.
- "**Frozen surfaces**": the surface definitions and capture dates in `SURFACES.md` and in Annex A.
- "**Term**": 12 months from the date of purchase.
- "**Outputs**": files, annotations, summaries and step outputs the Action produces.

## 2. Licence grant

2.1 During the Term we grant you a non-exclusive, non-transferable, non-sublicensable licence to use the paid
features of the unmodified Action, including running the bundled detector as part of it, as a step in GitHub
Actions workflows of repositories owned by the Account. There is no limit on the number of repositories, workflows
or runs of the Account.

2.2 You may keep and use the Outputs, during and after the Term (§4.3).

2.3 Everything not expressly granted is reserved. No right, title or interest in the Action or the bundled detector
passes to you. Use of the RepoGrant detector or the public command line outside the Action is not granted by these
terms; it is governed by the public repository's `LICENSE`. The free tier is governed by `EULA.md`.

## 3. What the verdicts cover (frozen surfaces)

3.1 The verdicts of the Action 1.x are computed for the Frozen surfaces: for each of the five tools, the files in
its surface definition (Annex A), under the documented semantics captured on the capture date and recorded in the
bundled register (`vendor/SEMANTICS.md`, public repository main commit `2da116d`), as computed by the bundled
detector of the same commit.

3.2 "Frozen at the capture date" means: the semantics that the tool's primary documentation stated on that date and
that the register quotes. It does not mean the behaviour of any released version of the tool. Reference versions in
`SURFACES.md` are informative only; we do not promise that a verdict is right for any particular version, including
the one you use.

3.3 Outside these terms: changes a tool made after its capture date; files outside a tool's surface definition (for
example GitHub Copilot CLI's execution surfaces, which are not part of the Copilot surface); and behaviour that
depends on anything other than the repository tree (user or system settings, command-line flags, the runner).

3.4 For GitHub Copilot, the surface is its instruction files only, and the only class judged for it is cross-tool
and instruction divergence (R3).

3.5 A `not-judgeable` cell means that the Action did not judge that cell. It does not mean that the cell is safe or
restricted.

3.6 Where the public RepoGrant README names a tool without a version, that describes the function of the software;
this §3, Annex A and `SURFACES.md` define what these terms cover.

3.7 Support for a new capture date may be offered as a new major version under a separate licence; this is not a
promise that it will be.

## 4. Term, expiry and renewal

4.1 The licence starts on the date of purchase and ends at the end of the Term. It does not renew automatically. To
continue, you buy a new licence (a new licence key) and replace the secret.

4.2 When the Term ends, your right to use the paid features ends. The Action's technical behaviour does not extend
it. In particular, the following are courtesies of the implementation, not rights:

- the 14-day grace period after the expiry date, during which the paid features stay on with a warning;
- the 24-hour use of a cached verification result;
- "fail-open": when the licence service cannot be reached or answered unreadably, the Action keeps the paid features
  on (`PAID_UNVERIFIED`), unless a cached record shows the licence expired more than 14 days earlier. On a runner that
  never reaches the licence service, this can technically continue after the Term ends.

We may change these behaviours in later releases. A change that shortens them does not apply during a Term already
purchased: for that Term, the behaviours above stay as they are. The shorter behaviour applies from the next Term (a
licence bought after the change), and we announce the change at least 30 days in advance.

4.3 Outputs produced during the Term may be kept and used after it ends.

## 5. The licence unit

5.1 One licence covers one Account and the repositories it owns.

5.2 The organisation-wide scan (`mode: org`) may be used only on repositories owned by the Account. Reviewing
repositories of other parties (for example, an audit for a client) is not covered; it is offered, if at all, as a
separate engagement under a separate contract.

5.3 You may not use the licence key under another account, share it with others, sell or transfer it, or sublicense
it. The Action does not enforce this technically (it does not register runners, accounts or repositories); it is a
contractual obligation.

## 6. Restrictions

You may not, and may not help others to:

- modify the Action, its licence check or its cache record (for example, by forging or editing the
  `repogrant-lic-v1-` cache entries) to use paid features without a valid licence key, or to keep them after the
  Term;
- use the paid features through a modified copy of the Action;
- run the bundled detector, or the public command line, outside the Action in production, including to build an
  equivalent gate yourself;
- use the free tier's output to gate;
- remove or alter licence or copyright notices.

The Action's code is public, so these restrictions cannot be enforced technically; they are part of the licence.

## 7. Fixes

7.1 We accept reports of false findings and missed findings within the Frozen surfaces (§3), including gaps in the
register: semantics that were documented before a capture date but are missing from the register.

7.2 We do not promise whether or when a reported problem will be fixed. A fix, if made, is included in a regular 1.x
release published during the Term; we do not provide individual patches.

7.3 The Action's verdicts are the same bytes as the public command line's. A fix to the detector is therefore made
in the public RepoGrant repository first, and the Action's bundled copy is updated after it. Changing the public
repository is a separate decision of ours; this is one more reason why no date is promised.

7.4 Extending the Frozen surfaces (a new capture date, or files added to a surface definition) is not a fix; see §3.7.

7.5 Until sales start, reports go to the contact details at <https://nagayu-portfolio.nagayu.workers.dev/en>. A
dedicated support e-mail address will be provided when sales start.

## 8. Security vulnerabilities

8.1 If we learn of a vulnerability in the Action itself (its own code, the bundled files, or the pinned versions of
the third-party Actions it uses), we will consider a response. We do not promise a deadline.

8.2 The Action reads repositories that may be untrusted. A defect of the bundled detector's or the Action's parsing
on such input (an exception, excessive use of time or memory, or reading outside the tree) is treated as a
vulnerability under §8.1.

8.3 Your environment, your runners, GitHub, the merchant of record and the licence service are outside this section.

## 9. Data

9.1 We operate no server for the Action and receive no data from it. The merchant of record keeps, for each licence
key, the number of verifications and the time of the last one, where we can see them.

9.2 The bundled detector makes no network request. With a licence key, the Action sends the licence service of the
merchant of record the key, our organisation identifier and the product's benefit identifier, with the `User-Agent`
`repogrant-action`, and nothing else about you or your repositories (no repository name, no list of repositories, no
file content, no verdict). This happens at most once per run, whatever the mode. Without a key, the Action's own code
sends nothing. From the answer, only the key's status, benefit identifier and expiry date are read; the rest is
discarded.

9.3 The Action stores a verification record in your repository's GitHub Actions cache. It holds a hash of the key
(not the key), the provider name, the state, the last answer, when it was checked, when the key was last valid, and
the expiry date. The job summary shows the first 8 hex digits of the key's hash.

9.4 The merchant of record processes your purchase and payment data under its own terms and privacy policy
(<https://polar.sh/legal/privacy-policy>).

## 10. No warranty; limitation of liability

10.1 THE ACTION IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NON-INFRINGEMENT.

10.2 The verdicts are computed from documented semantics (§3); they are not observations of what an agent does when
it runs. An agent may behave differently from what its documentation said on the capture date, and findings can be
wrong or missing. The public RepoGrant repository lists what has and has not been measured.

10.3 We are not liable for the results of your CI, including failures caused by a missed finding, a false finding, a
`not-judgeable` cell, or a gate that fails or passes when it should not.

10.4 To the extent we are liable despite §10.1 to §10.3, our total liability is limited to the amount you paid for
the licence.

## 11. Refunds

11.1 Within 14 days of the purchase you can ask for a refund for any reason, through the merchant of record's
refund process. Whether the merchant of record revokes the key itself on a refund has not been verified.

11.2 A refunded licence key is revoked, and the licence ends. After revocation, a run can stay on the paid features
for up to 24 hours (a cached result) or while the licence service cannot be reached (§4.2); this does not extend the
licence.

## 12. Termination

12.1 If you breach these terms (for example by circumventing the licence check, sharing the key, using it for another
account, gating with the free tier's output, or using the bundled detector or the public command line outside the
Action in production), we may end the licence by notice and revoke the licence key.

12.2 On termination, you must stop using the paid features. §4.3, §10 and this §12 survive.

## 13. Third-party material

13.1 The Action bundles no third-party code. The third-party Actions it uses (`actions/setup-python`,
`actions/cache`) remain under their own licences; nothing in these terms limits your rights under them. The Action's
test suite includes the SARIF 2.1.0 JSON schema published by OASIS (`tests/fixtures/sarif-schema-2.1.0.json`,
unmodified, test material only, not used when the Action runs), with OASIS's copyright notice and Notices in
`tests/fixtures/NOTICE-OASIS-SARIF.txt`; it remains OASIS's material.

13.2 The bundled register (`vendor/SEMANTICS.md`), the SARIF rule texts and the summaries quote the documentation of
the tools' vendors. Those quotations remain the vendors' material.

## 14. Governing law and venue

14.1 These terms are governed by the laws of Japan.

14.2 Disputes arising from or in connection with these terms are to be brought before the courts of Japan.

14.3 These terms are written in English. The English text is binding; any translation is for convenience only.

## 15. Changes and entire agreement

15.1 The version of these terms shown at checkout applies to that purchase for its Term. Later versions apply only to
later purchases.

15.2 These terms, with `EULA.md` for the free tier and `SURFACES.md` for §3, are the whole agreement about the Action
between you and us.

## Annex A — Surface definitions (Action 1.x)

Capture date for every tool: **2026-11-20** (Gemini CLI including the register correction of 2026-11-26, public
repository commit `2da116d`). Only the files listed are read; any other file is outside the surface. `SURFACES.md`
gives the reference versions, the re-checks and the known changes after the capture date.

| Tool | Files read |
|---|---|
| `claude_code` | `.claude/settings.json`, `.claude/settings.local.json`, `.mcp.json`, `CLAUDE.md` |
| `codex` | `.codex/config.toml`, `.codex/hooks.json`, `AGENTS.md` |
| `cursor` | `.cursor/permissions.json`, `.cursor/sandbox.json`, `.cursor/mcp.json`, `.cursor/rules/**/*.mdc` |
| `copilot` | `.github/copilot-instructions.md`, `.github/instructions/**/*.instructions.md` |
| `gemini_cli` | `.gemini/settings.json`, `GEMINI.md` |

A plain `.md` file under `.cursor/rules/` is named in the verdict as present and not parsed (Cursor ignores such files);
it changes no cell and no finding.

In addition, for every tool: the instruction files `AGENTS.md`, `CLAUDE.md` and `GEMINI.md` are compared for
divergence (R3), and the whole tree is searched for secret-bearing file names (for `secret_reach` and R5), as listed in
`SURFACES.md`.
