---
name: agile-board
description: Read and maintain projects, tickets and overlapping epic groups in Excalibur through its CLI or granted Information tools.
---

Use the configured Excalibur Application. Its tickets and epics are typed
Information documents; assignment is planning metadata and grants no authority.
The four statuses are backlog, ready, in-progress and done. Reopening is allowed.

For an external coding agent, start with `excalibur howto` and use
`excalibur COMMAND ACTION --help` for the exact arguments. Use the configured
launcher or provide `--config "$AGILE_CONFIG"` before the command on a direct
installation. Never guess a server or request a bearer in chat. Run CLI mutations only
within the user's authorized task and configured identity's rights.

Use `projects list` to find the intended board and `projects overview` to
compare progress. Pass `--project KEY` before each ticket, epic and request
command. Omission selects Default. A project is a planning board inside the
configured Plowshare workspace and shares its permissions. Never combine
epics and tickets from different boards. When authorized, create a board with
`project create --key KEY --title TITLE --request-id UUID`. The key is
permanent. Use the originating board for any request recovery.

List with `tickets list` or `epics list`; inspect a selected resource with
`ticket show <UUID>`. Add `--markdown` for editable source or `--body` for
extracted text. Data commands return JSON on success. Use full UUIDs
in commands. Several `--epic` filters intersect, and a ticket can belong to
several epics without duplication.

Before creating a ticket, turn the request into a short description and observable
acceptance criteria. Retain these in a local Markdown file and use
`ticket create --title ... --body-file ... --request-id <fresh UUID>`. Do not
represent your proposed classification or completion as a human decision.

For updates, read first and supply the observed `--expected-revision` with a
fresh retained request UUID. `ticket update --fields-file` takes all six ticket
metadata fields. `ticket move` changes only status. A conflict requires a fresh
read and review of the intervening changes, not an automatic overwrite.

On uncertain delivery, stop mutations for that intent. Inspect `request show`
and use `request recover` only when recovery is authorized. Never repeat a create
under a new request UUID. A retained admission receipt is not a finished
investigation or evidence that extraction has completed.

Plowshare-native agents use their granted `information_read`/`information_write`
operations with installed type identities and exact revision fencing. Schema
management and owner-authored tags remain human controls in those tools. Do not
route through a CLI or shared service token to evade that restriction. Propose
epic changes for a person when that authority is unavailable.

AI can draft, compare and investigate. Keep a ticket's exact input revision,
findings and limitations explicit, and link retained evidence/run identities
when available. Do not mark Done merely because an agent run ended.
