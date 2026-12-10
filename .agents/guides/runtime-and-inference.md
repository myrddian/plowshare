# Runtime and inference

Read this when changing agent admission, the turn loop, model dispatch, streamed
previews, inference budgets or usage accounting. For definition source ownership
and workspace access, also read [applications and files](applications-files.md).
For provider queues, admission or capacity ownership, read
[backpressure](backpressure.md) before changing saturation behavior.

## Mental model

An admitted run executes a server-owned turn loop; jobs expose its live progress
and retain outcomes while inference dispatch owns provider admission and usage.
The observable stream, durable conversation and accounting ledger describe the
same work through separate lifecycle and disclosure contracts.

## Start in code

- [Runs](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/agents/Runs.java) owns surface-independent run submission;
  [JobStore](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/agents/JobStore.java) owns live job handles and lifecycle events.
- [JobRuntime](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/agents/JobRuntime.java) owns the turn loop and final output;
  [JobWatch](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/agents/JobWatch.java) publishes droppable progress observations.
- [LlmDispatcher](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/llm/dispatch/LlmDispatcher.java) owns routed and pinned dispatch;
  [CallAuthorization](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/llm/dispatch/CallAuthorization.java) separates live authority,
  retained allowance evidence and preview disclosure policy.
- [InferenceAccounting](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/llm/dispatch/InferenceAccounting.java) is the provider accounting
  boundary; [UsageReports](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/llm/accounting/UsageReports.java) owns authorized reporting.

## Log, Trajectory and model projection

One conversation has recorded history and several purpose-specific readings.
Neither a visible row nor a context-eligible label proves a particular provider request.

| View | Meaning and limits |
| --- | --- |
| Durable log | Typed entries and provenance recorded through `Transcript`/`LoggedEntry`; broader than model input. |
| Chat | Human presentation. `conversation.chat` pages standing projectable entries; Desktop also filters recorded Trajectory rows for its chat display. |
| Trajectory | `conversation.trajectory` reads recorded work, including covered entries, diagnostics and reasoning when retained; pages can be filtered or excerpted. |
| Projection | `conversation.projection` constructs the next opening or reconstructs a selected turn's opening history; its view contains roles/text, not a complete wire request. |
| Context / count | `conversation.context` reports components and turn measurements; `conversation.context.count` explicitly counts the next ordinary projection, not consumed usage. |
| Context snapshot | `conversation.context.snapshot` constructs a timestamped next-projection preview with tools/settings; optional measurement generates no answer or inference spend. Drafts/transient execution additions and image bytes are absent. |
| Actual inference evidence | Retained invocation and accounting call/attempt records describe dispatch/model/usage when recorded; a preview or reconstructed projection is not that evidence or a full provider-payload receipt. |

Trajectory pages can attach a side-effect receipt to the exact original tool call.
The result entry keeps its existing payload. The optional `conversation.tool.trace`
read requires current conversation visibility and loads debug metadata only on
explicit request. Trajectory pagination and model projection perform no trace reads.

A lossless `file_read` records the original UTF-8 text, including empty windows,
with separate typed window metadata. The runtime delivers paging guidance after
the complete tool batch. A release check that would modify the text withholds
the exact result. Span-only and converted providers continue to return views.

Compaction writes summaries and coverage markers while keeping original rows;
separate retention can eject tool-result payloads. Projection selects eligible
standing history, adds the agent block and applies tool-result/summary policies.
Diagnostics, hook records and recorded THINKING are not replayed as later model
context; hook effects can change a request, and runtime notes can reach the active run.
Historical `systemBlockAsSent` attests only to the stored block. Current tool policy
can change reconstructed references/seams; it does not certify the whole old request.
Keep current read authority, speaker/provenance and usage attribution distinct.
Live deltas are droppable previews; they neither replace nor guarantee log retention.

Failed streaming calls retain bounded beginning/end samples of reasoning, partial
answer text and tool-call fragments in nonprojected `DIAGNOSTIC` error entries,
with character counts, truncation and timing. They are diagnostic evidence, never
completed assistant messages or executable tool calls. Large captures use numbered
parts within the trajectory entry excerpt limit so every retained sample is readable.
Failed turns record their
terminal summary without adding a projected assistant answer. Explicit retry uses
the existing conversation continuation boundary, preserving completed tool results
and current authority; it never automatically repeats an uncertain effect. A
delegate can publish authorized thinking on its parent's preview channel without
replacing the parent's answer, progress counters or terminal lifecycle.
A plain model-call exception or transport failure inside a tool reaches the parent as a
failed tool result through the ordinary post-call authority and disclosure checks.
Specialized failures such as security refusals retain their owning policy.
Ordinary delegated `UNAVAILABLE`/`SUB_AGENT_FAILED` outcomes are failure tool
results, not fatal parent exceptions. `agent_run` can explicitly retry its own
retained child by conversation, checking the original task/images, home, callee
and current authority. Session-loss and mandatory review/stage contracts retain
their owning gates; a failed reviewer never certifies an answer.

Conversation-search SQL cancellation (including PostgreSQL `57014`) becomes a
recoverable `ReadUnavailableException` only at the search owner after its archive
transactions unwind. The runtime records the failed tool result and can continue
with earlier completed tool results. No partial search window, automatic SQL/model
retry or replay of earlier effects is produced. Actual archive connection failures
retain their fatal dependency policy; cancellation of a generic archive write still
retains unavailable/effect-uncertainty semantics.

Trace [Transcript](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/agents/Transcript.java), [EntryKind](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/agents/EntryKind.java),
[Projection](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/agents/Projection.java)/[Compaction](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/agents/Compaction.java) and [ContextCountFrames](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/ws/ContextCountFrames.java).
See the [conversation manual](../../docs/manual/03-architecture.md#log-trajectory-and-model-projection) for the user-facing comparison.

## Reasoning limits and recovery

Local `provider: vllm` selects the shared OpenAI transport's explicit vLLM dialect.
Profile `reasoning` limits carry a thinking-token budget, a reasoning-only time/repetition
monitor and an optional lower-effort recovery. `ReasoningPolicy` owns validated limits and
an admission-time deadline; `ReasoningMonitor` holds only a bounded suffix per stream.
`JobRuntime` owns the one recovery per activation through ordinary budget/authority admission.
The transport never retries a generated reasoning failure. Completed tool results survive;
partial output remains diagnostic, and any answer/tool fragment disables reasoning-only recovery.
The profile deadline covers scheduling, provider queueing and reasoning recovery until
streamed answer text or tool arguments arrive. After that, only nonempty answer text
or arguments renew the output inactivity window. The operation's absolute ceiling
still bounds the stream. Failed fragments stay in protected Trajectory diagnostics.
Unconfigured providers/profiles keep their behavior; unsupported reasoning limits fail clearly.
See [model profiles](../../docs/model-profiles.md#vllm-thinking-budgets-and-reasoning-recovery)
and [ADR 0075](../../docs/decisions/0075-bounded-reasoning-recovery.md).

The dispatcher labels streamed completion timeouts by their operation. Skill
summaries share the fold budget and report a skill-summary timeout. Conversation
folds, prompts, and SECURITY reviews have their own timeout descriptions.

## Model-output recovery

`ModelOutputRecovery` and its sandbox `modelOutput.recover` bridge implement the
[bounded recovery policy](../../docs/decisions/0074-model-output-recovery-policy.md).
Use declared contracts and existing journaled, model-only delegation; never run
the document summariser as a privileged shortcut or replay research/tools to fix
formatting. One targeted summary or structural correction consumes the original
allowance. Invalid results require review; domain evidence checks still apply.

Runtime recovery decisions and scripted JSON parsing append roleless diagnostics
with retained source references. Keep them out of model projection and compaction
input. `ScriptStore.Input` carries a host-only observer excluded from JSON; it is
not a guest capability or a second journal. Native repair commands cannot be
rewritten by hooks into a different task or a worker with capabilities.

## Rules that are easy to miss

A durable job row records that work happened; it does not recreate a lost thread
or grant a restarted worker permission to continue. Keep live handles, durable
outcomes and persisted conversation entries distinct.

`WorkspaceRuns` pauses work that actually depends on a client workspace. A viewer
disconnect alone does not pause server work. Reopening the serving client uses
`WorkspaceRecovery`'s private attachment capability, retains the logical session
and rechecks source and execution authority. Paused jobs remain active for
conversation exclusion and cancellation. Unknown file writes/commands are blocked,
never replayed. Safely paused ordinary roots can recover after server restart;
workflow-owned roots require their own recovery owner and remain blocked. See
[workspace pause/resume](../../docs/client-workspace-pause-resume-plan.md#implementation-and-current-limits).

Provider calls run outside database transactions. Dispatcher admission and final
output checks remain necessary after queueing: a prior permission check or usage
attribution is not a reusable execution permit. Read [AUTH](auth.md) when changing
identity, grants, budget authority, retained execution or result disclosure.

Ordinary explicitly LIVE calls may emit irretractable previews. Unknown/internal
callers default to BUFFERED. `CallAuthorization.and()` adds a check-only fence and
preserves the original owner's policy. Contained, information-dependent,
regeneration, filtering and response-guard paths retain their separate withholding
checks. Progress delivery never substitutes for final authority or durable output.

Keep provider token observations nullable when absent. A reported zero differs
from unknown; token completion and price completion are independent. Preserve
call/attempt identity, routing evidence and unsettled accounting through failures.

Price lookup uses the exact billing route and wire model. ZERO_RATE explicitly
prices at zero; a verified provider charge replaces arithmetic. Missing prices
otherwise remain unknown. Admission freezes the price snapshot; overrides affect
future admissions without rewriting retries or booked history. Cache/reasoning
tokens are subsets, never additional totals. Cache hit rate is token-weighted
cache-read/input, only with full valid paired coverage and no active or incomplete
attempts in the selected cohort; zero input has no rate. Unknown cost does not
hide valid token metrics.

Handled model/tool dependency failures are observed through `FailureReporter` before
conversion to an outcome. Retained runtime copies preserve the same reporter. Session
loss and read-capacity failures have distinct fixed metric kinds and sampled, message-free
WARN diagnostics; counts do not depend on job event delivery. JobStore also reports
unexpected task/listener exceptions. These are boundary observations, not unique incident
counts; see [server failure diagnostics](../../docs/server-administration.md#server-failure-diagnostics).

## Personal intent review

`ApprovalReviewSessions` binds personal policy to the retained execution owner,
current authenticated user task, original allowance and usage owner. Ordinary
`RunTool` and `ReviewedFileTool` bindings use the shared tri-state SECURITY flow;
Auto adds a tool-free personal bot consult only after Smart clears. Deterministic
Reject rules and current authority/provider fences cannot be overridden by a bot.
Policy is private server data exposed by owner-only policy operations, not an
agent-editable Personal file. A missing policy is Manual; an invalid policy never
supplies stale automatic permission.

The run can supply matching completed operation IDs to file and command reviewers,
and matching released search hits to the web reviewer. These observations explain
task relevance. Keep approval eligibility, authenticated task evidence and
destination checks independent of this history. See the [coverage boundaries](../../docs/approval-policies.md#coverage-boundaries)
and [web review lifecycle](../../docs/web-tool-security-design.md#request-lifecycle).

Human questions retain the original tool name and exact arguments through
`SuspendedRunCalls`. The claim prevents replay. A receipt can prove a refusal
before dispatch, a sent request with unknown effect, or a typed confirmation
from the original remote file provider. A retained remote file mutation whose
reply times out receives a tool error while its effect stays unknown. Recovery
without authoritative effect evidence must not replay the original call.
Directly admitted file mutations use the same journal and need no approval row.
A stopped-turn continuation can settle its original invocation without reissuing it.
Verification uses bounded reads on the same provider binding and keeps file
bytes and hashes out of Trajectory metadata. A remote reply timeout stays
unknown even if the expected bytes later appear.
A retained `run` claims its own approval, not another matching standing grant.
Typed file approval requires its displayed input digest and permits once or
deny only. Review diagnostics are audit-only Trajectory entries, never model
instructions or chain-of-thought storage. Inference remains in the existing
journal and allowance; there is no independent durable reviewer-stage workflow.

Coverage is direct `run`, `file_read`, `file_edit`, `file_delete`, `file_move`.
Native acceptance/stage-check ports, discovery/code-map reads, provider-atomic
base-file revisions and access extensions remain distinct gaps. Do not infer
those capabilities from an enum or an LLM Clear. See [personal approval policies](../../docs/approval-policies.md).

## Agent budget consent

Shipped agent defaults provide at least one model call per declared step; shared
parent/delegate spending and retries can still exhaust the allowance first.
The runtime tells eligible agents their remaining steps/calls and warns at
50/20/10/5 percent. `request_budget` asks for a one-time extension through existing
approval controls; reaching a limit can ask without another model call.
Approval resumes the retained task, preserving spending, original conversations,
working history and delegated call slots. Recovery rechecks immutable authority;
it does not create replacement work or replay uncertain effects. SYSTEM work and
board wake windows retain their existing owners. See [ADR 0073](../../docs/decisions/0073-agent-budget-consent-and-continuation.md).

## Bounded work

Required contract: each active admission/turn/provider unit needs a configured,
positive finite completion deadline covering queueing, waits, IO and result delivery.
Short interactive reads, controls and acceptance use a 2-second default ceiling,
with normal completion much faster. Provider calls and active job steps need their own
appropriate configured deadlines and budgets; do not cap an entire job at 2 seconds.
Retries and nested calls consume the earlier remaining deadline, never reset it.
Park human/approval waits without holding active resources; bound service renewals.
After active expiry, cleanup has a separate positive finite configured drain budget.
On expiry stop new effects, request owned cancellation and withhold late output;
retain current authority/input fences and physical capacity until work actually ends.
An uncertain write keeps its original intent and receipt; never automatically replay.
Current: [LlmPool](../../plowshare-server/src/main/java/io/aeyer/plowshare/server/llm/dispatch/LlmPool.java) permits `NO_DEADLINE` queueing;
queue/transport timeouts and call budgets do not establish an end-to-end deadline.

## Legacy traps

Do not derive permission from the usage actor, treat every allowance binding as a
reason to suppress ordinary previews, or use DIRECT as the production authority
path. THINKING previews are not answer text; protected log retention is a separate
path. Socket loss must not cancel durable work or fabricate a terminal outcome.

## Checks

Choose the tests matching the changed boundary; these default tests use mocks or
in-memory collaborators:

```sh
./gradlew :plowshare-server:test --tests 'io.aeyer.plowshare.server.agents.LiveJobPreviewTest' --tests 'io.aeyer.plowshare.server.agents.RetainedExecutionTest'
./gradlew :plowshare-server:test --tests 'io.aeyer.plowshare.server.llm.dispatch.FilteredDispatcherTest' --tests 'io.aeyer.plowshare.server.llm.openai.OpenAiUsageTest'
```

For lifecycle changes, inspect `agents/DurableJobsTest`; for accounting changes,
inspect `llm/accounting/UsageObservationTest` and `ServiceUsageOwnershipTest`.
Do not enable database tests unless the assertion requires PostgreSQL behavior.
See [model usage accounting](../../docs/model-usage-accounting.md) and
[model profiles](../../docs/model-profiles.md) for configuration and provider details.
