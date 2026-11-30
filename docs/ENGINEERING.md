# The engineering standard

This page explains why the rules in `CONTRIBUTING.md` are the rules. That file says what to do.
This one says what each rule cost to learn and, for every rule, which test fails when it stops
being true.

The reason for the split is the standard's own first principle. Prose has no positive control: a
paragraph that asserts a property still reads as true after the property has stopped holding. So every section below
names its guard. Where there is none, the section says so.

## Where it comes from

Two repositories in the same group are mature on opposite axes. The numbers below were counted in
the repositories:

| | inference service | agentic-env |
|---|---|---|
| merged through review | 490 merge requests | ~87 % of 1,823 commits went straight to trunk |
| test functions | 278 | 6,249 |
| coverage gate | none | ratcheted floor, enforced |
| conventional commits | 4.5 % | 95 %, hook-enforced |
| deploy, backup, rollback | yes | not applicable |

Neither is the model on its own. The inference service's repository has the process and not the
rigor; agentic-env has the rigor and not the process. This repository takes both, and it could
because it had no history to migrate when the choice was made. That window closes once a
repository has contributors and a release. So the settings go in on the first day.

## A guard that cannot fail is worse than none

It gets cited. Someone reads a green check as evidence, and the check was never able to go red.

Every guard here was broken on purpose and watched to fail before it was trusted, and that step
is part of adding one. The failures that taught it:

- A missingness check keyed its per-arm rates off a leftover loop variable, so the dictionary held
  one entry, the ratio was always 1.0, and it could not flag anything. It reported clean for weeks
  and was quoted as evidence the arms were comparable.
- A calibration reported a flawless result from a scorer that had never run, because the client was
  built without a model and every verdict was the fail-open default. It was caught only because the
  verdict type carried an explicit `degraded` flag.
- A boundary test's first repair was a skip on shallow clones. Continuous integration always
  runs on a shallow clone, so the property would never have been checked where it mattered.

**Guard:** `tests/test_overlay_contract.py`, `tests/test_portable_surface.py` and
`tests/test_chart.py` each assert a rule and each was verified to fail when the rule is broken.
`tests/test_permitted_failures.py::test_an_unreadable_job_list_raises_instead_of_reporting_clean`
is the pattern in one name: a reader that could not ask must not report clean.

## A reader that could not ask must not report clean

This differs from the section above, and it is the more common shape. The instrument works. It
just could not reach the thing it was asked about, and it returns the same value as a genuine
negative.

A documentation-drift gate whose model endpoint was unreachable produced 2,560 "uncertain"
verdicts, zero "stale", and exited 0. A permitted-to-fail flag turned that into silence, and a
wrong instruction merged behind the green pipeline. The exit contract now separates "nothing was
stale" from "nothing was checked", with one extra exit code.

**Guard:** the deployment overlay's `doc-drift` job runs the tool once against an unreachable
endpoint and requires the "could not check" exit before trusting the real run. An older release
exits 0 there and the job fails, naming the reason. Upstream, `collection_ok` exists for the same
reason on the telemetry path.

## A job that is allowed to fail hides its failure

The pipeline verdict is what people read. A job allowed to fail, that fails, is indistinguishable
from one that passed unless someone opens the job list and then opens the job. Two gates in the
predecessor project were dead for a 165-commit consolidation behind a green pipeline, and two
separate sessions read that job list and moved past the red.

If a check cannot block, delete it or make it post something that reaches the verdict line.

**Guard:** `assert:no-permitted-failures` queries the *running pipeline's own job list*, and does
not read the pinned component's templates, because the component is renovate-bumped and a static
read describes only today's version. It is explicitly not permitted to fail, and it fails when it
cannot read the list.

## Derive a lead time, never write it as a literal

*A cleanup whose lead time is shorter than the work it must outlive destroys results silently.*
That one invariant has three incidents behind it, two of them on batch infrastructure. A
180-second drain ran against 7,200-second work. A reaper with a stale 50-minute literal killed
roughly a third of all cells for 66 hours with no log line. A 30-second container grace period
ran against requests that take up to 1,800 seconds.

The literal is not wrong when written. It drifts when the thing it was derived from changes, and
nothing connects them.

**Guard:** `tests/test_chart.py` asserts the grace period is computed from the request timeout plus
the pre-stop sleep plus a margin, and fails if a literal appears.

## Record provenance at the moment of the write

A field that can be filled in later will not be: in the predecessor project's corpus, 43% of recorded
outcomes named no scorer at all, because attribution was a later step nobody ran (the numbers are
in D5 of `docs/decisions.md`).

So the creation model refuses a write it cannot attribute. A field is required where its
information cannot be recovered later: a scorer cannot be reconstructed once a run is over, a
tenant can.
`docs/decisions.md` D9 states the rule and the table of which side each field falls on.

**Guard:** `tests/domain/test_outcomes.py` asserts that recording an outcome without naming its
scorer is refused, and that a verdict from a degraded instrument is not citable however
authoritative its source.

## The ledger is held to the code

The reuse ledger says which concerns are adopted, bridged or built, and its own closing rule is
that an ADOPT verdict implemented by hand is a defect. For its first week nothing failed when
that happened, and it happened: the MCP surface hand-rolled the protocol while the ledger said
ADOPT.

**Guard:** `tests/test_reuse_ledger.py` parses every table in the ledger and reports how many
rows each check read. It fails in four cases: a module has no verdict, a BUILD row has no revisit
condition, an ADOPT module still carries the signature of doing the thing by hand, or an adopted
vocabulary is restated where it should be imported. It was seen red on the hand-rolled server
before that server was replaced.

## Site facts live outside the repository

A fact about *where* software runs belongs outside the artifact. That covers a registry, a
hostname, a pull secret, an environment name and a catalogue entry. A chart
that names one site's registry as its default discloses a deployment topology and cannot be
reused.

A deployment repository is this repository plus an additive overlay, kept current by merging.
`docs/architecture/deployment-overlay.md` has the pattern and the alternatives considered.

**Guard:** `overlay.cfg` declares the paths an overlay owns, and `tests/test_overlay_contract.py`
refuses a change here that creates a file at one of those paths. The registries in the Dockerfile
are build arguments.

## The library half must be importable by the people who will delete their copy

This layer exists so other projects can delete their copies and import instead. That only works if
they can import it. On the day this was checked they could not. The package declared Python 3.14
against a consumer whose floor is 3.10. Its core dependencies were a web framework, a migration
tool and a database driver, so importing a URL-safety helper would have pulled all three into a
container on a compute node. The floor is 3.11 since 0.11.0: 3.10 reached end of life on
1 October 2026, and `agentic-env` itself had moved to 3.13 that month.

The outcome rules are functions over a structural protocol, so a consumer keeps its own record
type and still gets them. The rules travel to other projects, and the storage stays here.

**Guard:** `tests/test_portable_surface.py` lists the portable modules. For each it checks that
the module parses under the consumer's grammar, uses no runtime name newer than its floor, and
loads no service dependency when imported. The last check runs in a fresh interpreter: in-process
it would pass whenever an earlier test had already imported the database layer. The test also
checks the linter's target version, which had been set to the syntax the consumer cannot run.

## Run the suite under the policy the repository declares

This one has no guard. That is a known gap.

`pyproject.toml` makes warnings errors. Every local run on one day suppressed them and reported 271
passing. Under the declared policy the suite could not collect at all. Two real defects were found
by the public gate instead, and six red pushes followed. A check run under a weaker regime than the
one declared cannot fail on the class of defect that regime exists for.

Continuous integration runs the suite on both ends of the supported range, because a developer
machine usually has one of them.

## A test that writes to a real file tests yesterday's schema

A suite that writes to a database file in the working directory keeps that file between runs. Add
a column, run the suite, and the table on disk is the old one. Every write fails with a missing
column, and the failure looks like a bug in the change. It is a stale file. Two people hit
it on the same day, one of them reviewing the repository from outside.

So every test gets its own database in a temporary directory, the service's session dependency is
overridden to use it, and the settings the service reads at start point there too.

**Guard:** `tests/test_config.py` fails when the database URL a test session sees is the default
file in the working directory.

## Push everything before you turn on auto-merge

Auto-merge fires the moment the required checks pass. A commit pushed to the branch after that
(an amend, a fix-up, a wording change) reaches the branch and never reaches `main`: the squash
already happened and the pull request is closed. It has happened three times on this repository.
Each time a consumer's tests found the missing commit. Ours could not. Push everything, then turn
on auto-merge. After a late push, read the pull request's state back before you believe that the
change is on `main`.

There is no guard for this, because the thing that would fail is a check that did not run.

## The merge method decides whether history stays signed

This was measured here on 2026-09-12. Commits authored and signed locally arrived on the trunk unsigned,
because rebase merge replays each commit as a new object and does not sign what it replays; the
author's signature cannot survive a changed parent. In the same repository, a squash merge
produces a verified commit.

So the guarantee lives in the repository settings: rebase was removed from the allowed merge
methods. Otherwise anyone could bypass the rule by choosing the other button.

One caveat follows, because the green tick invites a stronger reading than it earns. A squash-merged
commit is signed by the forge. The signature attests that the forge performed the merge. It says
nothing about who wrote the content.

**Guard:** the branch ruleset permits squash only, with no bypass actors.

## A public page carries no site fact

The repository is public. A hostname, an internal address, a home path, a colleague's address or
a reference to a document a reader cannot open is a disclosure the moment it is pushed, and a
word list of things to avoid only catches what its author already thought of. So the check works
by shape. It flags a link to a host outside a short public list. It flags a `host:port` with no
scheme, which is what a registry image line looks like. It flags an email other than the forge's
noreply identity, an absolute home path, an address outside the documentation ranges, a bank
account, card or citizen service number that passes its checksum, and an attribution to an
internal source. The site's own identifiers are checked on the deployment side against a list
kept in the overlay, because a list of what a site hides describes the site.

Three instruments overlap here. The division between them is deliberate: two verdicts on one
question drift, and the weaker one is the one people quote. **Credentials are gitleaks'**,
over the history as well as the tree. This check does not look for them, for the same reason
`tests/test_secret_scan.py` holds one rule in one place. **The checksummed money and identity
shapes are the redaction layer's**, so this check calls its detector and carries no second copy
of the eleven test and the Luhn check. **Hosts, home paths and internal-source attributions
are this check's own**: they are neither credentials nor personal data, no scanner is looking for
them, and they are what a reader of a freshly published repository notices first. **Names of
people are nobody's gate.** The redaction layer finds them with a model when a transcript is
written, and a model cannot gate a build: an unreachable endpoint degrades to a permissive verdict
and a green gate that could not have failed is worse than none. Measured on the product this
standard was drawn from, every name-shaped hit in the source was a false positive, so names are
the private list's job or a person's. The guard says so, and does not imply that it covers them.

**Guard:** `tests/test_public_hygiene.py`, with a planted-example test for every detector so the
guard is known to fire. The history was searched the same way before the repository went public.

## The supply chain is checked on every change

A dependency with a known vulnerability arrives through an ordinary pull request, and a
vulnerability disclosed after the pin lands arrives through nothing at all. Two checks on
dependencies are required to merge: a dependency review that refuses a new dependency with a known vulnerability
of moderate severity or above, and an audit of the fully pinned set, every extra included. A
release carries build provenance and an SBOM attestation for the distribution files, the SBOM
taken from the wheel installed on the consumer floor. PyPI receives those files, never a second
build: a rebuild has a different hash, and what consumers install would carry no attestation at
all. Actions are pinned by commit hash.

Credentials are the other half, and a scanner only finds what its rules describe. Measured here:
gitleaks reported a planted AWS key and missed a planted key in the shape a SURF service issues,
because that shape matches no provider rule. GitHub's own generic patterns need paid Secret
Protection and its API refuses to enable them on this repository. So gitleaks runs with one rule
added, and that rule is the credential pattern the redaction layer already uses. A test holds the
two together, so the rule is not a copy.

**Guard:** the three jobs in `.github/workflows/supply-chain.yml` are required status checks, so
none can be skipped by a green gate; `tests/test_secret_scan.py` fails when the added rule stops
matching the module's pattern; the release workflow refuses to publish without the attestations,
and `tests/test_process.py` fails if the publish job builds the distribution again.

## The image is what runs, so the image is what is checked

A gate over the source says nothing about the artifact a deployment pulls. Here the Dockerfile
kept its original `uv sync` after the library and the service were split, so the image installed
the development tools and not the service, and exited on start with a missing module. Nothing
built the image, so nothing noticed, for as long as the split had existed.

**Guard:** the `image` job in `.github/workflows/ci.yml`, a required check, builds the image,
checks what it carries, runs the migration and starts the service; `tests/test_process.py` holds
the Dockerfile's sync flags and the chart's `appVersion`.

## A schema change is a migration, and the service checks for it

A table created from the models on first start is right once. A column added later does nothing to
a database that exists, and the service then fails at the first write that needs it, in production.
So the schema is versioned, a release migrates before it starts, and the service refuses to start
against an older schema instead of finding out one request at a time. Enum columns store values as
strings, because a database enum type needs a migration to gain a member and no table comparison
sees one missing.

**Guard:** `tests/migrations/test_schema.py` migrates an empty database and compares it with the
models, and fails when any column is a database enum type.

## Refuse by default

A service holding transcripts that answers whoever reaches it is open until someone remembers to
close it, and nobody is reminded. So a data route refuses without a token, a deployment with no
tokens configured refuses everything and names the setting, and turning the check off takes a
setting whose name says what it does and a warning at start.

**Guard:** `tests/test_auth.py::test_every_runs_route_asks_who_is_calling` fails when a route is
added without the check.

## Settings that are free on the first day

These settings come from the inference service's repository, which merged 490 requests this way:
rebase merge, squash always, pipeline must pass, discussions resolved, source branch removed,
protected trunk. Here they are a branch ruleset requiring pull requests, six required checks in
strict mode (both interpreters,
the dependency review, the audit, the secret scan and the image), linear history, resolved
threads, no force-push, no deletion and no bypass actors, plus a tag ruleset making releases
immutable.

Required approvals are zero, deliberately, while there is one maintainer: a person cannot approve
their own pull request, and a rule that blocks everything gets bypassed. The gate is the reviewer
until there is a second person.

The reason is risk. Agent-assisted development multiplies whatever process exists, and for a
layer that other projects depend on, unreviewed throughput is a higher risk than it is for a
service with one consumer.

## What not to copy

**Do not treat a large accreted context file as a specification for a new repository.** The one in
the predecessor project runs past two thousand lines, has carried several claims that were false on
arrival, and a fresh reader takes one project's compromises for requirements. Encode the same
knowledge as executable tests instead: `tests/lessons/` holds measured failures as tests that fail
if the lesson stops holding.

**Do not carry a subsystem across on the strength of its description.** The skill-generation loop
was measured before being dropped: 21 artifacts generated, one in demonstrable use, two of three
generators never produced anything used, and nothing generated ever passed promotion.
`docs/decisions.md`
D7 records the decision with the numbers, so it cannot be reopened with "you never measured it".
