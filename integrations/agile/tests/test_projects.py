"""Project selection is per command or request, never shared process state."""

from __future__ import annotations

import asyncio
import io
import json
import shlex
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from plowshare import Delivery, TransportError
from preview import PreviewPort
from test_agile import configuration, uid

from plowshare_agile.board import Board
from plowshare_agile.cli import execute, parser
from plowshare_agile.journal import Intent, Journal
from plowshare_agile.model import Configuration, EpicFields, ProjectFields, TicketFields


class ProjectTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.legacy = configuration(self.root)
        self.config = replace(self.legacy, project_type=uid(5), project_version=uid(6))
        self.port = PreviewPort()
        self.board = Board(self.port, Journal(self.config, "fixture"))
        self.project = ProjectFields("cons-32", "CONS-32")

    async def test_schema_pair_and_validated_keys(self) -> None:
        path = self.root / "config.toml"
        path.write_text(
            "".join(f'{k} = "{v}"\n' for k, v in asdict(self.config).items())
        )
        self.assertEqual(Configuration.read(path), self.config)
        with self.assertRaises(ValueError):
            replace(self.config, project_version=None)
        with self.assertRaises(ValueError):
            replace(self.config, project_type=self.config.ticket_type)
        for key in (
            "default",
            "TEST",
            "-test",
            "test-",
            "two--words",
            "a/b",
            ".",
            "x" * 49,
            "",
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                ProjectFields(key, "Title")
        for title in (" Test", "Test\n", "", "X" * 101):
            with self.assertRaises(ValueError):
                ProjectFields("test", title)
        with self.assertRaises(ValueError):
            await Board(self.port, Journal(self.legacy, "fixture")).create_project(
                self.project, uid(51)
            )
        self.assertFalse(self.port.receipts)

    async def test_separate_boards_cross_project_rejections_and_one_pass_counts(
        self,
    ) -> None:
        await self.board.create_project(self.project, uid(51))
        with self.assertRaisesRegex(ValueError, "already in use"):
            await self.board.create_project(self.project, uid(52))
        with self.assertRaisesRegex(ValueError, "Unknown"):
            await self.board.select("missing")
        await self.board.create_project(ProjectFields("empty", "Empty"), uid(53))
        board = await self.board.select("cons-32")
        empty = await self.board.select("empty")
        ticket = await board.submit(
            Intent(
                "create",
                "ticket",
                uid(54),
                TicketFields("Build"),
                body="Scope",
                project_key=board.key,
            )
        )
        epic = await board.submit(
            Intent(
                "create",
                "epic",
                uid(55),
                EpicFields("Release"),
                body="Goal",
                project_key=board.key,
            )
        )
        await board.set_epics(
            ticket.resource, ticket.revision, uid(56), (epic.resource,), 0
        )
        await board.move(ticket.resource, ticket.revision, uid(57), "in-progress")
        default_docs, docs, other = await asyncio.gather(
            self.board.documents("ticket"),
            board.documents("ticket"),
            empty.documents("ticket"),
        )
        self.assertEqual((len(default_docs), len(docs), len(other)), (6, 1, 0))
        self.assertEqual(docs[0].tags, ("epic:" + epic.resource,))
        with patch.object(self.port, "list", wraps=self.port.list) as listing:
            default, active, inactive = await self.board.overview()
            self.assertEqual(listing.await_count, 3)
        self.assertEqual((default.epics, default.done, default.ready), (3, 1, 2))
        self.assertEqual(
            (active.epics, active.in_progress, inactive.backlog), (1, 1, 0)
        )
        before = dict(self.port.receipts)
        with self.assertRaises(ValueError):
            await self.board.document("ticket", ticket.resource, editable=True)
        with self.assertRaises(ValueError):
            await empty.move(ticket.resource, docs[0].revision, uid(58), "done")
        with self.assertRaises(ValueError):
            await board.update("epic", uid(20), uid(1020), uid(59), EpicFields("Other"))
        with self.assertRaises(ValueError):
            await board.set_epics(
                ticket.resource, docs[0].revision, uid(60), (uid(20),), 1
            )
        with self.assertRaises(ValueError):
            await self.board.set_topics(
                ticket.resource, docs[0].revision, uid(61), ("test",), 1
            )
        self.assertEqual(before, self.port.receipts)

    async def test_legacy_recovery_and_uncertain_project_writes(self) -> None:
        old = Intent("create", "ticket", uid(65), TicketFields("Legacy"), body="Work")
        Journal(self.legacy, "fixture").prepare(old)
        self.assertEqual(self.board.journal.read(uid(65)), (old, "pending"))
        await self.board.recover(uid(65))
        with patch.object(
            self.port, "submit", side_effect=TransportError(Delivery.UNKNOWN, "lost")
        ):
            with self.assertRaises(TransportError):
                await self.board.create_project(self.project, uid(66))
        retained, state = self.board.journal.read(uid(66))
        self.assertEqual((retained.fields, state), (self.project, "pending"))
        with self.assertRaises(ValueError):
            Journal(replace(self.config, project_version=uid(8)), "fixture").read(
                uid(66)
            )
        await self.board.recover(uid(66))
        board = await self.board.select("cons-32")
        scoped = replace(old, request_id=uid(67), project_key=board.key)
        board.journal.prepare(scoped)
        with self.assertRaises(ValueError):
            await self.board.recover(uid(67))
        self.assertNotIn(uid(67), self.port.receipts)
        await board.recover(uid(67))
        self.assertEqual(self.port.receipts[uid(67)][0], scoped)

    async def command(self, *args: str) -> str:
        parsed = parser().parse_args(["--config", "fixture.toml", *args])
        with (
            patch("plowshare_agile.cli.Configuration.read", return_value=self.config),
            patch.dict("os.environ", {"AGILE_TEST_BEARER": "fixture"}),
            patch("plowshare_agile.cli.Client.connect", new_callable=AsyncMock),
            patch("plowshare_agile.cli.SdkBoardPort", return_value=self.port),
            redirect_stdout(io.StringIO()) as output,
        ):
            await execute(parsed)
        return output.getvalue()

    async def test_cli_selects_per_invocation(self) -> None:
        await self.command(
            "project",
            "create",
            "--key",
            "cons-32",
            "--title",
            "CONS-32",
            "--request-id",
            uid(71),
        )
        self.assertEqual(
            json.loads(await self.command("projects", "list"))["projects"][1],
            asdict(self.project),
        )
        body = self.root / "body.md"
        body.write_text("Ticket description")
        select = ("--project", "cons-32")
        result = json.loads(
            await self.command(
                *select,
                "ticket",
                "create",
                "--title",
                "Build",
                "--body-file",
                str(body),
                "--request-id",
                uid(72),
            )
        )
        self.assertEqual(
            json.loads(await self.command(*select, "tickets", "list"))["count"], 1
        )
        self.assertEqual(json.loads(await self.command("tickets", "list"))["count"], 6)
        self.assertEqual(
            json.loads(await self.command("projects", "overview"))["projects"][1][
                "backlog"
            ],
            1,
        )
        with self.assertRaises(ValueError):
            await self.command("ticket", "show", result["resource"])
        self.assertEqual(
            json.loads(
                await self.command(*select, "ticket", "show", result["resource"])
            )["fields"]["title"],
            "Build",
        )

    async def test_agent_guide_examples_execute_against_disposable_data(self) -> None:
        """Exercise the published examples through the same CLI parser as a caller."""
        with (
            patch(
                "plowshare_agile.cli.Client.connect", new_callable=AsyncMock
            ) as connection,
            redirect_stdout(io.StringIO()) as stream,
        ):
            await execute(parser().parse_args(["howto"]))
            connection.assert_not_awaited()
        guide = stream.getvalue()
        self.assertIn("excalibur projects list", guide)
        self.assertIn("excalibur --project", guide)
        self.assertIn("request recover", guide)
        values = {
            "$BOARD": "default",
            "$MOVE_REQUEST_ID": uid(80),
            "$PROJECT_REQUEST_ID": uid(81),
            "$EPIC_REQUEST_ID": uid(82),
            "$CREATE_REQUEST_ID": uid(83),
            "$LINK_REQUEST_ID": uid(84),
            "$UPDATE_REQUEST_ID": uid(85),
            "$REQUEST_ID": uid(85),
        }
        for filename in ("ticket.md", "epic.md", "fields.json"):
            values[filename] = str(self.root / filename)
        for name in ("ticket.md", "epic.md"):
            Path(values[name]).write_text("# Test goal\n")
        # Each section is an independent example. Start on Default, then
        # create a named board and derive resource/version values from stdout.
        for line in guide.splitlines():
            if not line.startswith("excalibur "):
                continue
            if line.startswith("excalibur project create"):
                values["$BOARD"] = "compiler"
            args = shlex.split(line)[1:]
            command = [values.get(v, v) for v in args]
            if "update" in args:
                # Lose local settlement after the server accepts the update.
                with (
                    patch.object(Journal, "settle", side_effect=OSError("interrupted")),
                    self.assertRaises(OSError),
                ):
                    await self.command(*command)
                continue
            response = json.loads(await self.command(*command))
            if "--status" in args:
                values["$TICKET"] = response["documents"][0]["resource"]

            if "create" in args and "epic" in args:
                values["$EPIC"] = response["resource"]
            if "create" in args and "ticket" in args:
                values["$TICKET"] = response["resource"]
            if "show" in args and "ticket" in args:
                if "--markdown" in args:
                    self.assertIn("## Description", response["body"])
                values["$REV"] = response["revision"]
                values["$TAGS_VERSION"] = str(response["tags_version"])
                Path(values["fields.json"]).write_text(
                    json.dumps(response["fields"] | {"priority": "high"})
                )
            if "--epic" in args and "list" in args:
                self.assertEqual(
                    response["documents"][0]["resource"], values["$TICKET"]
                )
            if "request" in args and "show" in args:
                self.assertEqual(response["outcome"], "pending")
                self.assertEqual(
                    self.board.journal.read(uid(85))[0].project_key, "compiler"
                )
        self.assertEqual(self.board.journal.read(uid(85))[1], "confirmed")
        updated = await self.port.get("ticket", values["$TICKET"])
        self.assertEqual(
            updated.fields, TicketFields("Measure build time", priority="high")
        )
        self.assertEqual(updated.tags, ("epic:" + values["$EPIC"],))

    async def test_markdown_and_extracted_body_are_separate_reads(self) -> None:
        with patch.object(self.port, "editable", wraps=self.port.editable) as editable:
            await self.command("epic", "show", uid(20), "--body")
            editable.assert_not_awaited()
            await self.command("epic", "show", uid(20), "--markdown")
            editable.assert_awaited_once_with("epic", uid(20))
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            parser().parse_args(["ticket", "show", uid(10), "--body", "--markdown"])
