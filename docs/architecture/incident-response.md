# When something goes wrong, and who has to be told

Two reporting clocks can start on the same day. They run to different recipients, and a report
to one does not count for the other. This page says what to do when a clock starts, and what this
repository can give you for it.

This is an engineering runbook and gives no legal advice. Counsel and the compliance officer
decide which entity is in scope. The page says where the evidence lives and what the deadlines
are, because a deadline can only be met if the evidence exists before the clock starts.

## The two clocks

**A significant incident** in the service falls under the Cyberbeveiligingswet, the Dutch
implementation of NIS2, in force since 15 August 2026. It requires an early warning within 24
hours, a notification within 72 hours and a final report within a month. For higher education, the
education ministry put a regulation out for consultation on 12 June 2026 that brings funded
universities and universities of applied sciences under the law. Its letter of 24 June 2026 names
SURFcert as the intended incident response team, and sets no date for the sector beyond "as soon
as possible" after the law.

**An actively exploited vulnerability in the software** has been reportable under the Cyber
Resilience Act since 11 September 2026. It requires an early warning within 24 hours, a
notification within 72 hours, and a final report no later than 14 days after a fix exists. The
report goes to the single reporting platform that the European agency for cybersecurity runs.
The platform passes it to the coordinating incident response team and to the agency at once, so
one report reaches everyone who needs it.

The two differ in threshold, in recipient and in the last deadline. An incident in the
running service can be one, the other, or both.

## The first hour

1. **Write down when you became aware.** Every deadline counts from that moment, and from no
   earlier event such as the commit that caused the incident. Nobody can reconstruct the moment
   later.
2. **Tell a person directly.** For the service, tell the security officer of the team that runs
   the tenant, and SURFcert. For the software, tell the person named for the vulnerability duty
   below.
3. **Keep the evidence.** Do not rotate away the logs, redeploy over the affected version, or
   delete records while the extent of the incident is still unknown. Do rotate credentials: that
   destroys no evidence.
4. **Preserve what a report will need.** The run records for the window, the deployed image
   digest, the configuration hash, and the versions of everything the release attested.

## What this repository can give you

| a report asks for | where it is |
|---|---|
| what ran, when, under what configuration | the run record: model, endpoint, precision, code revision, configuration fingerprint, component versions |
| whether the records have been altered since | `GET /runs/integrity?tenant=...`, which recomputes the audit log the service appends to on every create, label and approval, names the first entry that diverges, and lists runs that differ from their last entry or have none |
| who the runs acted for and what class of data they touched | `principal`, `classification`, `isolation_tier` on every record |
| whether a person approved the action | `approvals` on the record |
| who made each change to a record, and when | `GET /runs/{run_id}/history`: every create, label, approval and erasure, with the writing token's grant name or digest, or the command that ran; the name is in the entry's hash |
| what was in the affected transcripts | the transcripts, redacted as `redaction` on each record describes |
| which dependencies were in the affected release | the lock file at that tag, for the library and every extra; the SBOM attested with a release lists the library as installed on Python 3.11 |
| that the release is the one we published | `gh attestation verify <file> --repo saradamian/agentic-base`, which needs GitHub CLI 2.49 or later |
| everything for one tenant, for a regulator or for the tenant | `GET /runs/export?tenant=...` |

It cannot give you the report itself, the decision that an incident is significant, or the
relationship with the recipient. Those belong to the organisation.

## What is still open, and who has to close it

**Nobody is named for the software's vulnerability duty.** `SECURITY.md` names a channel and a
response window, which is most of what a coordinated disclosure process needs. It names no
person. The process needs one named person who receives a report and starts the clock.

**The scope question under the Cyber Resilience Act is unanswered.** Free and open-source
software supplied outside a commercial activity is largely out of scope. An *open-source software
steward*, an entity that supports software it does not sell, carries lighter duties from
11 December 2027. Which of those describes SURF publishing this package decides whether SURF owes
anything at all. Counsel answers that question. The release already produces the technical
evidence that either answer would need.

**Nobody holds an account on the reporting platform.** Register before the first report, so that
registering does not delay it.

**Nobody has walked the deployed service yet.** The service rows below were walked against a local
instance on SQLite. The first drill after go-live walks them against the real one, with its
PostgreSQL, its redaction model and its tenant.

## The drill

This runbook was walked on 13 September 2026, as a tabletop exercise against v0.3.4. The
scenario was an actively exploited vulnerability in `h11`, which reaches the library through
httpx, a core dependency. Every install was therefore affected, and not only the service.

| question | answer | how long |
|---|---|---|
| which version was in the release | `h11` 0.16.0, through httpcore 1.0.9 and httpx 0.28.1, read from the lock at the tag | seconds |
| does the release carry an SBOM | no. The SBOM step was added after v0.3.4, so no release carries one yet | seconds |
| is the file people install the one we published | the wheel on the GitHub release verified. The wheel on PyPI did not: the publish job built the distribution a second time, so what `pip install` fetches had a different hash and no attestation | five seconds, after installing a current GitHub CLI |
| who is told | nobody is named | |
| where the report goes | not tried: it needs an account nobody has | |

After the drill, the publish job uploads the files that the release job attested, and verifies
each one before the upload. A test fails if the job builds the files again. The v0.3.4 files on
PyPI stay as they were. Release 0.4.0 was the first through that path, and it was checked from
outside:

- the wheel and sdist that PyPI serves are byte-identical to the GitHub release assets;
- the PyPI wheel verifies against its provenance;
- its SBOM attestation verifies and names `h11` 0.16.0.

The release itself now answers the drill's first question. The evidence table under "What this
repository can give you" now says which version of the GitHub CLI the verify command needs,
because the responder's machine had a version from 2022 without it. That table also says what
the SBOM covers: the library as installed on the consumer floor. For the service extras, the
lock at the tag gives the answer.

The service rows were walked the next day, against a local instance holding three runs for one
tenant, a label and an approval.

| question | answer | how long |
|---|---|---|
| what ran, when, under what configuration | the record, by id | under 10 ms |
| whether the records have been altered | `GET /runs/integrity`: intact over three runs and five entries, and after one field was changed directly in the database, not intact, naming that run | under 10 ms |
| who the runs acted for, what data, who approved | the export: principals, classifications and the approval | under 10 ms |
| what was in the transcripts | the export, with an email address replaced by its entity type and `redaction` naming the instrument | under 10 ms |

The first attempt could not answer the second row at all. The hash chain existed as a library,
but nothing wrote it. No hash was stored and nothing verified one, while the pages said the
service chained its records. The service now appends an entry to an audit log with every create,
label and approval, and the endpoint above verifies it. The walk also found that the export
carried no run id and no time, so it could not say which run happened when. Timestamps also came
back without their time zone. Both are fixed.
