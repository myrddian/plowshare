import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';
import {
  emptyFilters,
  visibleTickets,
  epicProgress,
  decodeSnapshot,
  decodeOverview,
  decodePending,
  newProject,
  decodeDocument,
  topicTags,
  bodyForSave,
  requestIdentity,
  replaceDocument,
} from '../src/plowshare_agile/web/model.mjs';

test('request identities work without secure-context randomUUID and remain distinct', () => {
  const random = {
    getRandomValues: (bytes) => webcrypto.getRandomValues(bytes),
  };
  const values = Array.from({ length: 100 }, () => requestIdentity(random));
  assert.equal(new Set(values).size, 100);
  for (const value of values)
    assert.match(
      value,
      /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/,
    );
  assert.throws(() => requestIdentity({}), TypeError);
});

const id = (n) =>
  `${n.toString(16).padStart(8, '0')}-1111-4111-8111-111111111111`;
const ticket = (n, tags, changes = {}) => ({
  project_key: 'default',
  resource: id(n),
  revision: id(n + 100),
  owner: 'fixture',
  tags,
  fields: {
    title: `Ticket ${n}`,
    kind: 'feature',
    status: 'ready',
    priority: 'normal',
    assignee: 'Alex',
    iteration: 'Next',
    ...changes,
  },
  body: null,
});
const tickets = [
  ticket(1, [`epic:${id(20)}`, `epic:${id(21)}`, 'sdk', 'websocket']),
  ticket(2, [`epic:${id(20)}`, 'sdk'], { status: 'done' }),
  ticket(3, [`epic:${id(21)}`, 'websocket'], { assignee: 'Sam' }),
];
const directory = {
  project: 'fixture',
  board: 'default',
  projectsEnabled: true,
  projects: [
    { key: 'default', title: 'Default' },
    { key: 'flight-2', title: 'Flight 2' },
  ],
};

test('validate project identity, names and retained board context', () => {
  assert.deepEqual(newProject('flight-2', 'Flight 2'), directory.projects[1]);
  for (const key of [
    '',
    'default',
    'A',
    '-a',
    '9',
    'a--b',
    'b-',
    'a/b',
    'x'.repeat(49),
    null,
  ])
    assert.throws(() => newProject(key, 'Title'));
  for (const title of ['', ' ', ' Name', 'A\nB', 'a'.repeat(101), null])
    assert.throws(() => newProject('a', title));
  assert.deepEqual(decodePending({ id: id(1) }), {
    id: id(1),
    board: 'default',
  });
  const saved = { id: id(2), board: 'flight-2' };
  assert.deepEqual(decodePending(saved), saved);
  assert.throws(() => decodePending({ ...saved, board: '../foreign' }));
});

test('snapshot, direct reads and targeted refresh enforce the selected project', () => {
  const board = 'flight-2';
  const row = { ...tickets[0], project_key: board };
  const snapshot = { ...directory, board, tickets: [row], epics: [] };
  assert.deepEqual(decodeSnapshot(snapshot, board), snapshot);
  assert.deepEqual(replaceDocument(snapshot, 'ticket', row), snapshot);
  assert.throws(() => decodeDocument(row, 'ticket', 'default'));
  assert.throws(() => replaceDocument(snapshot, 'ticket', tickets[0]));
  assert.throws(() => decodeSnapshot(snapshot, 'default'));
  assert.throws(() => decodeSnapshot({ ...snapshot, tickets }, board));
  assert.throws(() =>
    decodeSnapshot({ ...snapshot, projects: [directory.projects[0]] }, board),
  );
  assert.throws(() =>
    decodeSnapshot({ ...snapshot, projectsEnabled: false }, board),
  );
});

test('overview counts tickets once across statuses and rejects incomplete or malformed data', () => {
  const rows = directory.projects.map((project) => ({
    ...project,
    epics: 2,
    backlog: 1,
    ready: 2,
    in_progress: 3,
    done: 4,
  }));
  const overview = decodeOverview({ projects: rows });
  assert.equal(overview[1].tickets, 10);
  assert.equal(overview[1].counts['in-progress'], 3);
  for (const ready of [-1, 1.5, '1', Number.MAX_SAFE_INTEGER, null])
    assert.throws(() => decodeOverview({ projects: [{ ...rows[0], ready }] }));
  for (const projects of [[], [rows[1]], [rows[0], rows[0]], null])
    assert.throws(() => decodeOverview({ projects }));
});

test('displayed tag versions stay exact and malformed preconditions are refused', () => {
  for (const version of [0, 4, Number.MAX_SAFE_INTEGER]) {
    assert.equal(
      decodeDocument({ ...tickets[0], tags_version: version }, 'ticket')
        .tags_version,
      version,
    );
  }
  for (const version of [-1, 0.5, Number.MAX_SAFE_INTEGER + 1, '4', true]) {
    assert.throws(
      () => decodeDocument({ ...tickets[0], tags_version: version }, 'ticket'),
      /tag version/,
    );
  }
  assert.equal(decodeDocument(tickets[0], 'ticket').tags_version, undefined);
  assert.equal(
    decodeDocument({ ...tickets[0], tags_version: null }, 'ticket')
      .tags_version,
    undefined,
  );
});

test('a targeted authorized read replaces one document and preserves other rows', () => {
  const snapshot = decodeSnapshot({ ...directory, tickets, epics: [] });
  const updated = { ...tickets[0], revision: id(999), tags: ['changed'] };
  const result = replaceDocument(snapshot, 'ticket', updated);
  assert.deepEqual(result.tickets[0], updated);
  assert.deepEqual(result.tickets.slice(1), tickets.slice(1));
  assert.deepEqual(snapshot.tickets, tickets);
  const added = replaceDocument(result, 'epic', {
    project_key: 'default',
    resource: id(20),
    revision: id(120),
    owner: 'fixture',
    fields: { title: 'Epic' },
    tags: [],
    body: null,
  });
  assert.equal(added.epics.length, 1);
  assert.equal(added.tickets.length, 3);
  assert.throws(
    () => replaceDocument(added, 'ticket', ticket(20, [])),
    /duplicate/,
  );
  const full = decodeSnapshot({
    ...directory,
    tickets: Array.from({ length: 100 }, (_, n) => ticket(n + 1, [])),
    epics: [],
  });
  assert.throws(
    () => replaceDocument(full, 'ticket', ticket(101, [])),
    /board size/,
  );
});

test('epics and topics intersect without duplicating a shared ticket', () => {
  const filters = {
    ...emptyFilters(),
    epics: [id(20), id(21)],
    tags: ['sdk', 'websocket'],
    assignee: 'Alex',
    iteration: 'Next',
  };
  assert.deepEqual(
    visibleTickets(tickets, filters).map((v) => v.resource),
    [id(1)],
  );
  assert.equal(visibleTickets(tickets, { ...filters, kind: 'bug' }).length, 0);
  assert.equal(visibleTickets(tickets, emptyFilters()).length, 3);
});
test('overlapping epic totals remain independent and empty epics have no completed work', () => {
  assert.deepEqual(epicProgress(tickets, id(20)), { total: 2, done: 1 });
  assert.deepEqual(epicProgress(tickets, id(21)), { total: 2, done: 0 });
  assert.deepEqual(epicProgress(tickets, id(99)), { total: 0, done: 0 });
  assert.deepEqual(topicTags(tickets), ['sdk', 'websocket']);
});
test('boundary rejects malformed metadata, duplicate identities and nonstring text', () => {
  assert.throws(() =>
    decodeDocument(
      { ...tickets[0], fields: { ...tickets[0].fields, status: 'closed' } },
      'ticket',
    ),
  );
  assert.throws(() =>
    decodeDocument({ ...tickets[0], resource: 'a readable title' }, 'ticket'),
  );
  assert.throws(() =>
    decodeSnapshot({
      ...directory,
      tickets: [tickets[0], tickets[0]],
      epics: [],
    }),
  );
  assert.throws(() =>
    decodeDocument(
      {
        ...tickets[0],
        fields: { ...tickets[0].fields, title: { html: '<script>' } },
      },
      'ticket',
    ),
  );
});
test('document prose is kept as text and unknown response members are projected away', () => {
  const value = decodeDocument(
    {
      ...tickets[0],
      fields: { ...tickets[0].fields, title: '<img onerror=evil>' },
      body: '<script>evil</script>',
      secret: 'ignored',
    },
    'ticket',
  );
  assert.equal(value.fields.title, '<img onerror=evil>');
  assert.equal(value.body, '<script>evil</script>');
  assert.equal(value.secret, undefined);
});
test('opening original Markdown does not rewrite CRLF bytes during a metadata save', () => {
  const source = '\ufeff## Heading\r\n\r\n**Original**\r\n';
  assert.equal(
    bodyForSave(source, source.replaceAll('\r\n', '\n'), false),
    null,
  );
  assert.equal(bodyForSave(source, source, true), null);
  assert.equal(bodyForSave(source, '## Edited\n', true), '## Edited\n');
});
