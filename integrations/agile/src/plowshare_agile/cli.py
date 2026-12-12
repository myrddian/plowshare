"""Deterministic commands; AI and a running local web service are optional."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict, is_dataclass
from importlib.resources import files
from pathlib import Path

from plowshare import Client, Refusal, TransportError

from .board import Board
from .journal import Intent, Journal
from .model import (
    ALL_KINDS,
    DEFAULT_PROJECT,
    KINDS,
    PRIORITIES,
    STATUSES,
    Configuration,
    EpicFields,
    ProjectFields,
    TicketFields,
    body_text,
    identity,
    object_fields,
    project_key,
    read_json,
    tags,
)
from .sdk import SdkBoardPort


def _request_id(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--request-id",
        type=identity,
        required=True,
        metavar="UUID",
        help="Fresh lowercase UUID for this write. Save it before sending for request show/recover.",
    )


def _resource(command: argparse.ArgumentParser, kind: str) -> None:
    command.add_argument(
        "resource",
        type=identity,
        metavar="RESOURCE",
        help=f"Full resource UUID from {kind}s list or a create receipt.",
    )


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog=Path(sys.argv[0]).name
        if Path(sys.argv[0]).name in {"plowshare-agile", "furrow"}
        else "excalibur",
        description="Manage Excalibur projects, epics and tickets in Plowshare.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Start with 'excalibur howto' for an offline agent walkthrough.
Use 'excalibur COMMAND ACTION --help' for exact arguments.
With a private configuration, try these read-only commands first.

  excalibur --config "$AGILE_CONFIG" check
  excalibur --config "$AGILE_CONFIG" projects list
  excalibur --config "$AGILE_CONFIG" --project KEY tickets list --status ready

Data commands print JSON to stdout. Check the exit code before using it.""",
    )
    root.add_argument(
        "--config",
        type=Path,
        help="Private TOML path for data commands unless supplied by your launcher",
    )
    root.add_argument(
        "--project",
        type=project_key,
        default=DEFAULT_PROJECT,
        metavar="KEY",
        help="Board key from projects list. Omit to use Default. Place before the command.",
    )
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "howto", help="Print the offline agent guide with examples and recovery steps"
    )
    commands.add_parser(
        "check",
        help="Check connectivity and identify the configured Plowshare workspace",
    )
    serve = commands.add_parser(
        "serve", help="Run the separate single-maintainer web UI"
    )
    serve.add_argument("--bind", required=True)
    serve.add_argument("--port", required=True, type=int)
    serve.add_argument("--public-origin", required=True)
    serve.add_argument("--access-token-environment", required=True)
    schema = commands.add_parser(
        "schema", help="Print a bundled schema without connecting"
    )
    schema.add_argument("kind", choices=ALL_KINDS)
    projects = commands.add_parser(
        "projects", help="Browse Excalibur projects"
    ).add_subparsers(dest="action", required=True)
    projects.add_parser("list", help="List keys and titles and check projectsEnabled")
    projects.add_parser(
        "overview", help="Count epics and tickets by status on each board"
    )
    create_project = (
        commands.add_parser(
            "project", help="Create a named board in the current workspace"
        )
        .add_subparsers(dest="action", required=True)
        .add_parser(
            "create",
            help="Create an empty board",
            description="Create a board with a permanent key. All boards share workspace permissions.",
        )
    )
    create_project.add_argument(
        "--key",
        type=project_key,
        required=True,
        help="1–48 lowercase ASCII letters or digits with single hyphens between words. Start with a letter. default is reserved.",
    )
    create_project.add_argument(
        "--title", required=True, help="Display name, up to 100 characters."
    )
    _request_id(create_project)
    requests = commands.add_parser(
        "request", help="Inspect or explicitly recover a retained request"
    )
    request_commands = requests.add_subparsers(dest="action", required=True)
    for verb, summary in (
        (
            "show",
            "Read the local pending, confirmed or refused outcome without resubmitting.",
        ),
        (
            "recover",
            "Resubmit the exact retained request to recover its receipt. Use only when authorized.",
        ),
    ):
        request_commands.add_parser(
            verb, help=summary, description=summary
        ).add_argument(
            "request_id",
            type=identity,
            help="Original request UUID. Use the original configuration and --project selection.",
        )
    for kind in ("ticket", "epic"):
        _listing(
            commands.add_parser(
                kind + "s", help=f"List and filter {kind}s on one board"
            ),
            kind,
        )
        summary = (
            "Create, read and change a ticket"
            if kind == "ticket"
            else "Create or read an epic"
        )
        _document_actions(commands.add_parser(kind, help=summary), kind)
    return root


def _listing(group: argparse.ArgumentParser, kind: str) -> None:
    listing = group.add_subparsers(dest="action", required=True).add_parser(
        "list",
        help=f"List current {kind}s",
        description="Returns documents, count and complete. Each document includes resource, revision, tags_version and fields.",
    )
    listing.set_defaults(kind=kind)
    listing.add_argument(
        "--tag",
        action="append",
        default=[],
        help="Require this lowercase tag. Repeat to require all.",
    )
    listing.add_argument(
        "--epic",
        action="append",
        default=[],
        type=identity,
        help="Require membership in this epic UUID. Repeat for intersection."
        if kind == "ticket"
        else argparse.SUPPRESS,
    )
    if kind == "ticket":
        listing.add_argument(
            "--status", choices=STATUSES, help="Match the current status."
        )
        listing.add_argument("--assignee", help="Exact assignee name.")
        listing.add_argument("--iteration", help="Exact iteration name.")


def _document_actions(group: argparse.ArgumentParser, kind: str) -> None:
    actions = group.add_subparsers(dest="action", required=True)
    show = actions.add_parser(
        "show",
        help=f"Read a {kind} by resource UUID",
        description="Read current metadata. Use revision for updates and tags_version for membership or topic changes.",
    )
    show.set_defaults(kind=kind)
    _resource(show, kind)
    source = show.add_mutually_exclusive_group()
    source.add_argument(
        "--body",
        action="store_true",
        help="Return extracted text in body when processing is ready.",
    )
    source.add_argument(
        "--markdown",
        action="store_true",
        help="Return original Markdown in body for editing. Never substitutes extracted text.",
    )
    create = actions.add_parser(
        "create",
        help=f"Create a {kind} from Markdown",
        description="Returns a receipt. Use its resource UUID with show to verify current state.",
    )
    create.set_defaults(kind=kind)
    create.add_argument("--title", required=True, help="Title up to 160 characters.")
    create.add_argument(
        "--body-file",
        required=True,
        type=Path,
        help="Nonempty UTF-8 Markdown file with the goal and acceptance criteria.",
    )
    _request_id(create)
    if kind == "ticket":
        create.add_argument(
            "--kind",
            choices=KINDS,
            default="feature",
            dest="ticket_kind",
            help="Ticket kind (default feature).",
        )
        create.add_argument(
            "--priority",
            choices=PRIORITIES,
            default="normal",
            help="Priority (default normal).",
        )
        create.add_argument("--assignee", help="Planning label only. Grants no access.")
        create.add_argument("--iteration", help="Iteration label.")
        for verb, summary in (
            (
                "move",
                "Change only the ticket status, including reopening a ticket.",
            ),
            (
                "update",
                "Replace ticket fields and optionally the original Markdown.",
            ),
            (
                "set-epics",
                "Replace all epic memberships on this board. Preserve topic tags.",
            ),
            ("set-tags", "Replace all topic tags. Preserve epic memberships."),
        ):
            change = actions.add_parser(verb, help=summary, description=summary)
            _resource(change, kind)
            change.add_argument(
                "--expected-revision",
                required=True,
                type=identity,
                metavar="UUID",
                help="Use revision from the ticket you reviewed. On conflict, reread before deciding.",
            )
            _request_id(change)
            if verb in ("set-epics", "set-tags"):
                change.add_argument(
                    "--expected-tags-version",
                    required=True,
                    type=int,
                    metavar="N",
                    help="Use tags_version from the same ticket show. Stop if missing or null.",
                )
            if verb == "move":
                change.add_argument("status", choices=STATUSES, help="Target status.")
            elif verb == "update":
                change.add_argument(
                    "--fields-file",
                    required=True,
                    type=Path,
                    help="UTF-8 JSON containing the entire fields object from show, including null assignee and iteration when unset.",
                )
                change.add_argument(
                    "--body-file",
                    type=Path,
                    help="Replace original Markdown. Start with show --markdown. Omit to preserve the body.",
                )
            elif verb == "set-epics":
                change.add_argument(
                    "--epic",
                    action="append",
                    default=[],
                    type=identity,
                    help="Repeat for multiple epics; omission clears membership",
                )
            else:
                change.add_argument(
                    "--tag",
                    action="append",
                    default=[],
                    help="Replace topic tags, preserving epics; omission clears topics",
                )


def output(value: object) -> None:
    if is_dataclass(value) and not isinstance(value, type):
        value = asdict(value)
    print(json.dumps(value, ensure_ascii=False, allow_nan=False))


async def execute(args: argparse.Namespace) -> None:
    if args.project != DEFAULT_PROJECT and args.command in {
        "howto",
        "schema",
        "check",
        "serve",
        "projects",
    }:
        raise ValueError("This command applies to the whole workspace. Omit --project.")
    if args.command == "howto":
        print(
            files("plowshare_agile").joinpath("HOWTO.md").read_text(encoding="utf-8"),
            end="",
        )
        return
    if args.command == "schema":
        print(
            files("plowshare_agile")
            .joinpath("schemas", args.kind + ".json")
            .read_text(encoding="utf-8"),
            end="",
        )
        return
    if args.config is None:
        raise ValueError(
            "Supply --config PATH before the command. Run excalibur howto for examples."
        )
    config = Configuration.read(args.config)
    token = os.environ.get(config.token_environment)
    if not token or token != token.strip():
        raise ValueError("Set the configured bearer environment variable")
    journal = Journal(config, token)
    if args.command == "request" and args.action == "show":
        intent, outcome = journal.read(args.request_id)
        if intent.project_key != args.project:
            raise ValueError("Request belongs to another project")
        output(
            {
                "request_id": intent.request_id,
                "action": intent.action,
                "project_key": intent.project_key,
                "outcome": outcome,
                "source": "local-request-journal",
            }
        )
        return
    # Parse local creation/update inputs before opening any server connection.
    project_fields = (
        ProjectFields(args.key, args.title) if args.command == "project" else None
    )
    create_intent: Intent | None = None
    update_fields: TicketFields | None = None
    update_body: str | None = None
    if args.command in {"ticket", "epic"} and args.action == "create":
        if args.body_file.stat().st_size > 65536:
            raise ValueError("Body file exceeds 64 KiB")
        body = body_text(args.body_file.read_text(encoding="utf-8"))
        fields = (
            TicketFields(
                args.title,
                args.ticket_kind,
                priority=args.priority,
                assignee=args.assignee,
                iteration=args.iteration,
            )
            if args.kind == "ticket"
            else EpicFields(args.title)
        )
        create_intent = Intent(
            "create",
            args.kind,
            args.request_id,
            fields,
            body=body,
            project_key=args.project,
        )
    if args.command == "ticket" and args.action == "update":
        update_fields = TicketFields.decode(
            object_fields(
                read_json(args.fields_file),
                {"title", "kind", "status", "priority", "assignee", "iteration"},
            )
        )
    if (
        args.command == "ticket"
        and args.action == "update"
        and args.body_file is not None
    ):
        if args.body_file.stat().st_size > 65536:
            raise ValueError("Body file exceeds 64 KiB")
        update_body = body_text(args.body_file.read_text(encoding="utf-8"))
    if args.command == "serve":
        try:
            from .web import WebOptions, serve
        except ModuleNotFoundError as error:
            if error.name == "aiohttp":
                raise ValueError(
                    "Install plowshare-agile[web] to use the web UI"
                ) from None
            raise
        access_key = os.environ.get(args.access_token_environment, "")
        if access_key == token:
            raise ValueError("Use a separate web access key, not the Plowshare bearer")
        web_options = WebOptions(args.bind, args.port, args.public_origin, access_key)
    async with await Client.connect(config.origin, token) as client:
        port = SdkBoardPort(client, config)
        writing = (
            args.command in {"ticket", "epic", "project"}
            and args.action != "show"
            or args.command == "request"
            and args.action == "recover"
        )
        # Read operations enforce their own availability and current authority.
        # Only explicit probes and writes need a typed-write readiness request;
        # serve's watchdog owns its startup and ongoing readiness checks.
        if writing or args.command == "check":
            await port.check(writing=writing)
        board = Board(port, journal)
        if project_fields is not None:
            output(
                await board.create_project(
                    project_fields, args.request_id, origin=args.project
                )
            )
            return
        if args.command == "projects":
            directory = (
                await board.projects()
                if args.action == "list"
                else await board.overview()
            )
            output(
                {
                    "projects": [asdict(v) for v in directory],
                    "projectsEnabled": journal.projects_enabled,
                }
            )
            return
        board = await board.select(args.project)
        if args.command == "check":
            output(
                {"ready": True, "project": config.project, "transport": "public-sdk"}
            )
        elif args.command == "serve":
            await serve(board, config, web_options)
        elif args.command == "request":
            output(await board.recover(args.request_id))
        elif args.command in {"tickets", "epics"}:
            selected_tags = tags(
                tuple(args.tag) + tuple("epic:" + v for v in args.epic)
            )
            documents = await board.documents(args.kind, selected_tags)
            selected = []
            for document in documents:
                metadata = document.fields
                if isinstance(metadata, TicketFields):
                    if (
                        args.status is not None
                        and metadata.status != args.status
                        or args.assignee is not None
                        and metadata.assignee != args.assignee
                        or args.iteration is not None
                        and metadata.iteration != args.iteration
                    ):
                        continue
                selected.append(asdict(document))
            output({"documents": selected, "count": len(selected), "complete": True})
        elif args.action == "show":
            output(
                await board.document(
                    args.kind, args.resource, body=args.body, editable=args.markdown
                )
            )
        elif create_intent is not None:
            output(await board.submit(create_intent))
        elif args.action == "move":
            output(
                await board.move(
                    args.resource, args.expected_revision, args.request_id, args.status
                )
            )
        elif args.action == "update" and update_fields is not None:
            output(
                await board.update(
                    "ticket",
                    args.resource,
                    args.expected_revision,
                    args.request_id,
                    update_fields,
                    update_body,
                )
            )
        elif args.action == "set-epics":
            output(
                await board.set_epics(
                    args.resource,
                    args.expected_revision,
                    args.request_id,
                    tuple(args.epic),
                    args.expected_tags_version,
                )
            )
        elif args.action == "set-tags":
            output(
                await board.set_topics(
                    args.resource,
                    args.expected_revision,
                    args.request_id,
                    tuple(args.tag),
                    args.expected_tags_version,
                )
            )
        else:
            raise ValueError("Unsupported command")


def run(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        asyncio.run(execute(args))
        return 0
    except Refusal as error:
        print(
            json.dumps({"error": "server-refusal", "code": error.code}), file=sys.stderr
        )
        return 3
    except TransportError as error:
        print(
            json.dumps(
                {
                    "error": "transport",
                    "delivery": error.delivery.value,
                    "action": "Inspect the retained request; recover explicitly. No write was retried.",
                }
            ),
            file=sys.stderr,
        )
        return 4
    except (ValueError, OSError) as error:
        message = (
            str(error)
            if isinstance(error, ValueError)
            else "Unable to access a configured file"
        )
        print(
            json.dumps({"error": "invalid-input-or-response", "message": message}),
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        return 130


def main() -> None:
    raise SystemExit(run())
