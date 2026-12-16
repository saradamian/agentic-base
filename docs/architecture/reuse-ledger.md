# Reuse ledger

Every concern gets one of three verdicts. A verdict must rest on a checked fact: the component
exists, is maintained, and models the thing. An impression such as "feels commodity" or "we
already have one" is not a verdict.

| verdict | meaning |
|---|---|
| **ADOPT** | something maintained already does this. Use it. Do not write ours |
| **BRIDGE** | the standard covers the mechanism; we add a thin, named adaptor for our context |
| **BUILD** | nothing models this. It exists because our setting needs it |

A BUILD row carries a **revisit-when** condition, because a reason without an expiry stays in the
ledger after it stops being true.

## SURF internal, first choice

These rows were found by searching SURF's own repositories. They come first because they are
already run, already supported, and already have an owner.

| concern | component | verdict |
|---|---|---|
| source, CI/CD, package registry | GitLab, SURF's own instance | ADOPT |
| pipeline definitions for a Python service | the Developer Platform's pipeline component for Python applications | ADOPT for the deployment. The public repository cannot run it, so `.github/workflows/ci.yml` runs the gate's commands from `CONTRIBUTING.md` plus a lock check, and the deployment overlay carries the SDP one. Two pipelines for one gate is a P1 tension, named here so it is not mistaken for a choice; the commands are one list in `CONTRIBUTING.md` |
| container and Helm registry | Harbor, through the platform's container and Helm components | ADOPT |
| dependency vulnerabilities and SBOM | Dependency Track, through the platform's component | ADOPT |
| dependency updates | Renovate, the platform's runner | ADOPT |
| service catalogue, docs portal, tenant self-service | Backstage with TechDocs, the platform's | ADOPT |
| Kubernetes, namespaces, quotas, policy | the platform's clusters, Gatekeeper, its tenant template | ADOPT |
| metrics, logs, dashboards | Prometheus, Grafana, Loki (platform-provided) | ADOPT |
| API gateway | Kong | ADOPT |
| relational storage | PostgreSQL as a tenant resource | ADOPT |
| object storage | MinIO as a tenant resource; SRAM S3 where tenancy follows SRAM. MinIO's community edition is no longer maintained: its repository was archived on 25 April 2026 | ADOPT, open until the platform says which object storage it will offer |
| secrets | SDP secret management, per its guide | ADOPT. It is the fix for secrets-in-job-scripts |
| identity and collaboration groups | SURFconext, SRAM | ADOPT |
| shared model inference | AI-hub, SURF's inference service | ADOPT where it serves the model needed |
| Slurm access from services | slurmrestd, the scheduler's own REST API with a published OpenAPI specification, plus a thin site wrapper. Surveyed 2026-09-13: three hand-written REST clients exist at SURF (an inference service, the AI4Science prototype, an internal stub) and one SSH backend (agentic-env) | ADOPT the REST API and generate the client from its specification; the wrapper is one package in the **hpc block**, not this repository (`archive/docs/architecture/blocks.md`) |
| software environments on HPC | EasyBuild, SURF's easyconfigs, EESSI | ADOPT |

## External, where SURF has no internal equivalent

| concern | component | verdict |
|---|---|---|
| span vocabulary for agents, tools, models | OpenTelemetry GenAI conventions plus OpenInference | ADOPT. Pin a version: they moved to a dedicated repository in June 2026, and its first release, v0.1.0 of 21 November 2026, marks every attribute Development and has no stable schema URL |
| experiment tracking and GenAI trace UI | MLflow | ADOPT. Note it is not yet an SDP component, so adopting it means proposing it as one |
| data and workflow provenance formats | W3C PROV, RO-Crate, OpenLineage, Croissant | ADOPT. Emit the standards, never a private format |
| inference engine | vLLM | ADOPT |
| reproducible agent benchmarking | HAL | ADOPT as the harness. It has three execution backends, none of them HPC, which is where we bridge |
| rollout / RL training | verl, SkyRL, Agent Lightning | ADOPT as trainers |
| agent security taxonomy | OWASP Top Ten for Agentic Applications, and for agentic skills | ADOPT as the conformance target |
| retry and backoff | tenacity | ADOPT |
| dependency advisories on the public repository | GitHub's dependency review, `pip-audit` (Apache-2.0) over the exported lock, and Renovate through its GitHub app | ADOPT. They cover what Dependency Track covers on the platform, for the repository the platform does not build |
| credential scanning of files and history | gitleaks (MIT), as another SURF repository runs it | ADOPT, with one rule added for a key in the shape a SURF service issues: measured, gitleaks misses it, and GitHub's generic patterns need paid Secret Protection. The rule is the redaction layer's own pattern, and a test holds the two together. The binary is pinned by version and checksum, and not through the action, which needs a licence key for an organisation-owned repository |
| personal-data detection and redaction | a language model on SURF's inference service for people and places, GLiNER (Apache-2.0) as the fallback, patterns for the rest. Microsoft Presidio was adopted and then removed | ADOPT GLiNER; the rest is in the source audit below. Presidio is not adopted: with names from a model its remaining job is patterns, and for that it brings spaCy, 56 packages and 285 MB, and its anonymizer pins cryptography below a release with six advisories |
| site identifiers in a tree that is about to be published | nothing. gitleaks reads credentials, the redaction layer reads personal data, and a hostname, a home directory or an organisation slug is neither | BUILD, and deliberately small: `tests/test_public_hygiene.py`, by shape and with no word list, with a planted example per detector. It calls the redaction layer's `PatternDetector` for the checksummed money and identity shapes, and carries no second copy of them, and leaves credentials to gitleaks, which also reads the history. People's names are in no gate: the only detector for them needs a model, and a gate that goes permissive when an endpoint is unreachable is worse than none. Revisit when a maintained scanner takes an allow-list of hosts a repository may name |

## Build, and only these

| concern | why nothing else does it | revisit when |
|---|---|---|
| **run record with label and instrument provenance** | trackers record outcomes, not who decided them or whether the decider was working. A corpus that cannot name its scorers can be neither cited nor trained on | a tracker adds a first-class evaluator-provenance field. Watched since October 2026 and checked again on 1 December 2026: TRACE v0.2 (Linux Foundation, developer preview) and three IETF drafts now carry the principal, an approval and the data class between them, as **Checked against the world** below says. None of them carries the disclosure, the content marking, the isolation tier or the scorer. ISO/IEC 24970, on AI system logging, is under publication, and its fields are not yet checked. When one of the drafts becomes an RFC, or a standard is published, export to it beside PROV and OpenLineage, and do not adopt its storage |
| **comparison validity** | no experiment tracker adjudicates whether a contrast is sound, and we found no reporting standard in agent evaluation that asks for the per-arm accounting that would show it. The check is ours; the accounting is CONSORT's flow diagram, and the decision is a score interval on each exclusion-rate difference (per channel, pooled so free-text channel names cannot dilute a gap, and over items an arm never attempted), with "too little data" as its own verdict. The flow diagram and the interval are both adopted as standards below, and not reinvented | any tracker ships arm-correlated missingness detection, or an agent-evaluation reporting standard mandates a per-arm exclusion flow |
| **agentic execution on batch-scheduled HPC** | the published position is that rollout training does not work on Slurm, for four named reasons: no service discovery, jobs must terminate, no component-level recovery, no dynamic scaling. A national facility cannot leave Slurm | Slurm grows service-level primitives, or the workload moves to Kubernetes |
| **cross-replica request placement** | **ADOPT on Kubernetes.** The Endpoint Picker in the Gateway API Inference Extension routes on queue depth, KV-cache utilisation, prefix-cache locality and adapter affinity, which is the same signal set we arrived at independently. Build only where there is no cluster to run it on | already the case wherever Kubernetes is available |
| **the join across planes** | tying a trajectory to the replica that served it, the weights that produced it and the bytes it read, keyed on content hashes. Each plane's tooling knows its own plane only | an exporter publishes the join, at which point delete ours |
| **energy as a first-class axis** | tokens price an API, GPU-seconds price an allocation, joules are physical. A run that spends more wall clock on the same accelerators emits no extra tokens and still costs more | scheduler accounting exposes per-job energy reliably everywhere we run |

## Standards adopted as standards

Not every reuse is a package. These are reporting standards whose vocabulary and mandatory
artifacts we adopt, because a reader from that field should recognise what they are looking at.

| concern | standard | verdict |
|---|---|---|
| per-arm accounting behind a contrast | **CONSORT** (2001; 2010 revision), the flow diagram: assessed, excluded with reasons, analysed, per arm. **CONSORT-AI** (2020) is the extension for AI interventions | ADOPT the vocabulary and the artifact. `agentic_base.domain.validity.flow_by_arm` produces it; `ValidityReport.flow` carries it. The only PyPI package named `consort` is a music-notation tool, so there is nothing to install |
| intention-to-treat vs per-protocol | CONSORT's two analysis populations | ADOPT as the names for the full split and the paired set. `paired_items` is per-protocol and is the wrong denominator for a score for exactly the reason CONSORT gives |
| the interval on a rate difference | **Wilson (1927)**, the score interval for one proportion; **Newcombe (1998) method 10**, the square-and-add combination of two of them for a difference | ADOPT the published formulas. `wilson_interval` and `newcombe_interval` implement them in plain `math`, because the library half installs without numpy or scipy, and the tests hold them to the values printed in Newcombe's Table II |
| the test on a paired difference | **McNemar (1947)**, in its exact binomial form | ADOPT. `exact_mcnemar` doubles the binomial tail in integer arithmetic; the tests pin it to tails worked by hand |
| the interval on a paired difference | **Newcombe (1998) method 10** for paired data, with its continuity correction on the correlation | ADOPT the published formula. `paired_difference_interval` reproduces the five worked rows of NCSS PASS chapter 102 to five decimals, and equals `newcombe_interval` when the correlation corrects to zero |
| a difference with missing outcomes | **Manski (1990)**, worst-case bounds | ADOPT. Every excluded outcome is set to its worst value, then to its best. The bounds assume nothing about why a run was excluded |
| several contrasts against one baseline | **Holm (1979)**, the step-down correction | ADOPT |

## Source audit

Every module under `src/agentic_base/` is checked against the question this file exists to ask: does
something maintained already do this? `tests/test_reuse_ledger.py` fails when a module has no row.

| module | finding | verdict |
|---|---|---|
| `observability/conventions.py` | imports `openinference-semantic-conventions` and the OpenTelemetry incubating `gen_ai` attributes, with literal fallbacks when neither is installed | ADOPT, as the row above says. Pin the versions |
| `observability/tracing.py` | the SDK's FastAPI instrumentation and an exporter chosen by the standard `OTEL_*` variables | ADOPT. Nothing here is a private knob; the one decision of ours is that no endpoint means record-and-drop, and never a default address that nobody listens on |
| `utils/logging.py` | structlog plus `asgi-correlation-id`, from the golden-path template | ADOPT |
| `llm/resilience.py` | retry predicates and a transport pool; the loop belongs to tenacity | ADOPT, correctly split |
| `migrations/schema.py` | the schema versioned with Alembic, shipped in the package, applied by `agentic-base-migrate`, and checked on start: a local SQLite file is migrated, any other database must already be current | ADOPT Alembic. The start-time refusal is ours, because Alembic migrates when asked and says nothing when nobody asks |
| `mcp/server.py` | the official `mcp` SDK, 2.x, in the `service` extra: framing, handshake, transports and tracing are the SDK's. Ours are the four tools, the pure dispatch, and the observer seam run as the SDK's own middleware (`recording.ObservingMiddleware`), applying a result rewrite to the structured copy as well as the text; a tool error is raised so the SDK marks it, and a long transcript is served in pages whose size the deployment and the caller set | ADOPT. It hand-rolled the protocol for a week while this row said ADOPT, which is what the ledger test now catches |
| `code_policy/policy.py` | an AST pre-filter, deliberately not an isolation boundary. **RestrictedPython** (9.0, 2026-11, Python 3.11 to 3.15) covers the runtime half, guarded builtins and attribute access, and has twenty years of public attacks and fixes behind it | BRIDGE. Keep the zero-dependency pre-filter in the library half. Any executor added to this repository adopts RestrictedPython for the runtime guard, and does not extend this file |
| `security/netsec.py` | SSRF validation and DNS pinning, for a text (`safe_fetch_text`) and for a stream (`open_checked`). The one wrapper that did this, `advocate`, last released 2020-07 and targets `requests` | BUILD. Revisit when httpx ships an SSRF-safe transport or a maintained library appears |
| `hpc/job_result.py` | a delimited single-line base64 result channel over Slurm stdout | BUILD. submitit and Parsl also return a job's value, but through a file on a filesystem the compute nodes share, and both must be installed where the job runs. This module reads the value from standard output and needs nothing installed in the job. Revisit when Slurm exposes a result channel |
| `hpc/sacct.py` | one job's accounting row from `sacct --parsable2`, read by column name, with the unit separator as the delimiter so a job name cannot shift a field, and a row whose field count is wrong refused | BUILD, small. `sacct --json` gives the same row as JSON, but its shape is set by the data_parser plugin and changes between Slurm releases, while the named `--format` columns have not. The ledger's Slurm row adopts slurmrestd for services; this module is for a writer that has only the command line. Revisit when the REST API is reachable from where records are written, and read the job through its generated client |
| `hpc/eacct.py` | per-step energy from EAR's `eacct` table, columns found by name, a row that a space in an application name would shift dropped, and the largest step taken and never a sum | BUILD. EAR publishes no reader. `eacct` is also said to write CSV (`-c`), which would remove the shifted-row case; that output has not yet been checked on a cluster. Revisit when it has |
| `hpc/slurm_record.py` | a finished job as a `RunRecordCreate`: Slurm's final states mapped to a status and failure kind, the source key made of the cluster, the job id and the submit time, the allocation and the energy rule kept in `extra`, the job name, comment, login name and account left out, and no record for a job that never started | BUILD. The mapping is onto this repository's own record; no scheduler integration knows it. Revisit when Slurm or a site tool emits finished jobs in a standard this repository already reads, such as OpenLineage, and map from that instead |
| `domain/validity.py` | see the standards table | BUILD the check, ADOPT the standard. Revisit when the build table's row for comparison validity says to |
| `domain/contrast.py` | the paired difference with its interval, McNemar's exact test and assumption-free bounds, in the standard library. Checked 2026-11-30 against statsmodels 0.15.0: Wilson's interval, Newcombe's interval for independent samples and McNemar's exact test agree with this module to 3 × 10⁻¹⁶ on 13,372 cases. statsmodels' only paired interval is still a private risk ratio, and scipy has no paired interval at all. The library half takes no statistics dependency | BUILD the arithmetic, ADOPT the published methods in the standards table. Revisit when a maintained, dependency-light package carries Newcombe's paired score interval |
| `adapters.py` | JSONL rows, CSV tables (spreadsheets, MLflow `search_runs` exports) and Inspect AI eval logs (the `.json` document and the `.eval` zip) read into the shape `domain/validity` checks and `domain/outcomes` judges, standard library only; a record with no readable verdict goes to the `no_verdict` exclusion channel and is not analysed | BRIDGE. The log schema is Inspect's. It is read with `json` and `zipfile`, because importing `inspect_ai` would add its dependencies to the library half's four, and an adapter must not raise that count. Revisit when Inspect publishes a dependency-light log reader to import instead |
| `cli.py` | `agentic-base check`: the validity verdict and the citability summary over logs the caller already has, exit-coded so it gates a CI job: 0 only when the check both passed and could have flagged. `agentic-base calls`: the call log of the tool servers, per tool, and the failed calls with their arguments | BUILD, and deliberately thin: every decision is the domain's, the command only reads files and prints. Revisit when an experiment tracker's CLI adjudicates a contrast, and then point this command at it |
| `demo.py` | the uneven-timeout scenario generated in memory and printed beside the checked verdict, or written out as the example runs (`--jsonl`), shipped inside the wheel so the README's first commands work from a bare install | BUILD, a worked example held to its output by `tests/test_demo.py`. Revisit when the runnable examples ship in the distribution some other way |
| `auth.py` | bearer tokens mapped to the tenants each may use, checked on every data route, refusing by default | BRIDGE: FastAPI's `HTTPBearer` carries the scheme; the tenant grants are ours, because no platform component yet says which tenants a caller may write. Revisit when the gateway passes a verified identity with tenant claims from the federation, and check the claim instead of a token |
| `client.py` | an httpx client for the service's write path: four write calls (`record`, `record_batch`, `approve`, `label`), a context manager and `git_revision` | ADOPT httpx. The module calls the service's API and nothing else |
| `config.py` | `pydantic-settings` over environment variables | ADOPT |
| `db.py` | engine and session from SQLModel | ADOPT |
| `limits.py` | a settings object read through a cached accessor | ADOPT `pydantic-settings`. The accessor is the fix for import-time constants and is ours |
| `main.py` | FastAPI, the Prometheus instrumentator, correlation ids, structlog | ADOPT, all from the golden-path template |
| `routers/health.py` | liveness and readiness | ADOPT, template |
| `retention_sweep.py` | the retention policies per tenant, the sweep that erases due transcripts and logs each erasure, and an erasure for one request, as `agentic-base-retention` | BUILD, over the domain's rules. Revisit when the platform offers retention as a tenant resource that can be told which fields are personal |
| `routers/runs.py` | the write path that refuses an outcome without a scorer, the batch write that locks a tenant's chain once for many records (D13), the validity endpoint, a run served in any of the three provenance standards, the endpoint that records an approval, and a tenant's corpus as one export | BUILD. Measured 2026-09-12: MLflow accepts an unsourced outcome from any client and stamps it `CODE/default`, so the refusal has to live at a boundary of ours. Revisit when a tracker refuses an unsourced outcome at its own API |
| `recording.py` | the observer seam a served call passes through | BRIDGE. `mcp` 2.x ships `ServerMiddleware`, the same seam for that transport; `ObservingMiddleware`, here beside the seam, adapts ours through it, so any server built on the SDK passes one observer and every served call reaches it. It reads the request and the result by their shape and imports nothing from the SDK, so a consumer pays no dependency for it (D8); this repository's server tests run it against the real SDK. Until 0.8.3 it lived in `mcp/server.py`, behind the service extra, and each server outside this repository wrote its own. The middleware adds what joins a call to the rest: the request id, the client, the caller's `_meta` keys (an agent's run id among them), the trace and span ids, and a failed call's error text. `JsonLinesObserver` is the one recorder kept here, for a server with nowhere else to put its calls, with no dependency. Since 0.9.0 it writes by default, one file a month under the user's state directory, unless the variable in `CALL_LOG_VARIABLE` names a file or says `off` (D12). A call record's fields have one definition, `call_context` and `call_outcome`, which the middleware and a relay in front of any other server both use, and a line's shape is published as `call_log_line.schema.json`. `read_call_log` and `summarise_calls` read it back for `agentic-base calls`; a log of a few thousand lines a month needs no query engine. Revisit when servers export spans |
| `domain/run_record.py` | the table behind the BUILD row above | BUILD, see the build table. Revisit when that row says to |
| `domain/outcomes.py` | the label vocabulary, the rules over a structural protocol, and the fields the cross-cutting capabilities write: principal, classification, isolation tier, redaction, approvals, disclosure, content marking | BRIDGE onto MLflow's assessment source for the label; see the store question below. The other fields are ours: no tracker has a place for who approved what, what class of data a run touched, or whether a person was told they were dealing with an AI |
| `domain/epochs.py` | declaring that a revision changed a field's meaning, and which versions of an imported component are equivalent, and refusing to pool across either | BUILD. No tracker records a dependency version as a pooling key. Revisit when one does |
| `domain/retention.py` | how long a transcript is kept, the AI Act's six-month floor enforced by refusal and never by clamping, and an erasure that empties the transcript and leaves everything the hash chain covers | BUILD. The two regimes are reconcilable only against this record's own shape: which fields are personal and which are evidence. Revisit when the platform offers retention as a tenant resource |
| `domain/audit.py` | the log the service appends to on every create, label and approval: a snapshot of the audit fields, chained per tenant, with a unique constraint that makes a fork impossible, and the check that compares each run to its latest entry | BUILD, for the same reason as the chain below: a snapshot per change is what lets an outcome attached later stay verifiable. Revisit when the store moves to a database with native tamper evidence, and delete it with the chain |
| `domain/integrity.py` | a hash chain over audit fields, `hashlib` only | BUILD, deliberately modest. Revisit when the store moves to a database with native tamper evidence, and then delete this module. Revisit also when each tenant's head can be anchored outside the database: an RFC 3161 timestamp (rfc3161-client) or a SCITT transparency service (RFC 9943) would then reveal a rewrite made before the last anchor |
| `hpc/clusters.py` | cluster facts as YAML data with a no-secrets guard | ADOPT PyYAML and pydantic; the profile schema is ours and small |
| `llm/health.py` | a probe that asks for a completion and does not trust a status code | BUILD. vLLM now documents `/health_generate`, which checks that every engine rank can run the model, and recommends it for readiness. The probe stays, because an endpoint behind a gateway may not pass that route on. Revisit when the gateway in front of the inference service passes such a signal on |
| `provenance/emit.py` | W3C PROV through `prov`, OpenLineage through `openlineage-python`, a Process Run Crate through `rocrate`; the outcome's scorer and authority ride as declared extensions with a schema file each | ADOPT the three libraries and the profile. The facet is a BRIDGE, and `docs/schemas/OutcomeRunFacet.json` is its contract |
| `provenance/mlflow_export.py` | a run as an MLflow trace plus a feedback assessment, through MLflow's own client with an explicit experiment, every record field as a span attribute, idempotent by a run-id tag, and a command that exports a tenant; the authority rides in assessment metadata because the schema has no field for it | ADOPT MLflow for the trace UI and as an export target; the metadata keys are the BRIDGE. Revisit when MLflow's assessment source carries authority natively |
| `redaction/redact.py` | the seam: which transcript fields are text, span replacement, that the record names every instrument that ran and how much it examined, and that a writer's own redaction is not overwritten | BUILD, deliberately small. No redaction library knows a run record's shape. Revisit when the record's transcript is stored in a standard message format a redactor already walks |
| `redaction/patterns.py` | credentials, contact details, IBAN, card numbers, IP addresses and the Dutch citizen service number, by shape and checksum, standard library only; the credential set merges agentic-env's two corpus scanners | BUILD. Presidio does this and pulls in spaCy, 56 packages and 285 MB, for a names layer we do not use; detect-secrets covers credentials only. Revisit when a maintained, dependency-light library covers both |
| `redaction/llm.py` | people and places from a model behind an OpenAI-compatible endpoint, over httpx with `llm.resilience`'s retry predicates and two attempts of its own; JSON-schema output, fenced input, pieces, cooldown | BRIDGE: the endpoint is the inference service's, and the protocol is OpenAI's. Two attempts are not a retry policy, so the module keeps its own loop and the library half does not take tenacity as a fifth dependency. Presidio's LangExtract path was not taken because it adds a library for one request shape |
| `redaction/gliner.py` | the fallback: a GLiNER PII model in process, GPU when present | ADOPT GLiNER. The capitalisation filter on person spans is ours, because the model tags role nouns as people |
| `redaction/layered.py` | patterns always, masking before a model sees the text, primary then fallback, closed when neither answers | BUILD. The fail-closed rule belongs to the record and to no detector. Revisit when the platform offers a redaction service with the same guarantee |
| `redaction/configured.py` | the service's redactor built from `pydantic-settings`, once | ADOPT `pydantic-settings` |
| `tools/decorator.py` | declaring a tool from the function that implements it | BRIDGE. The `mcp` SDK derives a wire schema from a signature for its own server. This derives the in-process `Tool` of `tools/types.py`, which a consumer's registry and a server both take |
| `tools/types.py` | the in-process tool contract | BRIDGE. `mcp.types.Tool` is the wire schema; this is the in-process one it is derived from, and the names must match across backends (D1) |

## Outside the package

| part | finding | verdict |
|---|---|---|
| `scripts/overlay.py` | composes, checks and syncs a deployment overlay with git, standard library only, so it runs in any pipeline image | BUILD. `deployment-overlay.md` says why a submodule, a subtree and a template do not fit. Revisit when the platform's pipeline can build the software from a subdirectory |
| `charts/app/` | a Helm chart from the `helm create` scaffold, with templates of ours for the migration job, the retention job, the network policy, the disruption budget and the alert rules | ADOPT Helm |
| `.github/workflows/` | GitHub Actions, each action pinned by commit: checkout, setup-uv, CodeQL, Scorecard, dependency review, pip-audit, the SBOM, build attestation and PyPI publishing. `release-drift` and `label` are short scripts of ours | ADOPT. The gitleaks binary is pinned by version and checksum, as its row above says |

## The rule this file encodes

A private copy of a shared concern does not fail loudly. It drifts, and the drift surfaces as a
measurement artifact somewhere far from the copy. When a row here says ADOPT and our code does it
anyway, that is a defect.

## Checked against the world

Verdicts above are re-examined against what is published, and a verdict that moves is recorded
here with its reason, and never edited quietly. Three of the moves went against us.

**A label's source is not our idea.** MLflow's assessment model already attaches a source to every
judgement, typed as human, LLM judge, or code. The claim that nobody records label provenance was
wrong and is withdrawn. What survives is narrower and still load-bearing: that taxonomy separates
judgements by *modality*, so a convenience checker and a benchmark's authoritative harness are
both `CODE` to it, and on our own corpus those two disagreed in both directions with roughly a
quarter of the disagreements running in the flattering direction. Modality cannot tell you whether
a number may be cited. The field is also optional, and optional provenance is not supplied. That
is an argument by analogy, and no measurement of MLflow: the corpus in D5 of `docs/decisions.md`,
where 43% of outcomes named no scorer, was produced by *our own* optional field. So
`LabelAuthority` is a **BRIDGE** and no **BUILD**, and `mlflow_source_type` exists so a record
exports into their schema instead of a private one.

**HAL complements this work.** It went to ICLR 2026 on 21,730 rollouts and independently found
scaffold choice multiplying cost roughly tenfold, which corroborates our inversion result. The
division is clean: HAL varies the model and holds the scaffold, and we vary the scaffold and hold
the model. HAL standardises a harness, which works when you own the harness and stops working when
tenants bring their own. The arm fingerprint is for that case. ADOPT stands, and we cite HAL.

**The agentic serving profile has been published by someone else.** There is now work on KV cache
management for serving coding agents specifically. "Agentic inference is a distinct prefill-heavy
workload" is no longer ours to claim. What remains ours is cross-replica placement on bare-metal
Slurm, which every upstream implementation assumes Kubernetes for, and the acceptance argument
that throughput is non-monotonic in concurrency so utilisation scores the collapse as healthy.

**One thing to carry to the AI Factory's requirements.** Evaluation is being discussed as a
compute bottleneck in its own right. The acceptance suite has no agentic workload and no
evaluation workload either; `archive/docs/architecture/cross-cutting.md` says so as its sixth sentence.

**MCP moved under us.** The SDK went to 2.x for the 2026-07-28 protocol, with OpenTelemetry
tracing on by default and an in-memory client for tests. This repository serves on it, in the
service extra, and only the four tools and the pure dispatch remain ours. The SDK traces through
the API's global provider, so `configure_tracing` sets it, and a test proves that an SDK span
reaches the exporter. The recording seam runs as the SDK's own `ServerMiddleware`, so the
`recording.py` row's BRIDGE is real. Since 0.8.3 the adapter sits in `recording.py`, so a server
outside this repository reaches it without the service extra.

**The AI Act dates moved, and the requirements stayed.** The Digital Omnibus defers the Annex III
high-risk obligations to 2 December 2027 and Annex I to 2 August 2028. GPAI provider duties have
applied since 2 August 2025, and the Commission's enforcement powers since 2 August 2026.
`integrity.py` and `compliance.md` say so.

**The Dutch Cybersecurity Act is in force.** It has applied since 15 August 2026. For higher
education, a regulation has been in consultation since 12 June 2026, and the education ministry
sets no date beyond "as soon as possible" after the law.

**The Cyber Resilience Act's reporting duty started on 11 September 2026.** Whether it reaches
this package is open, and `compliance.md` says what either answer would ask for.

**RestrictedPython had a complete sandbox escape** (positional-only parameters, fixed in 8.3). It
does not change the BRIDGE verdict, and it is the reason the pre-filter's docstring says what it
says: nothing at this layer is an isolation boundary.

**The GenAI conventions are Development, in their own repository, on their own cadence.** Not one
attribute is marked stable. That is no reason to wait, because this is the window in which
proposals are accepted. Both vocabulary packages are pinned in the service extra, so the
literal fallbacks are not what runs in the suite, and a test holds every fallback literal to the
installed value. The two attributes this repository keeps carrying as extensions, scaffold
identity and label authority, are written up in `archive/docs/architecture/proposals.md`, ready
to file with the Linux Foundation's Agentic AI Foundation, where MCP and the conventions now live.

**The principal and the approval are no longer ours alone.** This was checked against the drafts'
own texts on 1 December 2026. `draft-sharif-agent-audit-trail` has required a principal since revision
-07. The principal holds a field for the grant the agent acted under. Since revision -10, from trust level
L2 up, that field must reference a grant that can be verified without the agent.
`draft-gilda-wimse-agent-audit-record-02` records an authorization decision. It can also record the kind of
act a person took on the request before or at that decision: observation, check, decision or release. Both
are individual drafts. The one working-group draft, the WIMSE group's `draft-ietf-wimse-aims-01`, requires
audit events to name the authorization decision, and the delegated subject when there is one. TRACE v0.2 already
carried the data class. None of them carries the disclosure, the content marking, the isolation tier or
the scorer, so the BUILD row for the run record now stands on those four and on the refusal at the write
path. When one of the drafts becomes an RFC, the export will map `principal` and `approvals` onto it, as it
maps the record onto PROV and OpenLineage now.

**ISO/IEC 24970, on AI system logging, is under publication.** Catalogue listings show it at stage
60.00, under publication, since 24 October 2026. One lists its European adoption as FprEN ISO/IEC 24970, a
final draft. Its text is not public, and its fields have not been checked here. When it is published, map
the record onto it field by field, and add an export where it defines a format.

**The conventions' first release renames nothing this repository uses, and still has no scorer.** Version
0.1.0 of the GenAI conventions, released on 21 November 2026, renames none of the attribute names this
repository uses. It removes `gen_ai.agent.version` from the internal `invoke_agent` span. It also requires
structured values for `gen_ai.system_instructions` and `gen_ai.tool.definitions`. This repository defines
those three names and sets none of them. Its evaluation event, `gen_ai.evaluation.result`, carries a score, a label and an explanation, and
says nothing about who or what scored. A label's authority stays an extension of ours.

## The store question, measured 2026-09-12

The ledger says **ADOPT MLflow** and this repository carries its own run store. Whether the
*store* is load-bearing, or only the *write-path rule*, was left as three measurable checks. They
were run against MLflow 3.16 with a SQLite backend, using MLflow's own client, and the script is
one screen long.

| check | result |
|---|---|
| 1. Does a refusal at our boundary survive the round trip, or can a client write past it? | **A client writes past it.** `log_feedback` with no source is accepted and the store records `source_type=CODE, source_id=default`. The SDK's own default supplies the scorer the caller did not |
| 2. Can the authority vocabulary be reconstructed on read? | **Yes.** Carried in assessment metadata under `agentic_base.*` keys, it comes back intact, and the two modalities that collapse to `CODE` are told apart by it |
| 3. Can a reader tell a reconstructed authority from a natively stored one? | **No.** There is no native field, and an assessment written by a raw client with the same metadata is byte-identical in every field the store exposes. The store records no writer identity |

So the store stays, and a measurement now gives the reason: the property
this platform exists to guarantee, that an outcome cannot be recorded without naming its scorer,
is enforced at exactly one place, and MLflow's API is not that place. MLflow remains ADOPT for
what it is good at, the trace UI and the export target, through `mlflow_source_type`. Revisit
when MLflow makes the assessment source mandatory at the API and records who wrote it, since
both of the failing checks would then pass.
