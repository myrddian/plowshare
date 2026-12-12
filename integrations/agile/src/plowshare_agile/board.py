"""Application actions shared by the CLI and web interface."""

from collections import Counter
from dataclasses import dataclass, replace

from plowshare import Refusal

from .journal import Intent, Journal
from .model import (
    BOARD_LIMITS,
    DEFAULT_PROJECT,
    MAX_PROJECTS,
    RECORD_KINDS,
    STATUSES,
    WORKSPACE_LIMITS,
    Document,
    EpicFields,
    ProjectFields,
    TicketFields,
    choice,
    identity,
    project_key,
    tag_version,
    tags,
)
from .sdk import BoardPort, MutationResult

# Infrastructure/model failures do not establish whether a mutation committed.
# Only explicit input/access/conflict outcomes can settle a retained refusal.
DEFINITIVE_REFUSALS = frozenset(
    {
        "BAD_REQUEST",
        "NOT_FOUND",
        "CONFLICT",
        "UNSUPPORTED_DOCUMENT",
        "VALIDATION_FAILED",
    }
)


class RevisionConflict(ValueError):
    """The displayed document is already behind its current public head."""


@dataclass(frozen=True)
class Project:
    key: str
    title: str


@dataclass(frozen=True)
class ProjectSummary(Project):
    epics: int
    backlog: int
    ready: int
    in_progress: int
    done: int


@dataclass(frozen=True)
class Board:
    """One request's selection. Tabs and CLI calls never change a shared cursor.

    The configured Plowshare scope still owns access. Project keys partition
    planning records within that scope and cannot select another credential.
    """

    port: BoardPort
    journal: Journal
    key: str = DEFAULT_PROJECT

    async def projects(self) -> tuple[Project, ...]:
        named: dict[str, Project] = {}
        if self.journal.projects_enabled:
            for document in await self.port.list("project", ()):
                fields = document.fields
                if (
                    not isinstance(fields, ProjectFields)
                    or fields.key != document.project_key
                    or fields.key in named
                ):
                    raise ValueError("Invalid or duplicate project record")
                named[fields.key] = Project(fields.key, fields.title)
        return (
            Project(DEFAULT_PROJECT, "Default"),
            *(named[key] for key in sorted(named)),
        )

    async def select(
        self, key: str, projects: tuple[Project, ...] | None = None
    ) -> "Board":
        """Reuse the current request's authorized directory when already read."""
        project_key(key)
        if key != DEFAULT_PROJECT:
            available = projects if projects is not None else await self.projects()
            if not any(p.key == key for p in available):
                raise ValueError("Unknown Excalibur project")
        return replace(self, key=key)

    async def overview(self) -> tuple[ProjectSummary, ...]:
        """Count each resource once, regardless of overlapping epic membership."""
        projects = await self.projects()
        counts: dict[str, Counter[str]] = {p.key: Counter() for p in projects}
        for kind in RECORD_KINDS:
            for doc in await self.port.list(kind, ()):
                if doc.project_key not in counts:
                    raise ValueError(
                        "Missing project record. Refresh the project list."
                    )
                column = (
                    doc.fields.status
                    if isinstance(doc.fields, TicketFields)
                    else "epic"
                )
                counts[doc.project_key][column] += 1
        return tuple(
            ProjectSummary(
                p.key,
                p.title,
                counts[p.key]["epic"],
                *(counts[p.key][status] for status in STATUSES),
            )
            for p in projects
        )

    async def create_project(
        self, fields: ProjectFields, request: str, *, origin: str = DEFAULT_PROJECT
    ) -> MutationResult:
        if not self.journal.projects_enabled:
            raise ValueError("Configure the agile-project schema to enable projects")
        directory = await self.projects()
        selected = await self.select(origin, directory)
        if any(p.key == fields.key for p in directory):
            raise ValueError("That project key is already in use")
        if len(directory) > MAX_PROJECTS:
            raise ValueError("The project directory is full")
        return await selected.submit(
            Intent(
                "create",
                "project",
                identity(request),
                fields,
                body="# " + fields.title,
                project_key=selected.key,
            )
        )

    async def documents(
        self, kind: str, selected_tags: tuple[str, ...] = ()
    ) -> tuple[Document, ...]:
        choice(kind, RECORD_KINDS, "document kind")
        records = tuple(
            doc
            for doc in await self.port.list(kind, selected_tags)
            if doc.project_key == self.key
        )
        if len(records) > BOARD_LIMITS[kind]:
            raise ValueError("Board limit exceeded. Narrow the selection.")
        return records

    async def document(
        self, kind: str, resource: str, *, body: bool = False, editable: bool = False
    ) -> Document:
        choice(kind, RECORD_KINDS, "document kind")
        identity(resource)
        record = (
            await self.port.editable(kind, resource)
            if editable
            else await self.port.get(kind, resource, body=body)
        )
        if record.project_key != self.key:
            raise ValueError("Document is unavailable in this project")
        return record

    async def submit(self, intent: Intent) -> MutationResult:
        if intent.project_key != self.key:
            raise ValueError("Request belongs to another project")
        if (
            intent.action == "create"
            and intent.kind in RECORD_KINDS
            and self.journal.projects_enabled
        ):
            # A full board must stay readable after a create. The SDK has no
            # atomic count prerequisite, so this is a single-writer preflight.
            records = await self.port.list(intent.kind, ())
            if (
                len(records) >= WORKSPACE_LIMITS[intent.kind]
                or sum(r.project_key == self.key for r in records)
                >= BOARD_LIMITS[intent.kind]
            ):
                raise ValueError("Project or workspace limit reached")
        self.journal.prepare(intent)
        return await self._send(intent)

    async def _send(self, intent: Intent) -> MutationResult:
        # A lost reply or interrupted local settlement leaves the exact request
        # pending. No exception handler guesses non-delivery or submits again.
        try:
            result = await self.port.submit(intent)
        except Refusal as error:
            if error.code in DEFINITIVE_REFUSALS:
                self.journal.settle(intent, "refused")
            raise
        self.journal.settle(intent, "confirmed")
        return result

    async def recover(self, request: str) -> MutationResult:
        """Explicitly recover the server receipt with the exact retained request."""
        intent, _ = self.journal.read(identity(request))
        if intent.project_key != self.key:
            raise ValueError("Request belongs to another project")
        return await self._send(intent)

    async def update(
        self,
        kind: str,
        resource: str,
        expected: str,
        request: str,
        fields: TicketFields | EpicFields,
        body: str | None = None,
    ) -> MutationResult:
        """Revise the displayed document; metadata-only saves do not replace bytes."""
        current = await self.document(kind, resource)
        if current.revision != identity(expected):
            raise RevisionConflict("Document changed; reload and review before saving")
        return await self.submit(
            Intent(
                "revise" if body is None else "body",
                kind,
                identity(request),
                fields,
                resource,
                expected,
                body,
                project_key=self.key,
            )
        )

    async def expected_ticket(self, resource: str, expected: str) -> Document:
        document = await self.document("ticket", resource)
        if document.revision != identity(expected):
            raise RevisionConflict("Ticket changed; reload and review before saving")
        if not isinstance(document.fields, TicketFields):
            raise ValueError("Expected ticket fields")
        return document

    async def move(
        self, resource: str, expected: str, request: str, status: str
    ) -> MutationResult:
        choice(status, STATUSES, "status")
        document = await self.expected_ticket(resource, expected)
        if not isinstance(document.fields, TicketFields):
            raise ValueError("Expected ticket fields")
        return await self.submit(
            Intent(
                "revise",
                "ticket",
                identity(request),
                replace(document.fields, status=status),
                resource,
                expected,
                project_key=self.key,
            )
        )

    async def set_epics(
        self,
        resource: str,
        expected: str,
        request: str,
        epics: tuple[str, ...],
        expected_tags_version: int | None = None,
    ) -> MutationResult:
        if len(set(epics)) != len(epics):
            raise ValueError("Duplicate epic selection")
        await self.port.validate_epics(epics, self.key)
        document = await self.expected_ticket(resource, expected)
        self.expected_tags(document, expected_tags_version)
        updated = tags(
            tuple(v for v in document.tags if not v.startswith("epic:"))
            + tuple("epic:" + identity(epic) for epic in epics)
        )
        return await self.submit(
            Intent(
                "tags",
                "ticket",
                identity(request),
                document.fields,
                resource,
                expected,
                tags=updated,
                project_key=self.key,
                expected_tags_version=tag_version(expected_tags_version),
            )
        )

    async def set_topics(
        self,
        resource: str,
        expected: str,
        request: str,
        topics: tuple[str, ...],
        expected_tags_version: int | None = None,
    ) -> MutationResult:
        checked = tags(topics)
        if any(v.startswith("epic:") for v in checked):
            raise ValueError("Use set-epics to edit epic membership")
        document = await self.expected_ticket(resource, expected)
        self.expected_tags(document, expected_tags_version)
        updated = tags(
            tuple(v for v in document.tags if v.startswith("epic:")) + checked
        )
        return await self.submit(
            Intent(
                "tags",
                "ticket",
                identity(request),
                document.fields,
                resource,
                expected,
                tags=updated,
                project_key=self.key,
                expected_tags_version=tag_version(expected_tags_version),
            )
        )

    @staticmethod
    def expected_tags(document: Document, expected: int | None) -> None:
        if expected is None or document.tags_version is None:
            raise RevisionConflict(
                "Guarded tag editing requires the displayed tag version and server support"
            )
        if tag_version(expected) != document.tags_version:
            raise RevisionConflict("Tags changed; refresh and review before replacing")
