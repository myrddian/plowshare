"""Excalibur planning project identities across the public Plowshare SDK."""

from __future__ import annotations

import json
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

from plowshare import Client, Reply
from plowshare.contracts import (
    CurrentDocumentDto,
    DocumentConnectionDtoSelectionVariant1Dto,
    InformationAdmissionDto,
    InformationContentMetadataDto,
    InformationDocumentsListResultDto,
    InformationTypeIdentityDto,
)
from test_agile import configuration, content, contract, entry, original, uid
from websockets.asyncio.server import ServerConnection, serve

from plowshare_agile.journal import Intent
from plowshare_agile.model import EpicFields, ProjectFields, TicketFields
from plowshare_agile.sdk import SdkBoardPort, metadata


class ProjectSdkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.legacy = configuration(Path("unused"))
        self.config = replace(self.legacy, project_type=uid(5), project_version=uid(6))
        self.client = AsyncMock(spec=Client)
        self.port = SdkBoardPort(self.client, self.config)

    def projected(self, number: int, key: str, kind: str) -> CurrentDocumentDto:
        definition = contract(self.config, kind)
        fields: ProjectFields | EpicFields | TicketFields
        if kind == "project":
            fields = ProjectFields(key, "Planning")
            name = f"agile-project/{key}.md"
        else:
            fields = TicketFields("Work") if kind == "ticket" else EpicFields("Goal")
            name = f"agile-project/{key}/{kind}/{uid(number)}.md"
        return replace(
            entry(number),
            source_name=name,
            content_metadata=InformationContentMetadataDto(
                type_=InformationTypeIdentityDto(
                    type_=definition.type_,
                    version=definition.version,
                    ordinal=definition.ordinal,
                    slug=definition.slug,
                    label=definition.label,
                    definition_hash=definition.definition_hash,
                ),
                metadata_hash="b" * 64,
                metadata=metadata(fields),
            ),
        )

    def page(
        self, *documents: CurrentDocumentDto, limit: int = 100, offset: int = 0
    ) -> Reply[InformationDocumentsListResultDto]:
        return Reply(
            "OK",
            None,
            InformationDocumentsListResultDto(
                projection="metadata-v1",
                documents=documents,
                limit=limit,
                offset=offset,
            ),
        )

    async def test_project_typed_create_crosses_public_socket_once(self) -> None:
        received: list[str] = []
        fields = ProjectFields("dawn", "Dawn")
        request_id = uid(37)

        async def handle(socket: ServerConnection) -> None:
            async for message in socket:
                row = json.loads(message)
                received.append(row["type"])
                payload = row["payload"]
                self.assertEqual(
                    payload["scope"],
                    {"kind": "project", "project": "fixture", "includeGlobal": False},
                )
                self.assertEqual(payload["view"], "content-types-v1")
                if row["type"] == "information.types.get":
                    self.assertEqual(payload["version"], uid(6))
                    result: dict[str, object] = {
                        "type": uid(5),
                        "version": uid(6),
                        "slug": "agile-project",
                        "description": "Planning",
                        "label": "Project",
                        "ordinal": 1,
                        "definitionHash": "a" * 64,
                        "presentation": {},
                        "schema": {"type": "object"},
                        "profile": "plowshare-document-metadata/1",
                    }
                else:
                    self.assertEqual(row["type"], "information.upload")
                    self.assertEqual(payload["requestId"], request_id)
                    self.assertEqual(payload["name"], "agile-project/dawn.md")
                    self.assertNotIn("expectedRevision", payload)
                    self.assertEqual(
                        payload["typing"],
                        {
                            "mode": "set",
                            "version": uid(6),
                            "metadata": {"key": "dawn", "title": "Dawn"},
                        },
                    )
                    result = {
                        "resource": uid(10),
                        "revision": uid(1010),
                        "created": True,
                    }
                await socket.send(
                    json.dumps(
                        {
                            "id": row["id"],
                            "type": row["type"],
                            "protocol_version": "plowshare-v1",
                            "payload": {"code": "OK", "said": None, "payload": result},
                        }
                    )
                )

        async with serve(handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            async with await Client.connect(
                f"http://127.0.0.1:{port}",
                "fixture-bearer",
                legacy_transport=True,
                dispatch_mode="ordered",
            ) as client:
                result = await SdkBoardPort(client, self.config).submit(
                    Intent("create", "project", request_id, fields, body="# Dawn")
                )
                self.assertEqual(result.resource, uid(10))
        self.assertEqual(received, ["information.types.get", "information.upload"])

    async def test_creates_preserve_legacy_names_and_scope_new_work(self) -> None:
        for kind, fields in (
            ("epic", EpicFields("Epic")),
            ("ticket", TicketFields("Work")),
        ):
            for key, prefix in (
                ("default", f"agile-{kind}"),
                ("dawn", f"agile-project/dawn/{kind}"),
            ):
                self.client.request.side_effect = [
                    Reply("OK", None, contract(self.config, kind)),
                    Reply(
                        "OK",
                        None,
                        InformationAdmissionDto(
                            created=True, resource=uid(37), revision=uid(1037)
                        ),
                    ),
                ]
                await self.port.submit(
                    Intent(
                        "create",
                        kind,
                        uid(42),
                        fields,
                        body="Work",
                        project_key=key,
                    )
                )
                upload = self.client.request.call_args.args[0]
                self.assertEqual(upload.name, f"{prefix}/{uid(42)}.md")
                self.assertEqual(upload.typing.metadata, metadata(fields))
                self.assertEqual(upload.scope.project, self.config.project)

    async def test_project_header_must_match_resource_name_and_type(self) -> None:
        current = self.projected(10, "dawn", "project")
        self.client.request.return_value = self.page(current, limit=51)
        (project,) = await self.port.list("project", ())
        self.assertEqual(project.fields, ProjectFields("dawn", "Planning"))
        self.assertEqual(project.project_key, "dawn")
        for wrong in (
            replace(current, source_name="agile-project/other.md"),
            self.projected(10, "dawn", "epic"),
        ):
            self.client.request.return_value = self.page(wrong, limit=51)
            with self.assertRaises(ValueError):
                await self.port.list("project", ())

    async def test_reserved_names_fail_closed_and_legacy_configuration_does_not_mix(
        self,
    ) -> None:
        current = self.projected(10, "dawn", "ticket")
        legacy = SdkBoardPort(self.client, self.legacy)
        self.assertEqual(await legacy.list("project", ()), ())
        with self.assertRaises(ValueError):
            await legacy.submit(
                Intent(
                    "create",
                    "ticket",
                    uid(37),
                    TicketFields("New"),
                    body="work",
                    project_key="dawn",
                )
            )
        self.client.request.assert_not_awaited()
        self.client.request.return_value = self.page(current)
        with self.assertRaisesRegex(ValueError, "project schema"):
            await legacy.list("ticket", ())
        for name in (
            f"../ticket/{uid(10)}.md",
            f"dawn/epic/{uid(10)}.md",
            f"default/ticket/{uid(10)}.md",
            "dawn.md",
            "dawn/ticket/invalid.md",
            f"dawn/ticket/{uid(10)}",
            f"dawn//ticket/{uid(10)}.md",
        ):
            self.client.request.return_value = self.page(
                replace(current, source_name="agile-project/" + name)
            )
            with self.assertRaises(ValueError):
                await self.port.list("ticket", ())

    async def test_detail_and_original_body_share_the_project_binding(self) -> None:
        current = self.projected(10, "dawn", "ticket")
        selected = Reply(
            "OK",
            None,
            DocumentConnectionDtoSelectionVariant1Dto(
                kind="readable", document=current
            ),
        )
        portable = original(current, "Work")
        self.client.request.side_effect = [
            selected,
            Reply("OK", None, content(self.config, current)),
            selected,
            Reply("OK", None, portable),
            selected,
            Reply(
                "OK",
                None,
                replace(
                    portable,
                    sidecar=replace(portable.sidecar, source_name=entry().source_name),
                ),
            ),
        ]
        doc = await self.port.get("ticket", current.resource)
        editable = await self.port.editable("ticket", current.resource)
        self.assertEqual((doc.project_key, editable.project_key), ("dawn", "dawn"))
        with self.assertRaises(ValueError):
            await self.port.editable("ticket", current.resource)

    async def test_batched_epic_validation_rejects_other_projects(self) -> None:
        self.client.request.return_value = self.page(
            self.projected(20, "dawn", "epic"), self.projected(21, "noon", "epic")
        )
        await self.port.validate_epics((uid(20),), "dawn")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            await self.port.validate_epics((uid(20), uid(21)), "dawn")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            await self.port.validate_epics((uid(21),))
        self.assertEqual(self.client.request.await_count, 3)

    async def test_multiple_boards_use_bounded_projected_pages(self) -> None:
        tickets = [self.projected(n, "dawn", "ticket") for n in range(100)]
        self.client.request.side_effect = [
            self.page(*tickets),
            self.page(self.projected(100, "noon", "ticket"), offset=100),
        ]
        rows = await self.port.list("ticket", ())
        self.assertEqual(len(rows), 101)
        self.assertEqual(rows[-1].project_key, "noon")
        self.assertEqual(self.client.request.await_count, 2)
        projects = [self.projected(n, f"p{n}", "project") for n in range(51)]
        self.client.request.side_effect = [self.page(*projects, limit=51)]
        with self.assertRaisesRegex(ValueError, "50-project"):
            await self.port.list("project", ())
