# SimpleAgents

A reusable structure for building multi-agent systems with LangGraph, where agents return structured output that streams to a frontend field by field.

## Language

### Graph

**Graph**:
The compiled set of nodes and edges that carries one multi-agent task from its input to its final state.
_Avoid_: Pipeline, workflow, chain

**Node**:
One step of a graph, either an agent or a plain function. A plain function may ask a decision model.
_Avoid_: Step, stage

**Task**:
One execution of a node within a run. A node that runs several times in parallel has one task per copy.
_Avoid_: Node run, node instance, job

**Agent**:
A node that runs a model with tools, middleware, and an optional structured output schema.
_Avoid_: Bot, assistant, worker

**Decision model**:
A model that writes no text and answers one choice question about a text with how probable each option is, such as Jev. It is not a chat model, so no agent runs on one.
_Avoid_: Classifier, router model

**Graph definition**:
What the backend needs to run a graph without knowing what it does: the graph, the shape of its input, and what it reports when a run ends.
_Avoid_: Graph config, graph spec

**Middleware**:
A hook attached to one agent that runs around its model calls or tool calls. A graph has no middleware of its own.
_Avoid_: Interceptor, plugin, callback

**Port**:
An interface a graph receives for the length of one run, to read stored data that depends on what happens during the run. A port only reads, except file storage, which also adds files.
_Avoid_: Gateway, provider, service, adapter

**Fake port**:
A port that keeps its data in memory, which `scripts.run_node` and tests give a node so it needs no database. It loads its data from the `"$ports"` key of a node input file.
_Avoid_: Mock port, stub, in-memory port

### Tools

**Tool**:
A function an agent can call while it works, such as a web search.
_Avoid_: Function, action, skill

**Tool call**:
One request by an agent to execute a tool, with a tool input of its own.
_Avoid_: Tool use, tool run, invocation

**Tool input**:
The arguments an agent writes for one tool call.
_Avoid_: Arguments, args, parameters

**Tool call caption**:
The short text, with an optional emoji, shown to the person watching while a tool call executes. The model writes it, or the backend picks it from the list in the tool file.
_Avoid_: Tool message, status text, label

**Tool artifact**:
What a tool returns for the frontend, apart from the text the agent reads.
_Avoid_: Tool output, tool result, payload

**Hit**:
One page a web search returned.
_Avoid_: Result, match

### Run

**Run**:
One execution of a graph from its input to its final state.
_Avoid_: Job, execution, invocation

**Thread**:
One conversation whose checkpoints are kept together, so a later run can continue where an earlier run ended.
_Avoid_: Session, conversation, chat

**Checkpoint**:
A saved copy of the graph state, taken after every step of a run or only when the run ends, as the checkpoint policy of the graph decides.
_Avoid_: Snapshot, save point

**Checkpoint policy**:
What a graph does with the checkpoints of a thread, set by its `checkpoints` setting: keep none, delete them when a run ends, keep only the latest state, or keep all.
_Avoid_: Checkpoint mode, retention, durability

**Partial output**:
What every task of a run streamed before the run ended: its structured output fields so far and its message text. A graph adapter receives it to save what a cancelled or failed run produced.
_Avoid_: Interrupted output, draft, run snapshot

**Steer**:
To send new guidance to a run in progress, which each agent reads before its next model call.
_Avoid_: Interrupt, redirect, nudge

**Hold**:
To tell a run in progress that the user is typing, with a `run-hold` client event. A node that waits reads the moment of each hold from the run context, and keeps waiting while holds arrive.
_Avoid_: Typing signal, heartbeat, ping, keep-alive

**Run trigger**:
What lets the server start a run of one graph by itself, for an owner whose stored data says a run is due. The server checks it at one moment of every run of the graph it names, either once the run has adapted its graph input or once the run ends, and each time a timer ticks. A Postgres trigger is always written "database trigger".
_Avoid_: Schedule, job, cron, hook, runner

**Triggered run**:
A run a run trigger started, which no client event asked for. It starts from an empty graph input on the thread of its graph that the owner used last.
_Avoid_: Background run, scheduled run, automatic run

**Message**:
One chat message exchanged with a model. Never used for what travels between frontend and backend.
_Avoid_: Chat entry, turn

### Events

**Connection**:
The one open link between a browser tab and the backend, which outlives any single run.
_Avoid_: Socket, session, channel, bridge

**Graph event**:
An event LangGraph emits while a run is in progress, from any node whether or not it calls a model.
_Avoid_: LLM event, protocol event, stream event

**Server event**:
An event the backend sends to the frontend.
_Avoid_: Adapted event, message, server message

**Run event**:
A server event that belongs to one run and carries its position in that run's order.
_Avoid_: Run message, stream event

**Client event**:
An event the frontend sends to the backend.
_Avoid_: Message, request, command

**Graph event adapter**:
The part of the backend that turns graph events into server events.
_Avoid_: Encoder, handler, serializer

**Client event adapter**:
The part of the backend that turns client events into validated graph input.
_Avoid_: Decoder, handler, parser

**Graph adapter**:
The part of the server that does the work around a run of one graph that needs stored data: it adapts the graph input before the run, builds the run context, and adapts the graph output after it.
_Avoid_: Hook, run handler, lifecycle

### Structured output

**Structured output**:
The schema-validated object an agent returns instead of free text.
_Avoid_: Payload, result, response object

**Field**:
One value inside a structured output or a tool input at any depth, including a list or object that holds other fields.
_Avoid_: Key, property, attribute

**Field kind**:
What sort of value a field holds: string, number, boolean, null, list, or object.
_Avoid_: Field type, field format

**Field path**:
The full location of a field inside its structured output or tool input, listing every name and list position leading to it.
_Avoid_: Field name, field key, field address

**Field delta**:
The newly generated piece of a field value, sent while that field is still being generated.
_Avoid_: Chunk, token, partial

**Parsed field event**:
What the field parser emits for a field, before it is tied to the task that produced it.
_Avoid_: Parser event, raw field event

**Field event**:
A server event that is one of `field-start`, `field-delta`, or `field-finish`, marking where a field is in its generation.
_Avoid_: Field message, field update

**Tool event**:
A server event that is one of `tool-start`, `tool-finish`, or `tool-error`, marking where a tool call is in its execution.
_Avoid_: Tool message, tool update

### Stored data

**User**:
A person the backend keeps data for, known by the id the sign-in service gave them.
_Avoid_: Account, member, customer

**Local user**:
The one fixed user who owns every row on a backend that runs without sign-in.
_Avoid_: Default user, anonymous user, guest

**Owner**:
The user a row belongs to. Every row names one, except a row of a public table and the row of a user itself. A user who owns no row is still a user.
_Avoid_: Creator, tenant, author

**Table kind**:
Who reads and who writes the rows of a table. An owned table is read and written by the owner of each row, a shared table is also read by the users the owner named, and a public table is read by every user and written only by the backend.
_Avoid_: Table type, access level, visibility

**Share**:
A row of a `<table>_shares` table, which lets one user read one row of a shared table. Only the owner of that row writes it.
_Avoid_: Permission, grant, invite, access

**Database connection**:
One open link between the backend and Postgres. Never shortened to "connection", which is the link to a browser tab.
_Avoid_: Connection, session, client

**Migration**:
A SQL file that creates or changes tables, applied once to each database in the order of the file names.
_Avoid_: Schema change, script, patch

**Row model**:
The class that states the columns of one table, with one field per column.
_Avoid_: Entity, record, schema

**Run history**:
The saved threads and runs of every user: what each run was given, how it ended, and what it reported.
_Avoid_: Run log, run store, archive

### Files

**File**:
Stored bytes with a content type, such as an image or a PDF, kept for one owner. Text an app reads or edits is not a file.
_Avoid_: Asset, attachment, blob, upload

**File library**:
The saved files of every user, which a user can list, load, compare and delete.
_Avoid_: File store, file manager, gallery

**File storage**:
The port through which a graph saves and reads files as the owner of its run.
_Avoid_: File system, file service

**File bucket**:
The place that holds the bytes of every file.
_Avoid_: Blob store, disk, storage

**File link**:
A web address that loads one file for a short time without a sign-in.
_Avoid_: Signed URL, download link, file path

**Embedding**:
The list of numbers a model gives a file, placed so that files that look alike get embeddings that are close.
_Avoid_: Vector, encoding, feature

**Similarity**:
How close the embeddings of two files are, where 1 means they point the same way.
_Avoid_: Score, distance, match

### Sign-in

**Sign-in**:
How a person proves to the app which user they are. A setting switches it off, and every request then acts for the local user.
_Avoid_: Login, auth, registration

**Access token**:
The signed text the sign-in service gives a signed-in user, which every request carries until it expires.
_Avoid_: JWT, session token, key

**Authenticate**:
To find the user a request or a connection acts for, from its access token.
_Avoid_: Authorize, log in, verify

### Tests

**Automated test**:
A pytest test that checks one behavior with its own assertions, calls no real model, and is conducted on every change.
_Avoid_: Unit test, check, spec

**Test record**:
The folder kept from a test conducted once on a known date, holding what the test was for, the files that conducted it, its outputs, and what was concluded.
_Avoid_: Experiment, test run, test log, report
