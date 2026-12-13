"""Local new-issue drafts, separate from importable time entries."""

import re
import sqlite3
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from app.time_catalog import TimeCatalog
from app.time_store import TimeStore, _audit, _context, _load, _operator, _pending
from app.time_task import TimeContext, TimeExtraction

_EXPLICIT = re.compile(
    r"\A(?:crea(?:r)? (?:una? )?(?:tarea|incidencia)|"
    r"create (?:a |an )?(?:task|issue)):[ \t]*",
    re.IGNORECASE,
)
_ID = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"


class IssueProposal(BaseModel):
    """Strict JSON draft, never an instruction to create a remote issue."""

    model_config = ConfigDict(strict=True, extra="forbid")

    project_id: str = Field(pattern=_ID)
    epic_id: str = Field(pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9_.-]{0,63})?$")
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(max_length=2000)


@dataclass(frozen=True)
class IssueDraft:
    provisional_id: str
    revision: int
    state: str
    proposal: IssueProposal = field(repr=False)
    target_issue_id: str | None


def _binding(context: TimeContext, catalog: TimeCatalog) -> None:
    if catalog.user_for_sender(context.source, context.sender) != context.user_id:
        raise PermissionError("Time tracking identity has changed.")


def _scope(
    context: TimeContext, catalog: TimeCatalog, proposal: IssueProposal
) -> None:
    _binding(context, catalog)
    if not any(
        (issue.project_id, issue.epic_id) == (proposal.project_id, proposal.epic_id)
        for issue in catalog.authorized_issues(context.source, context.sender)
    ):
        raise PermissionError("Draft project and epic are not authorized.")


def prepare_issue_proposal(
    text: str, *, project_id: str, epic_id: str
) -> IssueProposal:
    """Conservative explicit request grammar; no model-generated facts."""
    match = _EXPLICIT.match(text)
    if match is None:
        raise ValueError("An explicit new-issue request is required.")
    title, _, description = text[match.end() :].partition("\n")
    title = title.strip()
    description = description.strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in title) or any(
        (ord(c) < 32 and c not in "\n\r\t") or ord(c) == 127 for c in description
    ):
        raise ValueError("Invalid issue draft text.")
    return IssueProposal(
        project_id=project_id,
        epic_id=epic_id,
        title=title,
        description=description,
    )


class IssueDraftStore:
    """Trusted local operator boundary using the existing time database."""

    def __init__(self, store: TimeStore) -> None:
        self.store = store

    def stage(
        self,
        batch_id: int,
        revision: int,
        proposal: IssueProposal,
        catalog: TimeCatalog,
        *,
        actor: str,
    ) -> IssueDraft:
        """Turn a reviewed explicit new-issue message into one pending draft."""
        _operator(actor, revision)
        if type(batch_id) is not int or not 1 <= batch_id <= 2**63 - 1:
            raise ValueError("Invalid source review ID.")
        proposal = IssueProposal.model_validate(proposal.model_dump())
        with self.store._tx(True) as db:
            row = _load(db, batch_id)
            context = _context(row)
            _scope(context, catalog, proposal)
            previous = db.execute(
                "SELECT * FROM issue_drafts WHERE batch_id=?", (batch_id,)
            ).fetchone()
            if previous is not None:
                if (
                    previous["source_revision"] != revision
                    or previous["created_actor"] != actor
                    or previous["payload"] != proposal.model_dump_json()
                ):
                    raise ValueError("Conflicting issue draft replay.")
                return self._record(previous)
            _pending(row, revision)
            result = TimeExtraction.model_validate_json(row["extraction"])
            if result.intent != "new_issue" or result.activities:
                raise ValueError("Expected a new-issue-only source review.")
            expected = prepare_issue_proposal(
                context.text,
                project_id=proposal.project_id,
                epic_id=proposal.epic_id,
            )
            if expected != proposal:
                raise ValueError("Issue draft must match explicit message content.")
            db.execute(
                """INSERT INTO issue_drafts
                (batch_id,source_revision,payload,state,revision,created_actor)
                VALUES(?,?,?,'pending',0,?)""",
                (batch_id, revision, proposal.model_dump_json(), actor),
            )
            # Close the source as a non-time claim, never as an approved entry.
            db.execute(
                "UPDATE time_messages SET state='rejected' WHERE id=?", (batch_id,)
            )
            _audit(db, batch_id, revision, "reject", actor)
            _audit(db, batch_id, revision, "issue_draft", actor)
            return IssueDraft(f"draft:{batch_id}", 0, "pending", proposal, None)

    @staticmethod
    def _record(row: sqlite3.Row) -> IssueDraft:
        return IssueDraft(
            f"draft:{row['batch_id']}",
            row["revision"],
            row["state"],
            IssueProposal.model_validate_json(row["payload"]),
            row["target_issue_id"],
        )

    def get(self, batch_id: int, catalog: TimeCatalog) -> IssueDraft:
        """Read a draft under current sender binding; no external lookup."""
        if type(batch_id) is not int or not 1 <= batch_id <= 2**63 - 1:
            raise ValueError("Invalid source review ID.")
        with self.store._tx() as db:
            row = _load(db, batch_id)
            _binding(_context(row), catalog)
            draft = db.execute(
                "SELECT * FROM issue_drafts WHERE batch_id=?", (batch_id,)
            ).fetchone()
            if draft is None:
                raise ValueError("Unknown issue draft.")
            return self._record(draft)

    def resolve(
        self,
        batch_id: int,
        revision: int,
        catalog: TimeCatalog,
        *,
        actor: str,
        target_issue_id: str | None,
    ) -> IssueDraft:
        """Explicitly reconcile to an existing authorized issue, or reject."""
        _operator(actor, revision)
        if type(batch_id) is not int or not 1 <= batch_id <= 2**63 - 1:
            raise ValueError("Invalid source review ID.")
        with self.store._tx(True) as db:
            context = _context(_load(db, batch_id))
            _binding(context, catalog)
            row = db.execute(
                "SELECT * FROM issue_drafts WHERE batch_id=?", (batch_id,)
            ).fetchone()
            if row is None:
                raise ValueError("Unknown issue draft.")
            draft = self._record(row)
            if target_issue_id is not None:
                issue = catalog.require_issue(
                    context.source, context.sender, target_issue_id
                )
                if (issue.project_id, issue.epic_id) != (
                    draft.proposal.project_id,
                    draft.proposal.epic_id,
                ):
                    raise ValueError("Reconciliation target is outside draft scope.")
            state = "rejected" if target_issue_id is None else "reconciled"
            if (
                revision == 0
                and draft.revision == 1
                and draft.state == state
                and draft.target_issue_id == target_issue_id
                and row["resolved_actor"] == actor
            ):
                return draft
            if revision != 0 or draft.revision != 0:
                raise ValueError("Stale issue draft revision.")
            db.execute(
                """UPDATE issue_drafts SET state=?,revision=1,target_issue_id=?,
                resolved_actor=? WHERE batch_id=?""",
                (state, target_issue_id, actor, batch_id),
            )
            _audit(db, batch_id, row["source_revision"], "issue_" + state, actor)
            return IssueDraft(
                draft.provisional_id, 1, state, draft.proposal, target_issue_id
            )
