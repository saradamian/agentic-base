# Decisions

This page keeps short records of choices that are cheap to make now and expensive to reverse.
Each one is here because getting it wrong in a previous project cost something specific. That
project is agentic-env, the agent runtime this repository came out of, and the decisions below
call it the predecessor project.

## D1: Identical capability, identical tool name

When two backends implement the same capability, they register the same tool name. A filesystem
on a host and a filesystem inside a container both expose `read_file`. There is no
`docker_read_file`.

The reason is telemetry. Aggregating by tool name across backends only works if the names match,
and once two names exist for one capability every downstream count needs a translation table that
nobody maintains. There is no agent in this repository yet, so there is nothing to enforce and no
test to write. A test with one backend would be a guard that cannot fail, which is the first
thing this project is supposed to avoid. Until there is code to hold it, this written rule is
the artifact.

## D2: Pass resolved configuration, never a name to resolve again

A component that receives the name of a configuration and looks it up downstream will resolve it
differently from the caller, and nothing will look inconsistent anywhere you can read.

In the predecessor project an experimental arm labelled as having a behaviour disabled ran with it
enabled for a whole campaign, because the caller passed a preset's name and the component below
re-resolved that name to the stock preset. One published contrast was invalidated. Since then
every component receives the resolved object and never a name.

This matters more on a platform with layered environment variables, mounted configuration and a
template someone else wrote, because there the same name resolves differently by design.

## D3: Three-valued outcomes, never collapsed

Anything that reports a determination reports yes, no, or could-not-determine. The third value is
never folded into either of the others.

`ValidityReport.could_have_flagged`, `ChainVerdict.could_have_failed`, `Epoch.UNKNOWN` and
`ResultState.CORRUPT` are all the same decision, and so is the service answering 503 when no
redaction detector could run instead of writing the transcript as if one had. A probe whose
failure returns zero manufactures a plausible answer out of a measurement failure, and the caller
cannot tell it from the real thing.

## D4: Report the denominator

Anything that scans, counts or checks reports how much it examined alongside the result, so a
zero reads as a zero and not as silence.

A scan that returns nothing because its filter matched nothing is indistinguishable from a scan
that returns nothing because there was nothing to find, unless it says how many things it looked
at. `ValidityReport` counts the arms, channels and observations it read; a retention sweep says
how many records it examined; `extra.redaction` counts the strings each detector handled.

## D5: Provenance is required at the point of recording

Optional provenance is never supplied. People leave it out while they get one thing working,
with no bad intent, and it stays out.

So `tenant` and `code_revision` have no default, and an outcome cannot be recorded without naming
the scorer that produced it. In the predecessor project, 33 trace stores held 10,920 recorded
outcomes: 6,178 attributed to a convenience checker, 4,742 with no scorer at all, and none
attributed to the authoritative one. A scorer cannot be assigned to a verdict afterwards.

## D6: A detector looks for the artifact and ignores descriptions of it

A check that looks for a marker string will match any text that describes the marker, including
the system's own documentation of itself.

A detector for whether guidance had been injected into a prompt matched every prompt in both arms,
because the prompt teaches the model about the injected section and quotes its header inline. The
verdict was implausible enough to be investigated. A less surprising false positive would have
stood. Every system that documents itself has this property, so the rule reaches beyond that
one prompt.

## D7: No memory, skill or experience subsystem

There is no memory, skill or experience subsystem here, even though the mechanism matters.

In the predecessor project those subsystems were measured. A tree search ran with its evaluator
defaulting to off for an entire campaign, so it was not searching. A retrieval layer normalised
similarity by the length of the entry, so thorough entries could not be retrieved at all while
thin duplicates could. When the injection mechanism was finally measured properly it moved
outcomes in both directions, with identifiable causes on both sides, so the honest finding is that
the mechanism is real and its sign depends on whether the content fits the task's cost structure.

The conclusion carried here is that the mechanism is worth having and the content is something
each domain measures for itself. This platform records experience so that a future learning claim
can be tested. Filling this section with an unmeasured subsystem to avoid an empty one is the
mistake that produced the campaign above.

## D8: The library half is importable by its consumers, and that fixes its floor and its dependencies

This repository is two things: a service that runs on the platform, and a library that other
people import. The second is the whole point of the layer. Code is supposed to move from
`agentic-env` to here, and that only works if `agentic-env` can import what moves.

On the day this was checked, it could not. The package declared Python 3.14 against a consumer
whose floor is 3.10, so the import would have failed outright on the workstation where its cells
run. Its core dependencies were a web framework, a migration tool, a Prometheus instrumentor and a
Postgres driver, so importing a URL-safety helper would have pulled all four into a benchmark cell
inside a task container with no route to a database. Neither problem was visible from inside this
repository, because everything here is the service.

So the split is explicit. The library half takes pydantic, pydantic-settings, httpx and PyYAML,
and nothing else. The service half is an optional extra. The declared Python floor stays at or
below the consumer's: 3.11 since 0.11.0, against `agentic-env`'s 3.13.

Two consequences are worth stating, because they are the parts that get undone later.

The rules are functions over a structural protocol, so they run on any record with the right
fields. A consumer keeps its own record type and still gets `is_citable`, `is_excluded` and
`exclusion_channel`. If applying the discipline required adopting the storage, the discipline
would not travel to other projects.

The portable surface is a list in `tests/test_portable_surface.py`, where a test reads it.
The test checks that every portable module parses under the consumer's grammar, uses no
runtime name newer than the floor, and loads no service dependency when imported, that the
declared floor still admits the consumer, and that the linter targets that floor.
The import check runs in a fresh interpreter on purpose. In-process, it would pass whenever an
earlier test had already imported SQLModel, so it could not fail. Each of the five checks was
verified to fail when broken.

## D9: Spend requiredness where the information is unrecoverable

A field is required here when losing it cannot be repaired later, and optional when it can. That
is the whole rule, and it decides cases that would otherwise be argued one at a time.

| field | recoverable after the fact? | required |
|---|---|---|
| `label_source` | no. Once a run is over, nothing says which checker produced its verdict | yes |
| `code_revision` | no. A deployed tree may have no `.git`, and the record outlives the checkout | yes |
| `component_versions` | no. A fingerprint governs flags and cannot see an imported version | yes when one exists |
| `tenant` | yes. Reconstructible from model, paths and timestamps | no |
| `created_at` | yes. It has a default | no |

The rule came out of a disagreement, and that is why it is trusted. A
review argued that requiring `tenant` is multi-user infrastructure for one and a half single-user
consumers, and that the field would hold the same constant string forever: a required field
carrying no information, which is the failure the scorer rule exists to prevent, one field over.
The parallel is fair and the conclusion is still wrong, because the cost of being wrong about a
tenant is a backfill and the cost of being wrong about a scorer is a corpus nobody may cite.

A second argument was available and is deliberately not used: the declared destination is a
multitenant facility, so the constant string is expected to stop being constant. This repository
distrusts arguments from a future deployment. The asymmetry above carries the decision.

So the next field needs no debate. Ask whether the information can be
reconstructed from what will still exist. If it cannot, refuse the write without it.

## D10: No block lives in this repository

This repository is the contracts layer. The capability blocks that an agent calls (hpc,
inference, knowledge, data, stacks, artifacts, forge, execution, web, channels, workspace) are
each their own package, with the owner of the system behind them. They import this repository.
Nothing here imports them.

The rule exists because the alternative was tried. Eight modules were rewritten into this
repository from agentic-env in its first week, smaller and in some cases worse, and a scheduler
client was the next candidate. A base that contains a block cannot be imported by the block, the
block's owner has no repository to own, and the base grows until it is a second copy of the
thing it was meant to replace. The boundaries page, now archived as
`archive/docs/architecture/boundaries.md`, said that this repository must not submit jobs. That
was this decision applied to the first block.

## D11: A gap without a solution still gets a field

When an obligation has no implementation yet, the record gains the field the implementation
would write, with a default that keeps every existing writer working. `redaction` is `none`,
`principal` is empty, `classification` is unclassified, `approvals` is an empty list, and
`disclosure` and `content_marking` are `none`.

The alternative, adding the field when the solution arrives, loses the one thing a later reader
needs: which runs predate the solution. A corpus where every old row is indistinguishable from a
row the solution processed cannot be audited, and a solution with nowhere to write gets built
with its own store, one hop from the record it describes. D5 and D9 decide when a field is
required. This decision makes sure that it exists.

## D12: A served tool call is recorded unless someone turns it off

A tool server built on the library records every call by default, in a file in the user's own
state directory. `AP_CALL_LOG=off` turns it off, and `AP_CALL_LOG` with a path sends the calls
there instead.

The people who need the record are rarely the people who configure the client. The person an
agent worked for, a maintainer finding out why a tool keeps failing, an incident responder: none
of them edits the `env` block of an MCP client. Until 0.9.0 recording had to be switched on. When
we first went to read the calls of the servers built on this library, no server had it on, so
there was nothing to read.

The default stays local and private. It writes one file a month, readable by its owner only. It
deletes each monthly file `call_log_retention_days` after the month ends: 183 days unless set
otherwise. No
law makes 183 days a floor for this log. The AI Act's six-month log duty covers providers and
deployers of high-risk systems, and a log of tool arguments may need less under the GDPR. A line
keeps the arguments and the length of the result. It does not keep the result. Since 0.11.1 the
pattern layer replaces credentials and the identifiers it knows before a line is written. It does
not find names, so a server whose arguments carry people's names must redact them in its own
observer. A shared deployment points `AP_CALL_LOG` at its own place or turns it off.

## D13: A model service writes its records in batches

A model service records every request it serves: for whom, which model, at what precision, and what
it cost. It usually sends no transcript, and the record does not require one. One record per call is
the wrong shape for it. The write path takes the tenant's chain lock once for each record, so a
gateway that answers many requests a second would wait on its own records, one call and one lock at
a time.

`POST /runs/batch` takes up to `batch_max_records` records of one tenant, 500 unless set otherwise.
Each record is checked and redacted as a single write would be, before any lock is taken. The
accepted records are then written under one lock, each with its own entry in the chain. The chain and
its verification stay as they are.

A batch answers for each record: created, already recorded, or refused with the reason. One refused
record does not stop the rest. A gateway that reads its requests from a queue gets some of them
twice, so a record may carry `source_key`, the writer's own name for it, such as the gateway's
request id. A second record with the same key and the same content is reported as already
recorded and is not written again. One with the same key and different content is refused. A single
write honours the key as well. The content is compared through a digest of the record as the writer
sent it, keyed with a secret the service holds. A plain digest of text that redaction removed would
let anyone who can read the row test guesses at that text. In review, a guessed e-mail address
was confirmed that way. Without a key configured, a record that carries a `source_key` is refused.

Three other designs were weighed. One chain entry for a whole batch would be cheaper, but it would
change what an entry is, and every verifier with it. A batch that is refused whole when one record
is bad would let that record stop the queue it came from. The price of answering for each record is
that a writer must read every answer. A batch across tenants would need one lock for each tenant,
taken in a fixed order. A writer can group its records by tenant before it sends them instead.
