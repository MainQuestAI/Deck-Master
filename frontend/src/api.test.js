import { test, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { ApiError, getVersion, getDeck, putDeck, cancelRun, buildDeck, restoreVersion, exportDeck, fileUrl, mergeWorkspace, createDraft, createPageId, draftPatch, createContextDraft, contextUnitPatch, formatFinding, addReview, resolveReview, adoptCandidate, comparisonSnapshot, reorderPages, movePageRelative, removePagePatch } from './api.js';

const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });

test('page moves return the full order with stable IDs without mutating the original', () => {
  const order = ['p1', 'p2', 'p3', 'p4'];
  assert.deepEqual(reorderPages(order, 'p3', 0), ['p3', 'p1', 'p2', 'p4']);
  assert.deepEqual(reorderPages(order, 'p2', 3), ['p1', 'p3', 'p4', 'p2']);
  assert.deepEqual(reorderPages(order, 'p2', -10), ['p2', 'p1', 'p3', 'p4']);
  assert.deepEqual(reorderPages(order, 'p2', 20), ['p1', 'p3', 'p4', 'p2']);
  assert.deepEqual(order, ['p1', 'p2', 'p3', 'p4']);
  assert.equal(reorderPages(order, 'p2', 1), order);
  assert.equal(reorderPages(order, 'missing', 0), order);
  assert.equal(reorderPages([], 'missing', 0).length, 0);
});

test('relative page moves clamp at the first and last positions', () => {
  const order = ['p1', 'p2', 'p3'];
  assert.deepEqual(movePageRelative(order, 'p2', -1), ['p2', 'p1', 'p3']);
  assert.deepEqual(movePageRelative(order, 'p2', 1), ['p1', 'p3', 'p2']);
  assert.equal(movePageRelative(order, 'p1', -1), order);
  assert.equal(movePageRelative(order, 'p3', 1), order);
});

test('page removal pairs the remaining full order with an id-only page patch', () => {
  const order = ['p1', 'p2', 'p3'];
  assert.deepEqual(removePagePatch(order, 'p2'), { order: ['p1', 'p3'], pages: [{ id: 'p2' }] });
  assert.deepEqual(order, ['p1', 'p2', 'p3']);
  assert.deepEqual(removePagePatch(['p1'], 'p1'), { order: [], pages: [{ id: 'p1' }] });
});

test('review writes preserve original text and keep global and page scopes distinct', async () => {
  const requests = [];
  globalThis.fetch = async (url, options) => {
    requests.push([url, options.method, options.body && JSON.parse(options.body)]);
    return Response.json({ id: 3 });
  };
  await addReview('全稿意见\n原文');
  await addReview('不够像流程\n节点 4 应连接 2', '页/3');
  await resolveReview(3);
  assert.deepEqual(requests, [
    ['/api/reviews', 'POST', { text: '全稿意见\n原文' }],
    ['/api/reviews', 'POST', { text: '不够像流程\n节点 4 应连接 2', page_id: '页/3' }],
    ['/api/reviews/3/resolve', 'POST', undefined],
  ]);
});

test('comparison freezes the same layer and adopts the displayed file even after polling changes the candidate', async () => {
  const page = { id: '页/3', content: { title: '原稿' }, image: { file: 'image.png' }, svg: { file: 'old.svg' }, preview: 'current.png' };
  const result = { page_id: page.id, result_file: 'candidate.svg', result_preview: 'candidate.png', current_basis: 'basis-a' };
  const selected = comparisonSnapshot({ id: 4, kind: 'svg' }, result, page, 2);
  page.svg.file = 'new-current.svg';
  page.preview = 'later.png';
  result.result_file = 'late.svg';
  result.result_preview = 'late.png';
  result.current_basis = 'basis-b';
  assert.equal(selected.currentFile, 'old.svg');
  assert.equal(selected.candidateFile, 'candidate.svg');
  assert.equal(selected.currentView, 'current.png');
  assert.equal(selected.candidateView, 'candidate.png');
  assert.equal(selected.currentBasis, 'basis-a');
  const image = comparisonSnapshot({ id: 5, kind: 'image' }, result, page, 3);
  assert.equal(image.currentFile, 'image.png');
  assert.equal(image.currentView, 'image.png');
  assert.equal(image.candidateView, 'late.svg');
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/runs/4/adopt/%E9%A1%B5%2F3');
    assert.deepEqual(JSON.parse(options.body), { expected_file: 'candidate.svg' });
    return Response.json({ error: '候选已更新' }, { status: 409 });
  };
  await assert.rejects(adoptCandidate(selected.runId, selected.pageId, selected.candidateFile), error => error.status === 409);
});

test('table findings show the cell location and expected and actual text', () => {
  const output = formatFinding({
    code: 'table_cell_text_mismatch', table_id: 't1', row_id: 'r2', column_id: 'c3',
    expected: '合成原文', actual: '回读文字',
  });
  for (const detail of ['表格单元格文字不一致', '表格 t1', '行 r2', '列 c3', '期望："合成原文"', '实际："回读文字"']) {
    assert.ok(output.includes(detail), output);
  }
});

test('finding details retain empty values and support partial table locations', () => {
  const output = formatFinding({ code: 'table_cell_text_mismatch', table_id: 't1', expected: ' ', actual: '' });
  assert.ok(output.includes('表格 t1'));
  assert.ok(output.includes('期望：" "'));
  assert.ok(output.includes('实际：""'));
  assert.ok(!output.includes('undefined'));
  assert.equal(formatFinding({ code: 'missing_node', text: '正文', element: 'n1' }), '缺少节点：正文（n1）');
  assert.equal(formatFinding({ code: 'new_code' }), 'new_code');
  const cell = formatFinding({ code: 'unreadable_text', table_id: 't1', row: 1, column: 0 });
  assert.ok(cell.includes('第 2 行') && cell.includes('第 1 列'));
});

test('save sends the bare patch and retains submitted input on conflict', async () => {
  const page = { id: 'p1', content: { title: '原稿', body_blocks: [] }, notes: '讲稿' };
  const draft = createDraft(page, 2);
  draft.page.content.title = '作者输入';
  const patch = draftPatch(draft);
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/deck?base=2');
    assert.equal(options.method, 'PUT');
    assert.deepEqual(JSON.parse(options.body), patch);
    return Response.json({ exit_code: 5, submitted: patch, conflicts: [{ unit: 'page:p1', current: page }] }, { status: 409 });
  };
  await assert.rejects(putDeck(2, patch), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 409);
    assert.deepEqual(error.data.submitted, patch);
    return true;
  });
  assert.equal(draft.page.content.title, '作者输入');
  assert.equal(page.content.title, '原稿');
  assert.equal(patch.pages[0].notes, undefined);
});

test('draftPatch includes todo and refs when they change, and omits them when notes-only', () => {
  const page = { id: 'p1', content: { title: '原稿', body_blocks: [] }, notes: '讲稿', todo: ['旧待补'], refs: ['旧出处'] };
  const draft = createDraft(page, 2);
  draft.page.todo = ['新待补'];
  draft.page.refs = ['新出处', '第二出处'];
  assert.deepEqual(draftPatch(draft), { pages: [{ id: 'p1', todo: ['新待补'], refs: ['新出处', '第二出处'] }] });
  const notesOnly = createDraft(page, 2);
  notesOnly.page.notes = '只改讲稿';
  assert.deepEqual(draftPatch(notesOnly), { pages: [{ id: 'p1', notes: '只改讲稿' }] });
});

test('draftPatch includes kind and argument changes, handles explicit null clear, and ignores unchanged defaults', () => {
  const page = { id: 'p1', content: { title: '原稿', body_blocks: [] }, notes: '讲稿' };
  const clean = createDraft(page, 2);
  clean.page.kind = '';
  clean.page.argument = null;
  assert.deepEqual(draftPatch(clean), { pages: [{ id: 'p1' }] });

  const edited = createDraft(page, 2);
  edited.page.kind = 'judgment';
  edited.page.argument = { reasons: ['效率提升'], evidence: [{ text: '实测数据', ref: 'm1 p2' }], reasoning: '直接支持', rebuttal: '' };
  assert.deepEqual(draftPatch(edited), {
    pages: [{
      id: 'p1',
      kind: 'judgment',
      argument: edited.page.argument,
    }],
  });

  const withArg = { ...page, kind: 'judgment', argument: edited.page.argument };
  const cleared = createDraft(withArg, 3);
  cleared.page.argument = null;
  assert.deepEqual(draftPatch(cleared), { pages: [{ id: 'p1', argument: null }] });
});

test('same-version polling refreshes runs; older polls cannot undo saves', () => {
  const current = { version: 3, runs: [{ status: 'open' }] };
  const incoming = { version: 3, runs: [{ status: 'cancelled' }] };
  assert.equal(mergeWorkspace(current, incoming), incoming);
  assert.equal(mergeWorkspace(current, { version: 2 }), current);
});

test('polling replaces workspace runs and reviews without rewriting local drafts', () => {
  const page1 = { id: 'p1', content: { title: '原稿一', body_blocks: [] }, notes: '讲稿一' };
  const page2 = { id: 'p2', content: { title: '原稿二', body_blocks: [] }, notes: '讲稿二' };
  const drafts = {
    p1: createDraft(page1, 3),
    p2: createDraft(page2, 3),
  };
  drafts.p1.page.content.title = '第 1 页未保存标题';
  drafts.p2.page.notes = '第 2 页未保存讲稿';
  const before = { p1: structuredClone(drafts.p1), p2: structuredClone(drafts.p2) };
  const current = { version: 3, deck: { pages: [page1, page2] }, runs: [{ id: 1, status: 'open' }], reviews: [] };
  const incoming = {
    version: 3,
    deck: { pages: [
      { ...page1, content: { title: '服务端仍是原稿一', body_blocks: [] } },
      { ...page2, notes: '服务端仍是讲稿二' },
    ] },
    runs: [{ id: 1, status: 'cancelled' }],
    reviews: [{ id: 9, text: '新意见' }],
  };
  const merged = mergeWorkspace(current, incoming);
  assert.equal(merged, incoming);
  assert.equal(merged.runs[0].status, 'cancelled');
  assert.equal(merged.reviews[0].text, '新意见');
  assert.deepEqual(drafts.p1, before.p1);
  assert.deepEqual(drafts.p2, before.p2);
  assert.notEqual(drafts.p1.page, merged.deck.pages[0]);
  assert.notEqual(drafts.p2.page, merged.deck.pages[1]);
});

test('createDraft clones the page so a later workspace replacement cannot rewrite author input', () => {
  const page = { id: 'p16', content: { title: '原稿', body_blocks: [] }, notes: '讲稿' };
  const draft = createDraft(page, 1);
  page.content.title = '轮询后的服务端标题';
  page.notes = '轮询后的讲稿';
  assert.equal(draft.page.content.title, '原稿');
  assert.equal(draft.original.content.title, '原稿');
  draft.page.content.title = '作者草稿';
  assert.equal(page.content.title, '轮询后的服务端标题');
  assert.equal(draft.original.content.title, '原稿');
});

test('editing one page draft leaves the other page draft and its patch unchanged', () => {
  const page1 = { id: 'p1', content: { title: '原稿一', body_blocks: [] }, notes: '讲稿一' };
  const page2 = { id: 'p2', content: { title: '原稿二', body_blocks: [] }, notes: '讲稿二' };
  const drafts = {
    p1: createDraft(page1, 1),
    p2: createDraft(page2, 1),
  };
  drafts.p2.page.notes = '第 2 页未保存讲稿';
  const other = structuredClone(drafts.p2);
  drafts.p1.page.content.title = '只改第一页';
  assert.deepEqual(drafts.p2, other);
  assert.deepEqual(draftPatch(drafts.p1), { pages: [{ id: 'p1', content: drafts.p1.page.content }] });
  assert.deepEqual(draftPatch(drafts.p2), { pages: [{ id: 'p2', notes: '第 2 页未保存讲稿' }] });
  assert.equal(JSON.stringify(draftPatch(drafts.p1)).includes('p2'), false);
  assert.equal(JSON.stringify(draftPatch(drafts.p2)).includes('p1'), false);
});

test('cancel posts to the selected run endpoint', async () => {
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/runs/7/cancel');
    assert.equal(options.method, 'POST');
    return Response.json({ runs: [{ id: 7, status: 'cancelled' }] });
  };
  assert.equal((await cancelRun(7)).runs[0].status, 'cancelled');
});

test('downloads retain status warnings and content', async () => {
  const status = { missing_pages: ['p2'], stale_pages: ['p1'], input_changed: true };
  globalThis.fetch = async (url, options) => {
    if (url === '/api/export/pptx') {
      assert.equal(options.headers.Accept, 'application/json');
      return Response.json({ url: '/api/files/immutable', status });
    }
    assert.equal(url, '/api/files/immutable');
    return new Response('download');
  };
  const result = await exportDeck('pptx');
  assert.deepEqual(result.status, status);
  assert.equal(await result.blob.text(), 'download');
  assert.equal(result.filename, 'deck.pptx');
});

test('input, missing-tool and network errors remain actionable', async () => {
  for (const status of [400, 404, 500, 503]) {
    globalThis.fetch = async () => Response.json({ error: '工具失败，请安装工具后重试' }, { status });
    await assert.rejects(getDeck(), (error) => error.status === status && error.message.includes('重试'));
  }
  globalThis.fetch = async () => { throw new TypeError('network'); };
  await assert.rejects(getDeck(), /deck serve/);
});

test('file URLs take the reference before its first dot without render-time validation', () => {
  assert.equal(fileUrl(`${'a'.repeat(64)}.jpg`), `/api/files/${'a'.repeat(64)}`);
  assert.equal(fileUrl(null), null);
  assert.equal(fileUrl('invalid.jpg'), '/api/files/invalid');
});

test('requests time out after 15 seconds', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let signal;
  globalThis.fetch = async (_url, options) => {
    signal = options.signal;
    return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }));
  };
  const rejected = assert.rejects(getDeck(), /超时.*重试/);
  t.mock.timers.tick(14999);
  assert.equal(signal.aborted, false);
  t.mock.timers.tick(1);
  await rejected;
  assert.equal(signal.aborted, true);
});

test('builds remain pending beyond the default timeout and complete normally', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let signal;
  let finish;
  globalThis.fetch = (url, options) => {
    assert.equal(url, '/api/build');
    assert.equal(options.method, 'POST');
    signal = options.signal;
    return new Promise((resolve, reject) => {
      finish = resolve;
      signal.addEventListener('abort', () => reject(signal.reason), { once: true });
    });
  };
  const pending = buildDeck();
  t.mock.timers.tick(15000);
  assert.equal(signal.aborted, false);
  t.mock.timers.tick(300000);
  assert.equal(signal.aborted, false);
  finish(Response.json({ id: 1 }));
  assert.deepEqual(await pending, { id: 1 });
});

test('caller cancellation still aborts builds without a client timeout', async () => {
  globalThis.fetch = async (_url, { signal }) => {
    signal.throwIfAborted();
    return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }));
  };
  const controller = new AbortController();
  const rejected = assert.rejects(buildDeck(controller.signal), (error) => error.name === 'AbortError');
  controller.abort();
  await rejected;
  await assert.rejects(buildDeck(controller.signal), (error) => error.name === 'AbortError');
});

test('restore timeout reports an unknown result and asks to refresh', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  globalThis.fetch = async (url, { method, signal }) => {
    assert.equal(url, '/api/restore/2');
    assert.equal(method, 'POST');
    return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }));
  };
  const rejected = assert.rejects(restoreVersion(2), (error) => {
    assert.match(error.message, /结果未知/);
    assert.match(error.message, /刷新/);
    assert.doesNotMatch(error.message, /重试/);
    return true;
  });
  t.mock.timers.tick(15000);
  await rejected;
});

test('timeout covers response content and caller cancellation still aborts polling', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  globalThis.fetch = async (_url, { signal }) => ({
    ok: true,
    json: () => {
      signal.throwIfAborted();
      return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }));
    },
  });
  const pending = getDeck();
  const rejected = assert.rejects(pending, /超时/);
  await Promise.resolve();
  t.mock.timers.tick(15000);
  await rejected;

  const controller = new AbortController();
  const cancelled = getDeck(controller.signal);
  const aborted = assert.rejects(cancelled, (error) => error.name === 'AbortError');
  await Promise.resolve();
  controller.abort();
  await aborted;
});

test('Card B: deleting a page then creating another preserves unsaved drafts', async () => {
  const page = { id: 'p1', content: { title: '原稿', body_blocks: [] }, notes: '讲稿' };
  const drafts = { p1: createDraft(page, 1) };
  drafts.p1.page.content.title = '作者未保存的输入';
  drafts.p1.page.notes = '作者未保存的讲稿';
  const before = structuredClone(drafts.p1);
  // The Host deletes the page; polling must not remove its local draft.
  globalThis.fetch = async () => Response.json({ version: 2, deck: { pages: [] } });
  const workspace = await getDeck();
  const id = createPageId(workspace.deck.pages, drafts);
  assert.match(id, /^p[0-9a-f]{8}$/);
  assert.equal(Object.hasOwn(drafts, id), false);
  globalThis.fetch = async (_url, options) => {
    const patch = JSON.parse(options.body);
    assert.deepEqual(patch, { order: [id], pages: [{ id }] });
    return Response.json({ version: 3, deck: { pages: [{ ...page, id }] } });
  };
  const result = await putDeck(workspace.version, { order: [id], pages: [{ id }] });
  drafts[id] = createDraft(result.deck.pages[0], result.version);
  assert.deepEqual(drafts.p1, before);
  assert.notEqual(drafts[id], drafts.p1);
  assert.equal(result.deck.pages.some(item => item.id === 'p1'), false);
  assert.equal(drafts.p1.page.content.title, '作者未保存的输入');
  assert.equal(drafts.p1.page.notes, '作者未保存的讲稿');
});

test('Card B: page IDs retry collisions with both saved pages and draft keys', () => {
  const pages = [{ id: 'p11111111' }];
  const drafts = { p22222222: createDraft({ id: 'p22222222' }, 1) };
  const candidates = ['11111111-aaaa', '22222222-bbbb', '33333333-cccc'];
  const id = createPageId(pages, drafts, () => candidates.shift());
  assert.equal(id, 'p33333333');
  assert.equal(candidates.length, 0);
  assert.deepEqual(pages, [{ id: 'p11111111' }]);
  assert.deepEqual(Object.keys(drafts), ['p22222222']);
});


test('editing only the goal sends the complete brief and keeps the patch independent', async () => {
  const brief = { title: '合成方案', audience: '业务团队', task_type: '首提', goal: '确认范围', constraints: ['只用公开材料'], page_limit: 12 };
  const draft = createContextDraft(brief, 7);
  draft.value.goal = '确认试点';
  const patch = contextUnitPatch('brief', draft);
  assert.deepEqual(patch, { brief: { ...brief, goal: '确认试点' } });
  patch.brief.constraints.push('另一个值');
  assert.deepEqual(draft.value.constraints, brief.constraints);
  assert.deepEqual(draft.original, brief);
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/deck?base=7');
    assert.deepEqual(JSON.parse(options.body), { brief: { ...brief, goal: '确认试点' } });
    return Response.json({ version: 8, deck: { brief: draft.value } });
  };
  await putDeck(draft.base, contextUnitPatch('brief', draft));
});

test('editing one pillar preserves other pillars and all framing lists', () => {
  const framing = { thesis: '先试点', pillars: [{ title: '范围', points: ['小范围'] }, { title: '行动', points: ['落实负责人'] }], facts: ['已有流程'], assumptions: ['有负责人'], questions: ['何时开始？'] };
  const draft = createContextDraft(framing, 7);
  draft.value.pillars[0].points[0] = '分两批试点';
  assert.deepEqual(contextUnitPatch('framing', draft), { framing: {
    ...framing, pillars: [{ title: '范围', points: ['分两批试点'] }, framing.pillars[1]],
  } });
  assert.deepEqual(draft.original, framing);
});

test('context drafts clone nested inputs independently and unchanged units produce no patch', () => {
  const framing = { thesis: '', pillars: [{ title: '', points: ['支持点'] }], facts: [], assumptions: [], questions: [] };
  const draft = createContextDraft(framing, 1);
  assert.equal(contextUnitPatch('framing', draft), null);
  framing.pillars[0].points.push('外部修改');
  assert.deepEqual(draft.original.pillars[0].points, ['支持点']);
  draft.value.pillars[0].points[0] = '草稿修改';
  assert.deepEqual(draft.original.pillars[0].points, ['支持点']);
  draft.value = structuredClone(draft.original);
  assert.equal(contextUnitPatch('framing', draft), null);
});


test('version reads use the exact snapshot endpoint and preserve error statuses', async () => {
  const snapshot = { version: 6, deck: { brief: { title: '历史方案' }, pages: [] } };
  const requests = [];
  globalThis.fetch = async (url, options) => {
    requests.push([url, options.method || 'GET']);
    return Response.json(snapshot);
  };
  assert.deepEqual(await getVersion(6), snapshot);
  assert.deepEqual(requests, [['/api/versions/6', 'GET']]);
  for (const status of [400, 404, 500]) {
    globalThis.fetch = async () => Response.json({ error: '无法读取版本' }, { status });
    await assert.rejects(getVersion(6), error => error instanceof ApiError && error.status === status && !!error.data.error);
  }
});


test('dirty tracks author changes across all draft areas without treating draft existence as edits', async () => {
  const { createDraft, createContextDraft, isPageDraftDirty, hasUnsavedInputs } = await import('./api.js');
  const page = { id: 'p1', content: { title: 'Original' }, notes: '', purpose: '', layout: '', todo: [], refs: [] };
  const draft = createDraft(page, 1);
  const contexts = { brief: createContextDraft({ title: 'Task' }, 1), framing: null };
  assert.equal(isPageDraftDirty(draft), false);
  draft.conflict = { error: 'Conflict' };
  assert.equal(isPageDraftDirty(draft), false);
  draft.page.notes = 'Notes';
  assert.equal(isPageDraftDirty(draft), true);
  draft.page.notes = '';
  assert.equal(isPageDraftDirty(draft), false);
  assert.equal(hasUnsavedInputs({ p1: draft }, contexts, { deck: '  ' }), false);
  contexts.brief.value.title = 'New task';
  assert.equal(hasUnsavedInputs({}, contexts, {}), true);
  assert.equal(hasUnsavedInputs({}, {}, { deck: 'Actual review' }), true);
  draft.page.notes = 'Notes';
  assert.equal(hasUnsavedInputs({ p1: draft }, {}, { deck: '' }), true);
});

test('vite dev proxy only permits absent or local dev origins', async () => {
  const { isAllowedDevOrigin } = await import('../vite.config.js');
  assert.equal(isAllowedDevOrigin(undefined, 5173), true);
  assert.equal(isAllowedDevOrigin('http://127.0.0.1:5173', 5173), true);
  assert.equal(isAllowedDevOrigin('http://localhost:5173', 5173), true);
  assert.equal(isAllowedDevOrigin('https://evil.example', 5173), false);
  assert.equal(isAllowedDevOrigin('http://127.0.0.1:9999', 5173), false);
  assert.equal(isAllowedDevOrigin('null', 5173), false);
});

test('pollDeck sends If-None-Match and returns unchanged on 304 without parsing body', async () => {
  const { pollDeck } = await import('./api.js');
  const seenHeaders = [];
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/deck');
    seenHeaders.push(options.headers || {});
    if (options.headers?.['If-None-Match'] === '"w1-abc"') {
      return new Response(null, { status: 304, headers: { ETag: '"w1-abc"' } });
    }
    return new Response(JSON.stringify({ version: 2 }), {
      status: 200,
      headers: { 'Content-Type': 'application/json', ETag: '"w1-abc"' },
    });
  };
  const first = await pollDeck();
  assert.equal(first.unchanged, false);
  assert.equal(first.etag, '"w1-abc"');
  assert.deepEqual(first.data, { version: 2 });

  const second = await pollDeck({ etag: first.etag });
  assert.equal(second.unchanged, true);
  assert.equal(second.etag, '"w1-abc"');
  assert.equal(second.data, null);
  assert.deepEqual(seenHeaders, [{}, { 'If-None-Match': '"w1-abc"' }]);
});

test('createVisibilityPoller pauses when document is hidden and polls immediately when visible again', async (t) => {
  const { createVisibilityPoller } = await import('./api.js');
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let listener = null;
  const fakeDoc = {
    hidden: false,
    addEventListener(event, fn) { if (event === 'visibilitychange') listener = fn; },
    removeEventListener(event, fn) { if (event === 'visibilitychange' && listener === fn) listener = null; },
  };
  let calls = 0;
  const stop = createVisibilityPoller({
    doc: fakeDoc,
    intervalMs: 1500,
    poll: async () => { calls += 1; },
  });
  await Promise.resolve();
  assert.equal(calls, 1);

  fakeDoc.hidden = true;
  listener();
  t.mock.timers.tick(10000);
  await Promise.resolve();
  assert.equal(calls, 1);

  fakeDoc.hidden = false;
  listener();
  await Promise.resolve();
  assert.equal(calls, 2);

  stop();
  assert.equal(listener, null);
});

test('workspace changes replace higher versions and writes carry the captured identity', async () => {
  const a = { workspace_id: 'a', version: 20 };
  for (const version of [1, 20, 30]) {
    const b = { workspace_id: 'b', version };
    assert.equal(mergeWorkspace(a, b), b);
  }
  const controller = new AbortController();
  let resolve;
  globalThis.fetch = (url, options) => {
    assert.equal(options.headers['X-Deck-Workspace'], 'a');
    return new Promise(done => { resolve = done; });
  };
  const pending = putDeck(20, {}, { workspaceId: 'a', signal: controller.signal });
  controller.abort();
  resolve(Response.json({ version: 21 }));
  await assert.rejects(pending, { name: 'AbortError' });
});
