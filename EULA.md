# RepoGrant Action — End User Licence Agreement (free use)

> **Version 1.0, 2026-12-08.** This agreement applies to the RepoGrant Action published at
> <https://github.com/NagaYu/repogrant-action>, from its first release, `v1.0.0` (2026-12-08).
> It is the Action's own licence for use without a paid licence key. It is not the `LICENSE` of the public RepoGrant
> repository, which stays as published and permits viewing only; this agreement is therefore the whole permission
> to run the Action and its bundled detector in the free tier. It is **not legal advice** and has not been reviewed
> by a lawyer.

Copyright (c) 2026 NagaYu. All rights reserved.

## 1. What this covers

This agreement covers use of the RepoGrant GitHub Action (<https://github.com/NagaYu/repogrant-action>, "the Action"),
including the RepoGrant detector bundled in it (`vendor/repogrant/`, "the bundled detector"), without a valid paid
licence key ("the free tier"). Use with a paid licence key is covered by `LICENSE-PAID-TERMS.md`.

## 2. Permission

You may use the unmodified Action as a step in GitHub Actions workflows, in any repository, in the free tier. This
permission includes running the bundled detector, but only as part of the Action, started by the Action itself.

This includes commercial use: the free tier may be used, free of charge, in repositories of companies and other
organisations and for commercial work, within the limits of §3.

You may keep and use what the free tier shows you (the job summary and annotations) to read and fix your
repository's agent configuration.

## 3. Not permitted

- Using the free tier's output to gate: reading its job summary, annotations or logs in order to fail a job, block
  a merge or feed another tool. Gating and machine-readable output are paid features.
- Turning on paid features without a valid licence key, for example by modifying the Action, its licence check or
  its cache records, or by running a modified copy.
- Running the bundled detector outside the Action, or running the public RepoGrant command line
  (`python3 -m repogrant`) in your own workflows or other production use. This agreement does not permit it; the
  public repository's `LICENSE` governs the detector outside the Action and permits viewing only.
- Copying, extracting or redistributing the bundled detector, or the Action or a modified version of it, except as
  GitHub's own functions for public repositories allow.
- Removing or altering licence or copyright notices, including `vendor/LICENSE`.

The Action's code is public, so these limits cannot be enforced technically; they are part of this agreement.

## 4. Ownership

The Action and the bundled detector are licensed, not sold. No right, title or interest in the bundled detector,
its code, its register of documented semantics (`vendor/SEMANTICS.md`) or the Action passes to you; you receive only
the permission in §2. Everything not expressly permitted is reserved.

## 5. What the Action does with data

Without a licence key, the Action's own code makes no network request and stores nothing in your cache. It reads
the tree you point it at, runs the bundled detector on it (the detector makes no network request), writes the job
summary and annotations, and deletes its working files, including the verdict, at the end of the step.
(`actions/setup-python`, which the Action uses, may download Python onto the runner.) What happens with a key is
described in `README.md` and `LICENSE-PAID-TERMS.md` §9.

## 6. No warranty; limitation of liability

THE ACTION, INCLUDING THE BUNDLED DETECTOR, IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NON-INFRINGEMENT. Its results are a computation from documented semantics frozen at a capture date (`SURFACES.md`),
not an observation of what any agent does at run time; they can be wrong or missing, and a `not-judgeable` cell is
not a statement that anything is safe. IN NO EVENT SHALL THE COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR
OTHER LIABILITY ARISING FROM, OUT OF OR IN CONNECTION WITH THE ACTION OR ITS USE.

## 7. Ending

This permission ends automatically if you break §3. It can be withdrawn for future versions of the Action.

## 8. GitHub Marketplace

The Action is not listed on GitHub Marketplace.

## 9. Contact

Until sales of paid licences start, contact us through the contact details at
<https://nagayu-portfolio.nagayu.workers.dev/en> (the address given in the public repository's `LICENSE`). A
dedicated support e-mail address will be provided when sales start.
