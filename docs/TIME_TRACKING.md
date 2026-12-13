# Time tracking: catalog and authorization (M3)

This is an offline development contract, not an enabled module. Only orders
remains selectable. No inference, persistence, approval or export is wired yet.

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
The local candidate object is not yet a provider payload; explicit masking,
bounded field projection, duration/date evidence validation, durable review
and deterministic export remain pending.
Real business CSV files must remain private. Synthetic examples are in
tests/fixtures/time_tracking.
