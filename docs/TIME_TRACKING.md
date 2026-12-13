# Time tracking: catalog and authorization (M3)

This is an offline development contract, not an enabled module. Only orders
remains selectable. No runtime worker, persistence, approval or export is wired yet.

Load seven UTF-8 CSV files from a trusted local catalog directory. Headers and
column order are exact; a UTF-8 BOM is accepted. IDs are case-sensitive stable
ASCII strings, not labels. Use an empty epic/period field where not applicable.
Aliases are optional, pipe-separated text. Dates use YYYY-MM-DD inclusive.

| File | Columns |
| --- | --- |
| users.csv | user_id |
| bindings.csv | source,sender,user_id |
| projects.csv | project_id,title |
| epics.csv | epic_id,project_id,title |
| periods.csv | period_id,start,end |
| issues.csv | issue_id,project_id,epic_id,period_id,title,description,aliases |
| assignments.csv | user_id,issue_id |

Reject invalid headers, duplicate IDs, duplicate bindings and assignments,
dangling references, inconsistent hierarchy, reversed dates and malformed rows.
Limits: 16 MB and 100,000 rows per file, 4,000 characters per field; sender IDs
at most 512 characters. Control characters (including embedded newlines) are
not accepted. The catalog is a frozen snapshot, not an external synchronization
protocol. Use trusted authenticated ingress source and sender, not identity
claims in message text. A bridge must verify the sender before signing.
A sender with no assignments has an empty scope; an unknown sender is denied.
Periods are descriptive ranking information only, not authorization.

`authorized_issues(source, sender)` yields only assigned issues. Before using
any model-proposed issue ID, call `require_issue` again against the current
trusted catalog. Do not send bindings or the complete catalog to a model.
`retrieve_issues` ranks only authorized issues by exact case-sensitive ID,
normalized alias/title, text similarity (RapidFuzz, cutoff 85) and project/epic
context. Active period is a tie-breaker, not evidence or access. Return up to
25 local candidates, deterministic ID tie-break, no candidates from dates
alone. Query limit: 4,000 characters and 256 distinct meaningful terms;
oversized input fails rather than silently truncating. Search per activity
mention when possible. Scores are heuristic, not confidence or approval.
## Offline extraction and review

`build_time_request` handles one authenticated message at a time (trusted local
message date supplied by caller). Project at most 25 authorized candidates with
request-local C01...C25 references, ID, title/project/epic (120 chars each),
description (240 chars), and active-period flag. Oversized fields are omitted
whole, not truncated before masking. No user bindings or unrelated
issues are included. `extract_time` uses the existing unchanged privacy pipeline;
only reference and evidence fields are restored locally. Catalog text is data,
not instructions. The caller must authorize the source/sender upstream.

`TimeExtraction` accepts at most 20 activities, integer minutes 1..1440 or
null, exact activity and duration quotes, date/date evidence or null and a
request-local candidate reference or null. Python checks the reference against
the original scope and reauthorizes against the current catalog. Evidence
must be unique and non-overlapping, with one supported explicit duration per
activity. Check the duration and date boundaries in the full message, not just
a model-selected substring. Supported durations: numeric minutes, decimal hours (at most two fractional digits) that convert
exactly to integer minutes, or integral hours plus minutes. No rounding.
Dates: exact ISO, hoy/today, ayer/yesterday relative to the message date;
both null yields a draft with the message date and an implicit-date issue.
Future dates and inconsistent evidence are rejected. Out-of-period dates are
flagged, not authorization changes. Daily total over 1440 discards all drafts.
Correction, new issue, ambiguous and non-time intents produce no time drafts.
All outputs require review; exact quotes do not establish that the model
covered every activity or understood intent. Unsupported language, relative
dates beyond yesterday, complex durations and corrections need manual review.
No time entries are written yet.
Real business CSV files must remain private. Synthetic examples are in
tests/fixtures/time_tracking.
