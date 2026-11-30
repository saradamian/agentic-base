# Repository process

Agent-assisted development multiplies whatever process is already there. In two comparable
repositories in the same group, the one with an enforced merge policy received 490 merge requests
and no direct pushes to its trunk. The one without received 883 direct pushes in five months,
about 87 percent of its trunk history.

A component that other projects depend on needs that process. Setting it up now costs little,
because no history has to be migrated yet.

## On GitHub, where development happens

These rules are repository rulesets on GitHub, and no file in this repository holds them. This
list records them. When in doubt, compare it with the rulesets themselves.

- `main` takes pull requests only. The required checks are strict, so a pull request must be up
  to date with `main`. They are the gate on `3.11` and `3.14`, the dependency review, the audit of
  the fully pinned set, the secret scan, and the image built and started. History is linear,
  review threads must be resolved, and nobody may force-push, delete the branch or bypass the
  rules.
- Squash is the only merge method. Rebase merge was removed because it replays commits unsigned;
  see `ENGINEERING.md`.
- Tags matching `v*` cannot be moved or deleted.
- Required approvals are zero while there is one maintainer. A person cannot approve their own
  pull request, and a rule that blocks everything gets bypassed.
- Auto-merge is on. Push everything before you enable it: a commit pushed after the checks pass
  reaches the branch and never reaches `main`.

## In the deployment repository on the SURF Developer Platform

There, repository settings are Terraform code in the platform's GitLab configuration repository,
so a change to them is a merge request to that repository. The platform's defaults are a merge
policy that other repositories already use: squash always, pipeline must pass, discussions
resolved, source branch removed, protected trunk. The repository of an inference service in the
same group, for example, received 490 merge requests under it. Keep squash as the merge method,
for the signing reason given above.

## Asserted by tests here

`tests/test_process.py` asserts these, and each assertion was confirmed to fail when its subject
is broken.

- No job may be allowed to fail. People read the pipeline's verdict, so a job that is allowed to
  fail fails unseen. A check that cannot block a merge should be deleted.
- The coverage floor is a constant in a test as well as a flag. A flag can be lowered in the
  same change that breaks what it protected. Raise the constant when coverage rises, and never
  lower it.
- A hook checks commit messages at commit time. In the two repositories above, 95 percent of
  commits followed Conventional Commits with the hook, and 4.5 percent without it.
- The package ships its PEP 561 marker, and the release job fails if an installed copy lacks it.
- PyPI receives the files the release job attested. The publish job downloads them, verifies
  each, and builds nothing.

`tests/test_reuse_ledger.py` holds the source tree to the reuse ledger: every module has a
verdict, every BUILD says when to revisit, and an ADOPT module must not contain code that does by
hand what the adopted tool does.

`tests/test_public_hygiene.py` keeps site facts out of a public repository. It matches shapes
and needs no list of words: a link to a host outside the short public list, an email address, a
path under a home
directory, an address outside the documentation ranges, or an attribution to a source a reader
cannot open. The site's own identifiers are checked on the deployment side against a list that
lives in the overlay, because a list of what a site hides describes the site.

## What a deployment adds

Each merge request gets its own namespace, so a reviewer can open the running endpoint as well as
read the diff.

Deployment goes through GitOps from the first day. In the predecessor project, agentic-env, each
model server was submitted as a batch job from a temporary file. Nothing recorded what a replica
was, so a file format for that record had to be invented afterwards. On a cluster the manifest is
the record.

## Provenance stops being best-effort

The predecessor snapshotted the commit, interpreter, endpoint and weight precision because it
could not pin any of them. With an immutable image digest the environment is pinned by
construction. Record the image digest, the configuration hash and the model digest as the identity
of a run. With the attested wheel and a signed tag, anyone can check the claim that a run is
reproducible.
