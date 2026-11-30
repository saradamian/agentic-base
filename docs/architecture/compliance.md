# What this platform produces as regulatory evidence

This page is an engineering mapping and gives no legal advice. A lawyer and a compliance officer
answer the classification questions below. The page says which obligations produce a technical
requirement, and which of those requirements this platform already meets.

## What is already in force, read on 2026-11-30

Four regimes apply before the high-risk AI rules do.

| in force | what it asks of a platform like this |
|---|---|
| AI Act, prohibited practices, since 2 February 2025, and two more from 2 December 2026 | nothing here. The two added practices are AI systems that generate child sexual abuse material, and AI systems that generate intimate images of an identifiable person without consent |
| AI Act, general-purpose model provider duties, since 2 August 2025 | nothing here: SURF is not the provider of the models it serves |
| AI Act, **article 50 transparency**, since 2 August 2026 | a person is told they are dealing with an AI, and generated content is marked. This already applies. For systems placed on the market before 2 August 2026, marking applies from 2 December 2026 |
| AI Act, Commission enforcement powers, since 2 August 2026 | the evidence has to exist when it is asked for |
| **NIS2 as the Cyberbeveiligingswet, since 15 August 2026** | registration, a duty of care, and the reporting clock. For higher education, a regulation in consultation since 12 June 2026 brings funded universities and universities of applied sciences under the law, and SURFcert is the intended incident response team |
| **Cyber Resilience Act, article 14, since 11 September 2026** | a manufacturer of a product with digital elements reports an actively exploited vulnerability: early warning in 24 hours, notification in 72, final report 14 days after a fix exists |
| **Data Act, since 12 September 2025** | a customer of a data processing service can switch away and take data and digital assets with them, within 30 days of a two-month notice; from 12 January 2027 without a switching charge |
| AI Act, high-risk, Annex III from 2 December 2027 and Annex I from 2 August 2028 | record-keeping, documentation, human oversight. The Digital Omnibus moved the dates and kept the obligations |

## The regimes, and what each asks of the engineering

### AI Act

Obligations for general-purpose model providers have applied since August 2025, and the
Commission's supervision and enforcement powers came into force on 2 August 2026. Penalties for a
provider reach 15 million euro or 3 percent of worldwide turnover.

These articles become engineering requirements:

| article | obligation | what it asks for |
|---|---|---|
| 11 and Annex IV | technical documentation before a high-risk system is placed on the market | a description of the system, its development, its data, and its performance |
| 12 | record-keeping | high-risk systems must technically allow automatic recording of events over the system's lifetime |
| 15 | accuracy, robustness, cybersecurity | declared performance, and evidence for it |
| 19 | log retention | providers keep the logs their systems generate, at least six months |
| 53 and 55 | general-purpose model providers | technical documentation, a training-data summary, and for systemic-risk models evaluation, adversarial testing and incident reporting |
| 57 to 61 | regulatory sandboxes | supervised testing with evidence |
| 72 | post-market monitoring | a plan, and data to run it against |

The Digital Omnibus (Regulation (EU) 2026/1744, in force 27 July 2026) moved the Annex III
high-risk obligations, article 12 among them, to 2 December 2027, and the Annex I ones to
2 August 2028. The requirements stayed the same. Building for them now costs less than adding
them later.

### NIS2, as Dutch law

The Netherlands transposed NIS2 as the Cyberbeveiligingswet. The Senate adopted it on 7 July 2026
and it entered into force on **15 August 2026**.

Research organisations are in the directive's second annex, so an in-scope research organisation
is an *important* entity, the lighter of the two categories. The size threshold is 50 staff or
10 million euro. Penalties for important entities reach 7 million euro or 1.4 percent of
turnover. Counsel decides whether a particular SURF entity is in scope, and under which sector.

Articles 21 and 23 become engineering requirements. Article 21 lists ten risk-management
measures, and a platform can serve four of them directly: incident handling, supply-chain
security, vulnerability handling and logging. Article 23 sets the reporting clock: an early
warning within 24 hours, a notification within 72, and a final report within a month. The
engineering has to serve that clock, because a deadline can only be met if the evidence already
exists when the incident is found.

For higher education, the education ministry put a regulation out for consultation on 12 June
2026 that brings funded universities and universities of applied sciences under the law. Its
letter of 24 June 2026 names SURFcert as the intended incident response team, and sets no date
for the sector beyond "as soon as possible" after the law. Registration with the national centre
is an organisational duty that SURF holds.

### Cyber Resilience Act

Its first obligation started on 11 September 2026. A manufacturer of a product with digital
elements reports an actively exploited vulnerability in it within 24 hours, then 72 hours, and
then 14 days after a fix exists. The
rest of the regulation applies from 11 December 2027, and the obligations of an *open-source
software steward*, a lighter category for an entity that supports open-source software it does
not sell, apply from the same date.

Counsel decides which category this repository falls into, and the answer decides whether
anything is owed at all. Software supplied free and open source outside a commercial activity is
largely out of scope. A steward carries a security policy, coordinated disclosure and reporting
duties. The regulation asks a manufacturer for an SBOM, a vulnerability handling process, a
disclosure channel and updates, and this repository already produces most of that:

- an SBOM and build provenance attested on every release;
- a private reporting channel and a stated response window in `SECURITY.md`;
- a dependency review and an advisory audit on every change;
- a secret scan over files and history.

What is missing is a decision and a named person.

### Data Act

The Data Act has applied since 12 September 2025. If the runs service is offered to tenants as a data
processing service, its customers may leave and take their data and digital assets with them:
a switching process started on at most two months' notice and completed within 30 days, and from
12 January 2027 with no charge for it.

That is a design requirement, and this service meets it for the data.
`GET /runs/export?tenant=...` streams a tenant's whole corpus as newline-delimited JSON. A
manifest line says how many records follow, and then each line holds one run: its id, when it
was recorded and labelled, and the run in the shape the write path accepts. The manifest makes a
truncated download visible. The shape lets another instance replay the file, and not only read
it. A single run also comes in W3C PROV, OpenLineage or an RO-Crate, for a reader that is not
this service.

The rest of a switching process is still missing: an agreed format for the tenant's
configuration, and the platform-side steps for closing an account. Neither belongs to this
service alone.

## What the platform already produces

| requirement | what serves it here |
|---|---|
| automatic event recording over a system's lifetime | the run record, written while the run happens and never reconstructed afterwards |
| evidence that a record has not been altered | an audit log the service appends to with every change, chained per tenant with a hashed position and an anchored head, and `GET /runs/integrity?tenant=...` to verify it: an edited entry, a forged one, a removed run, a truncated tail and a smuggled row are each named. It detects an edit by anyone who does not rewrite the whole log, head included. It is neither a signature nor an append-only store |
| who a run acted for, what class of data it touched, who approved what | `principal`, `classification`, `isolation_tier`, `approvals` on every record |
| provenance of a performance claim | `label_source`, which refuses citability to a self-reported or convenience-scored outcome |
| evidence that a verdict came from a working instrument | `degraded` and `instrument` |
| reproducibility of a reported result | model, endpoint, precision, code revision and configuration fingerprint on every record |
| soundness of a comparison between configurations | `agentic_base.domain.validity` |
| data and workflow provenance in a standard format | PROV, RO-Crate and OpenLineage emission |
| dependency and supply-chain evidence | on GitHub, a dependency review, an advisory audit of the pinned set and a secret scan on every change, and an SBOM and build provenance attested on every release; on the platform, Dependency Track on every build |
| vulnerability handling | the same, plus Renovate, and a private reporting channel with a stated response window in `SECURITY.md` |
| access control and authentication | SURFconext and SRAM through the platform for people; for the callers that write and read runs, a bearer token per writer mapped to the tenants it may use, required on every data route and refusing when none is configured |
| log aggregation and retention | Loki and Prometheus through the platform |

The platform's own principles already require audit and reporting functions that demonstrate its
core controls, so most of the second half of that table is inherited.

## What is missing

- **Retention runs when a deployment turns it on, and nobody has decided the policies.**
  `agentic_base.domain.retention` decides which transcripts are older than a tenant's policy. It
  refuses a policy below the AI Act's six-month floor, and never raises it quietly. It erases by
  emptying the transcript, the principal and the approver identities, says so on the record, and
  stamps the row. The sweep skips only rows with that stamp, and a writer cannot set it.
  `agentic-base-retention sweep --apply` does this for every tenant under `RETENTION_POLICIES`,
  writes each erasure into the audit log, and skips and names a tenant with no policy.
  `agentic-base-retention erase` answers one person's request. The chart runs the sweep as a
  CronJob, off by default. The audit log holds the personal fields only as digests, so an erasure
  leaves it verifiable, and the verification reports the erasure. That lets the GDPR's right to
  erasure and the AI Act's duty to keep logs hold together. An erasure does not reach the fields
  the log keeps as values, or the writer's `extra`. The schema holds those fields to the work, and
  redaction covers `extra` at write time. The missing parts are organisational: the policy per
  tenant, and who is told what was erased.
- **The incident path has been walked once, on paper.** `incident-response.md` says which clock
  is which, who is told, and where each thing a report asks for lives. A tabletop against v0.3.4
  found that PyPI served a rebuilt wheel no attestation covered and that no release carried an
  SBOM. Release 0.4.0 fixes both, verified on the files PyPI serves. A walk of the service rows
  against a local instance found that nothing wrote the audit log. That is fixed. The rest is
  still missing: a named person for the software's vulnerability duty, an answer to the Cyber
  Resilience Act scope question, an account on the reporting platform, and a drill of the service
  rows against the deployed service.
- **Human oversight is recorded and not yet required.** Article 14 expects oversight measures for
  high-risk systems. The record carries approvals, overrides and interventions with who decided
  and when, and an endpoint to add one. Nothing yet makes a block obtain one before it acts.
- **The writer states the data classification, and the tenant does not yet set it.**
  Sensitive-data handling is the AI Factory's central commitment. Every run carries the class of
  data it touched and the isolation tier it ran under, and personal or health data on the
  community tier is refused. The tenant's use case does not yet set either value, so today the
  writer states both.
- **The chain is not a ledger.** It detects tampering by anyone who does not rewrite it wholesale.
  It is neither a signature nor an append-only store, and it must not be presented as either.
- **Nothing generates the conformity documentation.** Annex IV asks for a document. This
  repository holds the material for one, and nothing assembles it.
- **Article 50 is recorded and not yet met.** A person must be told they are dealing with an AI,
  and synthetic content must be marked machine-readably. For systems placed on the market before
  2 August 2026, the marking applies from 2 December 2026. Both happen where an agent speaks to a
  person, which is the channels block, and that block does not exist yet. The record exists.
  `disclosure` names how the person was told, and `content_marking` names the standard and
  identifier the output carries. Both default to `none`, so a corpus can separate runs that
  predate the answer from runs that lack it.

  For images, audio and video the Commission's draft code of practice names Content Credentials
  (C2PA) as its example, and there is an Apache-licensed implementation to adopt when the channels
  block needs one. For text there is no equivalent open format: the published schemes are either
  metadata beside the text, which does not survive copying, or proprietary token watermarking. A
  notice the person sees answers article 50(1): it tells them they are dealing with an AI. It does
  not answer article 50(2), which asks for output marked in a machine-readable way. So for a text
  channel `disclosure` records the notice and `content_marking` stays `none`. That `none` records
  an open gap. It stays a gap until a format exists or one of article 50's exceptions applies.
  This repository does not invent a standard to close it.
- **No decision on the Cyber Resilience Act.** Whether this is out of scope, or a steward's
  obligation from December 2027, is unanswered, and the answer changes who reports what.

## The summary for a conversation

The platform is well placed on evidence generation and poorly placed on process. Every obligation
that reduces to "record what happened in a way that survives scrutiny" is largely met, because
that is what this project is for. Every obligation that reduces to "have a procedure and follow
it" is not met. Most of those should not be met here, because they belong to an organisation and
not to a service.

The useful claim is therefore narrow. This layer makes AI Act and NIS2 evidence a by-product of
running the work, so nobody has to staff a separate project to produce it afterwards.
