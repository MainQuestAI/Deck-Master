import { test, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { JSDOM } from 'jsdom';

const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', {
  url: 'http://127.0.0.1:4173/',
  pretendToBeVisual: true,
});
const { window } = dom;
for (const [key, value] of Object.entries({
  window,
  document: window.document,
  navigator: window.navigator,
  HTMLElement: window.HTMLElement,
  Element: window.Element,
  Node: window.Node,
  DocumentFragment: window.DocumentFragment,
  MutationObserver: window.MutationObserver,
  localStorage: window.localStorage,
  sessionStorage: window.sessionStorage,
  Event: window.Event,
  MouseEvent: window.MouseEvent,
  getComputedStyle: window.getComputedStyle.bind(window),
  IS_REACT_ACT_ENVIRONMENT: true,
})) {
  Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
}

const { createElement, act } = await import('react');
const { createRoot } = await import('react-dom/client');
const { safeExportFilename } = await import('./api.js');
const { default: App } = await import('./App.jsx');
const { collectBuildWarnings, groupDeliveryWarnings } = await import('./components/scenes/DeliveryView.jsx');
const { DeckMasterProvider, useDeckMaster } = await import('./context/DeckMasterContext.jsx');

function sampleWorkspace(workspaceId = 'ws-demo-0001') {
  return {
    workspace_id: workspaceId,
    version: 5,
    deck: {
      brief: { title: '季度汇报: Q4/计划', audience: '管理层', task_type: '汇报', goal: '确认预算', decision: '批准试点', concerns: ['周期'], narrator: { role: '负责人', tone: '直接' }, constraints: [], page_limit: 10 },
      materials: [],
      framing: { thesis: '聚焦试点', storyline: ['背景', '行动'], pillars: [], facts: [], assumptions: [], questions: [] },
      style: { canvas: { width_px: 1280, height_px: 720, slide_width_in: 13.333, slide_height_in: 7.5 }, palette: [], fonts: [], assets: [] },
      pages: [
        {
          id: 'p1', purpose: '核心结论', layout: '双栏', kind: 'judgment', argument: null,
          content: { title: '第一页结论', subtitle: '', body_blocks: [{ type: 'paragraph', id: 'a1', text: '正文' }], labels: [], footnotes: [], callouts: [] },
          notes: '讲稿一', todo: [], refs: [], image: { file: 'img1.png', basis: 'b1' }, svg: null, native: null, preview: null, open_reviews: 0,
        },
        {
          id: 'p2', purpose: '行动计划', layout: '时间线', kind: 'explanation', argument: null,
          content: { title: '第二页行动', subtitle: '', body_blocks: [{ type: 'paragraph', id: 'a2', text: '行动' }], labels: [], footnotes: [], callouts: [] },
          notes: '讲稿二', todo: [], refs: [], image: null, svg: null, native: null, preview: null, open_reviews: 0,
        },
      ],
    },
    artifact_status: { build_mode: 'svg', missing_pages: [], stale_pages: [], stale_images: ['p1'] },
    default_build: { id: 12, version_id: 4, input_changed: true, warning: '有新改动', build_missing_pages: [] },
    content_review: { status: 'stale', methods: ['self_check'], version_id: 4, unreviewed_pages: ['p2'] },
    runs: [],
    reviews: [
      { id: 1, method: 'self_check', version_id: 4, page_id: null, text: '自检条目' },
      { id: 2, method: 'other_model', version_id: 4, page_id: null, text: '跨模型检查条目' },
    ],
    history: [{ id: 5, created_at: '2026-11-26T00:00:00Z', summary: '保存正文' }],
  };
}

const sampleBuildDetail = {
  id: 12,
  version_id: 4,
  created_at: '2026-11-26T00:00:00Z',
  pptx_url: '/api/files/aaaa',
  current_version: 5,
  input_changed: true,
  readback_available: true,
  readback_matches_current: false,
  pages: [{ page_id: 'p1', title: '第一页结论', source_order: 1, pptx_slide: 1 }],
  findings: {
    status: 'fail',
    findings: [{ code: 'missing_visible_atom', page_id: 'p1', text: '缺少正文' }],
  },
  content_review: { status: 'reviewed', methods: ['other_model'], version_id: 4, unreviewed_pages: [] },
  current_content_review: { status: 'stale', methods: ['self_check'], version_id: 4, unreviewed_pages: ['p2'] },
  warnings: [
    // Test real backend stale_image payload shape even when message is omitted (legacy builds)
    // as well as current backend shared_layout message.
    { level: 'warning', code: 'stale_image', page_id: 'p1' },
    { level: 'warning', code: 'shared_layout', pages: ['p1', 'p2'], message: '本组第 1、2 页复用同一题头，请核对节奏' },
  ],
};

let root;
const originalSessionStorage = globalThis.sessionStorage;

afterEach(async () => {
  if (root) {
    await act(async () => { root.unmount(); });
    root = null;
  }
  Object.defineProperty(globalThis, 'sessionStorage', { configurable: true, writable: true, value: originalSessionStorage });
  try { originalSessionStorage.clear(); } catch { /* ignore */ }
  document.body.innerHTML = '<div id="root"></div>';
});

test('empty delivery keeps prior downloads and sends the first page with an original to the Host', async () => {
  const ws = sampleWorkspace();
  ws.deck.pages.reverse();
  ws.artifact_status = { build_mode: 'empty', missing_pages: ['p2', 'p1'], stale_pages: [], stale_images: [] };
  globalThis.fetch = async url => Response.json(String(url).startsWith('/api/builds/') ? sampleBuildDetail : ws);
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });
  await act(async () => { document.querySelector('#nav-delivery').click(); });
  const button = text => [...document.querySelectorAll('button')].find(btn => btn.textContent === text);
  assert.equal(button('构建 PPTX').disabled, true);
  assert.equal(button('下载 PPTX').disabled, false);
  assert.equal(button('下载 Markdown').disabled, false);
  await act(async () => { button('制作第 02 页可编辑页').click(); });
  assert.equal(document.querySelector('#host-handoff select').value, 'rebuild_editable');
  assert.equal(document.activeElement, document.querySelector('#host-handoff select'));
});

test('safeExportFilename sanitizes unsafe title characters and falls back cleanly', () => {
  assert.equal(safeExportFilename('季度汇报: Q4/计划*', 'pptx'), '季度汇报 Q4 计划.pptx');
  assert.equal(safeExportFilename('   ...   ', 'md'), 'deck.md');
  assert.equal(safeExportFilename('', 'pptx'), 'deck.pptx');
});

test('delivery view shows content_review, current_content_review, warnings, and jumps directly to unreviewed pages and findings', async () => {
  const ws = sampleWorkspace();
  globalThis.fetch = async (url) => {
    if (String(url).startsWith('/api/builds/')) return Response.json(structuredClone(sampleBuildDetail));
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });

  // Unified review method labels & sidebar aria-current.
  assert.equal(document.querySelector('#nav-overview').getAttribute('aria-current'), 'page');
  assert.ok(document.body.textContent.includes('自检'));
  assert.ok(document.body.textContent.includes('另一模型检查'));
  assert.equal(document.body.textContent.includes('Host 自检'), false);

  // Gallery aria-pressed check.
  await act(async () => { document.querySelector('#nav-gallery').click(); });
  assert.equal(document.querySelector('#nav-gallery').getAttribute('aria-current'), 'page');
  const pressed = [...document.querySelectorAll('.segmented-control button')].find(btn => btn.getAttribute('aria-pressed') === 'true');
  assert.ok(pressed);

  // Navigate to DeliveryView and verify live vs build-snapshot content reviews + warnings + jumps.
  await act(async () => { document.querySelector('#nav-delivery').click(); });
  const liveReviewBox = document.querySelector('[aria-label="当前作品内容审阅"]');
  assert.ok(liveReviewBox);
  assert.ok(liveReviewBox.textContent.includes('需复审'));
  const buildReviewBox = document.querySelector('[aria-label="默认构建来源版本内容审阅"]');
  assert.ok(buildReviewBox);
  assert.ok(buildReviewBox.textContent.includes('已审阅'));
  assert.ok(buildReviewBox.textContent.includes('另一模型检查'));

  // stale_image warning without message must map to actionable Chinese, never leaking raw "stale_image".
  const warningBox = document.querySelector('[aria-label="交付警告"]');
  assert.ok(warningBox.textContent.includes('第 01 页原图制作依据已变，请核对或重绘原图'));
  assert.equal(warningBox.textContent.includes('stale_image'), false);
  assert.ok(warningBox.textContent.includes('复用同一题头'));

  // Click unreviewed page button -> jumps directly to PageReaderView for p2.
  const jumpP2 = [...liveReviewBox.querySelectorAll('button')].find(btn => btn.textContent.includes('第 02 页'));
  assert.ok(jumpP2);
  await act(async () => { jumpP2.click(); });
  assert.ok(document.querySelector('h1').textContent.includes('第二页行动'));

  // Go back to DeliveryView and click readback finding -> jumps to p1.
  await act(async () => { document.querySelector('#nav-delivery').click(); });
  const findingBtn = [...document.querySelectorAll('details button')].find(btn => btn.textContent.includes('构建时第 1 页'));
  assert.ok(findingBtn);
  await act(async () => { findingBtn.click(); });
  assert.ok(document.querySelector('h1').textContent.includes('第一页结论'));
});

test('a failed readback exposes the exact downloaded cell and its expected text even when inputs match', async () => {
  const ws = sampleWorkspace();
  const result = structuredClone(sampleBuildDetail);
  result.readback_matches_current = true;
  result.input_changed = false;
  ws.default_build.input_changed = false;
  result.findings.findings = [{
    code: 'table_cell_text_mismatch', page_id: 'p1', table_id: '1',
    row: 1, column: 2, expected: '5 分钟', actual: '15 分钟',
  }];
  globalThis.fetch = async url => Response.json(String(url).startsWith('/api/builds/') ? result : ws);
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });
  await act(async () => { document.querySelector('#nav-delivery').click(); });
  const problem = document.querySelector('details[open] li');
  assert.ok(problem.textContent.includes('"5 分钟"'));
  assert.ok(problem.textContent.includes('"15 分钟"'));
  await act(async () => { problem.querySelector('button').click(); });
  assert.ok(document.querySelector('h1').textContent.includes(ws.deck.pages[0].content.title));
});

test('delivery view keeps recent build snapshot alongside updated live content_review and never mislabels live review as build review', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const ws = sampleWorkspace();
  ws.default_build = null;
  ws.content_review = { status: 'unreviewed', methods: [], version_id: 5, unreviewed_pages: ['p1', 'p2'] };
  globalThis.fetch = async (url, options = {}) => {
    if (options.method === 'POST' && url === '/api/build') {
      return Response.json({
        id: 20,
        version_id: 5,
        url: '/api/files/bbbb',
        missing_pages: [],
        stale_pages: [],
        stale_images: [],
        warnings: [],
        content_review: { status: 'unreviewed', methods: [], version_id: 5, unreviewed_pages: ['p1', 'p2'] },
      });
    }
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });
  await act(async () => { document.querySelector('#nav-delivery').click(); });

  // Before any build, only live review is shown — never labeled as build source review.
  assert.ok(document.querySelector('[aria-label="当前作品内容审阅"]').textContent.includes('未审阅'));
  assert.equal(document.querySelector('[aria-label="默认构建来源版本内容审阅"]'), null);
  assert.equal(document.querySelector('[aria-label="最近构建来源版本内容审阅"]'), null);

  // Trigger build -> downloadSnapshot appears with recent build review.
  const buildBtn = [...document.querySelectorAll('button')].find(btn => btn.textContent === '构建 PPTX');
  await act(async () => { buildBtn.click(); });
  assert.ok(document.querySelector('[aria-label="最近构建来源版本内容审阅"]').textContent.includes('未审阅'));

  // When Host records a content review on the same version, live review immediately updates to "已审阅"
  // while the recent build snapshot stays visible with its build-time status.
  ws.content_review = { status: 'reviewed', methods: ['self_check'], version_id: 5, unreviewed_pages: [] };
  await act(async () => { t.mock.timers.tick(1500); });
  assert.ok(document.querySelector('[aria-label="当前作品内容审阅"]').textContent.includes('已审阅'));
  assert.ok(document.querySelector('[aria-label="最近构建来源版本内容审阅"]').textContent.includes('未审阅'));
});

test('draft continuity survives a second reload before Restore/Dismiss and isolates workspaces by workspace_id across title renames', async () => {
  const ws = sampleWorkspace('ws-alpha-1111');
  globalThis.fetch = async (url) => {
    if (String(url).startsWith('/api/builds/')) return Response.json(structuredClone(sampleBuildDetail));
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });

  // Edit brief title without saving -> mirrored into sessionStorage under workspace_id.
  const editBtn = [...document.querySelectorAll('button')].find(btn => btn.textContent === '编辑任务信息');
  await act(async () => { editBtn.click(); });
  const titleLabel = [...document.querySelectorAll('label')].find(node => node.querySelector('span')?.textContent === '作品标题');
  const titleInput = titleLabel.querySelector('input');
  await act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(titleInput, '尚未保存的新标题');
    titleInput.dispatchEvent(new window.Event('input', { bubbles: true }));
  });

  // First reload: recovery banner shows, user does NOT click Restore or Dismiss yet!
  // Also simulate server brief.title rename on the same workspace_id.
  ws.deck.brief.title = '服务端重命名后的标题';
  await act(async () => { root.unmount(); });
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });
  assert.ok(document.querySelector('[aria-label="未保存草稿恢复提示"]'));

  // Second reload BEFORE clicking Restore/Dismiss: draft must STILL be intact (regression for same-cycle remove race)!
  await act(async () => { root.unmount(); });
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });
  const banner = document.querySelector('[aria-label="未保存草稿恢复提示"]');
  assert.ok(banner);
  assert.ok(banner.textContent.includes('版本 5'));

  // A different project served on the same port (different workspace_id) must NOT see ws-alpha's draft!
  await act(async () => { root.unmount(); });
  const otherWs = sampleWorkspace('ws-beta-2222');
  globalThis.fetch = async (url) => {
    if (String(url).startsWith('/api/builds/')) return Response.json(structuredClone(sampleBuildDetail));
    return Response.json(structuredClone(otherWs));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });
  assert.equal(document.querySelector('[aria-label="未保存草稿恢复提示"]'), null);

  // Switch back to ws-alpha: draft is STILL available and restores cleanly!
  await act(async () => { root.unmount(); });
  globalThis.fetch = async (url) => {
    if (String(url).startsWith('/api/builds/')) return Response.json(structuredClone(sampleBuildDetail));
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });
  const alphaBanner = document.querySelector('[aria-label="未保存草稿恢复提示"]');
  assert.ok(alphaBanner);
  const restoreBtn = [...alphaBanner.querySelectorAll('button')].find(btn => btn.textContent === '恢复草稿');
  await act(async () => { restoreBtn.click(); });

  const reopenBtn = [...document.querySelectorAll('button')].find(btn => btn.textContent === '编辑任务信息');
  await act(async () => { reopenBtn.click(); });
  const restoredLabel = [...document.querySelectorAll('label')].find(node => node.querySelector('span')?.textContent === '作品标题');
  assert.equal(restoredLabel.querySelector('input').value, '尚未保存的新标题');
});

test('disabled sessionStorage degrades silently without interrupting editing or navigation', async () => {
  const brokenStorage = {
    getItem() { throw new Error('SecurityError'); },
    setItem() { throw new Error('SecurityError'); },
    removeItem() { throw new Error('SecurityError'); },
  };
  Object.defineProperty(globalThis, 'sessionStorage', { configurable: true, writable: true, value: brokenStorage });

  const ws = sampleWorkspace();
  globalThis.fetch = async (url) => {
    if (String(url).startsWith('/api/builds/')) return Response.json(structuredClone(sampleBuildDetail));
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });

  const editBtn = [...document.querySelectorAll('button')].find(btn => btn.textContent === '编辑任务信息');
  await act(async () => { editBtn.click(); });
  const titleLabel = [...document.querySelectorAll('label')].find(node => node.querySelector('span')?.textContent === '作品标题');
  const titleInput = titleLabel.querySelector('input');
  await act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(titleInput, '无痕模式输入');
    titleInput.dispatchEvent(new window.Event('input', { bubbles: true }));
  });
  assert.equal(titleInput.value, '无痕模式输入');
  assert.equal(document.querySelector('[aria-label="未保存草稿恢复提示"]'), null);
});

test('page reader uploads PNG original image and switches immediately to original layer', async () => {
  const ws = sampleWorkspace();
  ws.deck.pages[0].image = null;
  const calls = [];
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url: String(url), method: options.method || 'GET', headers: options.headers });
    if (options.method === 'POST' && String(url) === '/api/pages/p1/image') {
      ws.version += 1;
      ws.deck.pages[0].image = { file: 'uploaded1234.png', basis: 'b2' };
      return Response.json({
        version: ws.version,
        page_id: 'p1',
        image: ws.deck.pages[0].image,
        image_url: '/api/files/uploaded1234',
      });
    }
    if (String(url).startsWith('/api/builds/')) return Response.json(structuredClone(sampleBuildDetail));
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });

  // Open page p1 in PageReaderView.
  const openP1 = [...document.querySelectorAll('button')].find(btn => btn.textContent.includes('第一页结论'));
  assert.ok(openP1);
  await act(async () => { openP1.click(); });

  const uploadButton = [...document.querySelectorAll('button')].find(btn => btn.textContent.includes('上传原图'));
  assert.ok(uploadButton);
  assert.equal(uploadButton.disabled, false);
  const fileInput = document.querySelector('input[type="file"][aria-label="上传原图"]');
  assert.ok(fileInput);
  assert.ok(fileInput.classList.contains('sr-only'));
  const fakePng = new window.File([new Uint8Array([137, 80, 78, 71])], 'design.png', { type: 'image/png' });
  Object.defineProperty(fileInput, 'files', { configurable: true, value: [fakePng] });
  await act(async () => {
    fileInput.dispatchEvent(new window.Event('change', { bubbles: true }));
  });

  const post = calls.find(call => call.method === 'POST' && call.url === '/api/pages/p1/image');
  assert.ok(post);
  assert.equal(post.headers['Content-Type'], 'image/png');
  const img = document.querySelector('.s4-artwork img');
  assert.ok(img);
  assert.equal(img.getAttribute('src'), '/api/files/uploaded1234');

  // File with empty browser MIME type falls back to filename extension (.jpg -> image/jpeg).
  const fakeJpg = new window.File([new Uint8Array([255, 216, 255])], 'slide-photo.JPG', { type: '' });
  Object.defineProperty(fileInput, 'files', { configurable: true, value: [fakeJpg] });
  await act(async () => {
    fileInput.dispatchEvent(new window.Event('change', { bubbles: true }));
  });
  const jpgPost = calls.filter(call => call.method === 'POST' && call.url === '/api/pages/p1/image').at(-1);
  assert.equal(jpgPost.headers['Content-Type'], 'image/jpeg');
});

test('switching workspaces preserves A drafts and discards A late build state at every version ordering', async () => {
  for (const version of [1, 5, 9]) {
    let context;
    function Probe() { context = useDeckMaster(); return null; }
    let ws = sampleWorkspace(`a-${version}`);
    let finishBuild;
    globalThis.fetch = async (url, options = {}) => {
      if (url === '/api/build') {
        assert.equal(options.headers['X-Deck-Workspace'], `a-${version}`);
        return new Promise(resolve => { finishBuild = resolve; });
      }
      return Response.json(structuredClone(ws));
    };
    root = createRoot(document.getElementById('root'));
    await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(Probe))); });
    await act(async () => { context.editPage('p1'); });
    await act(async () => { context.updateDraft({ ...context.drafts.p1.page, notes: 'A 未保存的讲稿' }); });
    let pending;
    await act(async () => { pending = context.build(); });
    ws = sampleWorkspace(`b-${version}`);
    ws.version = version;
    await act(async () => { await context.refresh(); });
    assert.equal(context.workspace.workspace_id, `b-${version}`);
    assert.deepEqual(context.drafts, {});
    assert.equal(context.currentPage, null);
    assert.equal(context.comparison, null);
    assert.equal(context.downloadSnapshot, null);
    assert.match(sessionStorage.getItem(`deck-master-drafts:a-${version}`), /A 未保存的讲稿/);
    assert.equal(sessionStorage.getItem(`deck-master-drafts:b-${version}`), null);
    await act(async () => { finishBuild(Response.json({ id: 99 })); await pending; });
    assert.equal(context.downloadSnapshot, null);
    assert.equal(context.toast, null);
    await act(async () => { root.unmount(); });
    root = null;
  }
});

test('reopening a clean page reads Host edits while a dirty draft survives refresh', async () => {
  let context;
  function Probe() { context = useDeckMaster(); return null; }
  const ws = sampleWorkspace();
  globalThis.fetch = async () => Response.json(structuredClone(ws));
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(Probe))); });
  await act(async () => { context.editPage('p1'); context.closeDrawer(); });
  ws.version++;
  ws.deck.pages[0].notes = 'Host 新讲稿';
  await act(async () => { await context.refresh(); });
  await act(async () => { context.editPage('p1'); });
  assert.equal(context.drafts.p1.page.notes, 'Host 新讲稿');
  await act(async () => { context.updateDraft({ ...context.drafts.p1.page, notes: '作者草稿' }); });
  ws.version++;
  ws.deck.pages[0].notes = 'Host 再改稿';
  await act(async () => { await context.refresh(); });
  await act(async () => { context.editPage('p1'); });
  assert.equal(context.drafts.p1.page.notes, '作者草稿');
});

test('loaded history and run pages survive polling and older runs refresh before comparison', async () => {
  let context;
  function Probe() { context = useDeckMaster(); return null; }
  const ws = sampleWorkspace();
  ws.history_has_more = true;
  ws.runs_has_more = true;
  ws.runs = [{ id: 20, kind: 'image', status: 'done', pages: [] }];
  const older = { id: 1, kind: 'image', status: 'cancelled', pages: [{ page_id: 'p1', result_file: 'old.png' }] };
  const requests = [];
  globalThis.fetch = async url => {
    requests.push(url);
    if (url === '/api/versions?before=5') return Response.json({ items: [{ id: 1, summary: '最初版本' }], next_before: null, workspace_id: ws.workspace_id });
    if (url === '/api/runs?before=20') return Response.json({ items: [older], next_before: null, workspace_id: ws.workspace_id });
    if (url === '/api/runs/1') return Response.json({ ...older, pages: [{ page_id: 'p1', result_file: 'late.png' }] });
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(Probe))); });
  await act(async () => { await context.loadMoreHistory(); await context.loadMoreRuns(); });
  await act(async () => { await context.refresh(); });
  assert.deepEqual(context.workspace.history.map(row => row.id), [5, 1]);
  assert.deepEqual(context.workspace.runs.map(row => row.id), [20, 1]);
  assert.equal(context.workspace.history_has_more, false);
  assert.equal(context.workspace.runs_has_more, false);
  await act(async () => { await context.compareCandidate(older, older.pages[0]); });
  assert.equal(context.comparison.candidateFile, 'late.png');
  assert.ok(requests.includes('/api/runs/1'));
});

test('a content-review-only poll refreshes build detail but preserves the downloaded snapshot', async () => {
  let context;
  function Probe() { context = useDeckMaster(); return null; }
  const ws = sampleWorkspace();
  let etag = 'one';
  let count = 0;
  let detail = structuredClone(sampleBuildDetail);
  globalThis.fetch = async url => {
    if (url === '/api/build') return Response.json({ id: 12, content_review: { status: 'unreviewed' } });
    if (url === '/api/builds/12') { count++; return Response.json(detail); }
    return Response.json(ws, { headers: { ETag: etag } });
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(Probe))); });
  await act(async () => { context.setScene('delivery'); });
  await act(async () => { await context.build(); });
  const frozen = context.downloadSnapshot;
  const before = count;
  etag = 'two';
  detail = { ...detail, content_review: { status: 'reviewed', methods: ['human'] } };
  await act(async () => { await context.refresh(); });
  assert.equal(context.buildResult.content_review.status, 'reviewed');
  assert.equal(count, before + 1);
  assert.equal(context.downloadSnapshot, frozen);
  assert.equal(frozen.status.content_review.status, 'unreviewed');
});

test('loaded history and tasks remain complete when new records move the recent window', async () => {
  let context;
  function Probe() { context = useDeckMaster(); return null; }
  const ws = sampleWorkspace();
  const records = (newest, count) => Array.from({ length: count }, (_, index) => ({ id: newest - index }));
  const runs = newest => records(newest, 20).map(row => ({ ...row, kind: 'image', status: 'done', pages: [] }));
  ws.version = 51;
  ws.history = records(51, 50);
  ws.history_total = 51;
  ws.history_has_more = true;
  ws.runs = runs(21);
  ws.runs_total = 21;
  ws.runs_has_more = true;
  globalThis.fetch = async url => {
    if (url === '/api/versions?before=2') return Response.json({ items: [{ id: 1 }], next_before: null, workspace_id: ws.workspace_id });
    if (url === '/api/runs?before=2') return Response.json({ items: [{ id: 1, kind: 'image', status: 'done', pages: [] }], next_before: null, workspace_id: ws.workspace_id });
    if (url === '/api/versions?before=55') return Response.json({ items: records(54, 50), next_before: 5, workspace_id: ws.workspace_id });
    if (url === '/api/runs?before=25') return Response.json({ items: [{ id: 24, kind: 'image', status: 'done', pages: [] }], next_before: 24, workspace_id: ws.workspace_id });
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(Probe))); });
  await act(async () => { await context.loadMoreHistory(); await context.loadMoreRuns(); });
  for (const added of [1, 2]) {
    ws.version = 51 + added;
    ws.history = records(ws.version, 50);
    ws.history_total = ws.version;
    ws.runs = runs(21 + added);
    ws.runs_total = 21 + added;
    await act(async () => { await context.refresh(); });
    assert.deepEqual(context.workspace.history.map(row => row.id), records(ws.version, ws.version).map(row => row.id));
    assert.deepEqual(context.workspace.runs.map(row => row.id), records(21 + added, 21 + added).map(row => row.id));
    assert.equal(context.workspace.history_has_more, false);
    assert.equal(context.workspace.runs_has_more, false);
  }
  // If more than a page arrives between polls, the unseen gap remains loadable.
  ws.version = 104;
  ws.history = records(104, 50);
  ws.history_total = 104;
  ws.runs = runs(44);
  ws.runs_total = 44;
  await act(async () => { await context.refresh(); });
  assert.equal(context.workspace.history_has_more, true);
  assert.equal(context.workspace.runs_has_more, true);
  await act(async () => { await context.loadMoreHistory(); await context.loadMoreRuns(); });
  assert.deepEqual(context.workspace.history.map(row => row.id), records(104, 104).map(row => row.id));
  assert.deepEqual(context.workspace.runs.map(row => row.id), records(44, 44).map(row => row.id));
  assert.equal(context.workspace.history_has_more, false);
  assert.equal(context.workspace.runs_has_more, false);
});

test('an old open task remains visible with its final state after leaving the recent window', async () => {
  let context;
  function Probe() { context = useDeckMaster(); return null; }
  const ws = sampleWorkspace();
  const recent = Array.from({ length: 20 }, (_, index) => ({ id: 21 - index, kind: 'image', status: 'done', pages: [] }));
  const open = { id: 1, kind: 'image', status: 'open', pages: [{ page_id: 'p1', status: 'started' }] };
  const finished = { ...open, status: 'done', pages: [{ page_id: 'p1', status: 'done', result_file: 'finished.png' }] };
  ws.runs = [...recent, open];
  ws.runs_has_more = false;
  const requests = [];
  globalThis.fetch = async (url, options = {}) => {
    requests.push(url);
    if (url === '/api/runs/1') {
      assert.equal(options.headers['X-Deck-Workspace'], ws.workspace_id);
      return Response.json(finished);
    }
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(Probe))); });
  ws.runs = recent;
  ws.runs_has_more = true;
  await act(async () => { await context.refresh(); });
  assert.deepEqual(context.workspace.runs.at(-1), finished);
  assert.equal(context.workspace.runs.length, 21);
  assert.equal(requests.filter(url => url === '/api/runs/1').length, 1);
  await act(async () => { await context.refresh(); });
  assert.deepEqual(context.workspace.runs.at(-1), finished);
  assert.equal(requests.filter(url => url === '/api/runs/1').length, 1);
});

test('delivery view groups repeated shared_layout warnings into one item and collapses long page lists', async () => {
  const ws = sampleWorkspace();
  ws.deck.pages = Array.from({ length: 9 }, (_, index) => ({
    id: `p${index + 1}`,
    purpose: `说明 ${index + 1}`,
    layout: '单栏',
    notes: '',
    todo: [],
    refs: [],
    kind: 'explanation',
    argument: null,
    content: { title: `第 ${index + 1} 页`, subtitle: '', body_blocks: [], labels: [], callouts: [], footnotes: [] },
    image: null,
    svg: null,
    native: { file: `n${index + 1}.native.json`, basis: `svg-v3:${index + 1}` },
    preview: `n${index + 1}.png`,
  }));
  const sharedMessage = '共有 9 页共用同一题头（标题框与第一条 shape 相同）。如原图本就使用统一页眉网格可忽略；否则请按原图逐页测量，不要套同一题头。此提示不阻止交回或采用。';
  const groupedBuild = {
    ...sampleBuildDetail,
    warnings: [
      { level: 'warning', code: 'stale_image', page_id: 'p1' },
      ...ws.deck.pages.map(page => ({
        level: 'warning',
        code: 'shared_layout',
        page_id: page.id,
        message: sharedMessage,
      })),
    ],
  };
  globalThis.fetch = async (url) => {
    if (String(url).startsWith('/api/builds/')) return Response.json(structuredClone(groupedBuild));
    return Response.json(structuredClone(ws));
  };
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });
  await act(async () => { document.querySelector('#nav-delivery').click(); });

  const warningPanel = document.querySelector('[aria-label="交付警告"]');
  assert.ok(warningPanel);
  const items = warningPanel.querySelectorAll('ul > li');
  // 1 stale_image + 1 grouped shared_layout (instead of 9 duplicate lines)
  assert.equal(items.length, 2);
  const more = warningPanel.querySelector('details.warning-pages-more');
  assert.ok(more);
  assert.ok(more.querySelector('summary').textContent.includes('展开其余 3 页'));
});


test('shared layout grouping preserves explicit identities and independent legacy page lists', () => {
  const message = '共有 3 页共用同一题头';
  const warnings = [1, 4, 2, 5, 3, 6].map(id => ({
    code: 'shared_layout', group: id <= 3 ? 1 : 2, page_id: `p${id}`, message,
  }));
  assert.deepEqual(groupDeliveryWarnings(warnings).map(item => item.pages), [['p1', 'p2', 'p3'], ['p4', 'p5', 'p6']]);
  const legacy = [
    { code: 'shared_layout', pages: ['p1', 'p2', 'p3'], message },
    { code: 'shared_layout', pages: ['p4', 'p5', 'p6'], message },
  ];
  assert.deepEqual(groupDeliveryWarnings(legacy), legacy);
  assert.deepEqual(groupDeliveryWarnings([
    { code: 'shared_layout', group: 'first', page_id: 'p1', message },
    { code: 'shared_layout', group: 'first', page_id: 'p2', message },
    { code: 'shared_layout', page_id: 'p3', message },
  ]).map(item => item.pages), [['p1', 'p2'], ['p3']]);
});

test('delivery view keeps two three-page header groups separate even with identical warning messages', async () => {
  const ws = sampleWorkspace();
  const template = ws.deck.pages[0];
  ws.deck.pages = Array.from({ length: 6 }, (_, index) => ({
    ...structuredClone(template), id: `p${index + 1}`,
  }));
  const warnings = [1, 4, 2, 5, 3, 6].map(id => ({
    level: 'warning', code: 'shared_layout', group: id <= 3 ? 1 : 2,
    page_id: `p${id}`, message: '共有 3 页共用同一题头（标题框与第一条 shape 相同）。',
  }));
  assert.deepEqual(groupDeliveryWarnings(warnings).map(item => item.pages), [['p1', 'p2', 'p3'], ['p4', 'p5', 'p6']]);
  globalThis.fetch = async (url) => String(url).startsWith('/api/builds/')
    ? Response.json({ ...structuredClone(sampleBuildDetail), warnings })
    : Response.json(structuredClone(ws));
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(App))); });
  await act(async () => { document.querySelector('#nav-delivery').click(); });
  const items = [...document.querySelectorAll('[aria-label="交付警告"] ul > li')];
  assert.equal(items.length, 2);
  assert.deepEqual(items.map(item => [...item.querySelectorAll('button')].map(button => button.textContent)), [
    ['查看第 01 页', '查看第 02 页', '查看第 03 页'],
    ['查看第 04 页', '查看第 05 页', '查看第 06 页'],
  ]);
});

test('delivery warnings locate same-named icon fallbacks by build source_order/pptx_slide, handle legacy counts, and separate default build from downloaded snapshot', async () => {
  const originalCreateObjectURL = globalThis.URL.createObjectURL;
  const originalRevokeObjectURL = globalThis.URL.revokeObjectURL;
  const originalAnchorClick = window.HTMLAnchorElement.prototype.click;
  globalThis.URL.createObjectURL = () => 'blob:mock-pptx';
  globalThis.URL.revokeObjectURL = () => {};
  window.HTMLAnchorElement.prototype.click = () => {};

  try {
    // Unit-level checks for top-only, nested-only, empty, and legacy warning shapes.
    assert.deepEqual(collectBuildWarnings(null), []);
    assert.deepEqual(collectBuildWarnings({ warnings: [], findings: { warnings: [] } }), []);
    assert.equal(collectBuildWarnings({ warnings: [{ code: 'stale_image', page_id: 'p1' }] }).length, 1);
    assert.equal(collectBuildWarnings({ findings: { warnings: [{ code: 'svg_png_fallback', page_id: 'p1', part: 'native_4', detail: '缺工具' }] } }).length, 1);

    const legacyGrouped = groupDeliveryWarnings([
      { level: 'warning', code: 'svg_png_fallback', part: 'native_4', detail: '缺少 rsvg-convert，这张 SVG 的备用图保留透明占位。装好后重新构建。' },
      { level: 'warning', code: 'svg_png_fallback', part: 'native_4', detail: '缺少 rsvg-convert，这张 SVG 的备用图保留透明占位。装好后重新构建。' },
    ], { buildId: 7 });
    assert.equal(legacyGrouped.length, 1);
    assert.equal(legacyGrouped[0].count, 2);
    assert.equal(legacyGrouped[0].part, 'native_4');
    assert.deepEqual(legacyGrouped[0].pages, []);

    const distinctPages = groupDeliveryWarnings([
      { level: 'warning', code: 'svg_png_fallback', page_id: 'p1', part: 'native_4', detail: '缺工具' },
      { level: 'warning', code: 'svg_png_fallback', page_id: 'p3', part: 'native_4', detail: '缺工具' },
    ], { buildId: 10 });
    assert.equal(distinctPages.length, 2);
    assert.deepEqual(distinctPages.map(w => w.page_id), ['p1', 'p3']);

    // Build A (id 10): p2 was missing from build, so p1 -> source 1 / slide 1, p3 -> source 3 / slide 2.
    // Later, deck is reordered to [p3, p1, p2] to verify jump target and non-guessed slide numbers.
    const ws = sampleWorkspace();
    const p3 = {
      ...structuredClone(ws.deck.pages[0]),
      id: 'p3',
      content: { title: '第三页结论', subtitle: '', body_blocks: [{ type: 'paragraph', id: 'a3', text: '三' }], labels: [], footnotes: [], callouts: [] },
    };
    ws.deck.pages = [p3, ws.deck.pages[0], ws.deck.pages[1]];
    ws.default_build = { id: 10, version_id: 4, input_changed: false, warning: '', build_missing_pages: ['p2'] };

    const buildA = {
      id: 10,
      version_id: 4,
      created_at: '2026-12-20T00:00:00Z',
      pptx_url: '/api/files/build-a',
      current_version: 5,
      input_changed: false,
      readback_available: true,
      readback_matches_current: true,
      pages: [
        { page_id: 'p1', title: '第一页结论', source_order: 1, pptx_slide: 1 },
        { page_id: 'p3', title: '第三页结论', source_order: 3, pptx_slide: 2 },
      ],
      findings: {
        status: 'pass',
        findings: [],
        warnings: [
          { level: 'warning', code: 'svg_png_fallback', page_id: 'p1', part: 'native_4', detail: '缺少 rsvg-convert，这张 SVG 的备用图保留透明占位。装好后重新构建。' },
          { level: 'warning', code: 'svg_png_fallback', page_id: 'p3', part: 'native_4', detail: '这张 SVG 的备用图没能渲染，已保留透明占位。' },
          { level: 'warning', code: 'svg_png_fallback', part: 'native_9', detail: '这张 SVG 的备用图没能渲染，已保留透明占位。' },
          { level: 'warning', code: 'svg_png_fallback', part: 'native_9', detail: '这张 SVG 的备用图没能渲染，已保留透明占位。' },
        ],
      },
      warnings: [
        { level: 'warning', code: 'shared_layout', group: 1, page_id: 'p1', message: '共有 2 页共用同一题头' },
        { level: 'warning', code: 'shared_layout', group: 1, page_id: 'p3', message: '共有 2 页共用同一题头' },
      ],
      content_review: { status: 'reviewed', methods: ['self_check'], version_id: 4, unreviewed_pages: [] },
      current_content_review: { status: 'reviewed', methods: ['self_check'], version_id: 4, unreviewed_pages: [] },
    };

    const buildB = {
      ...structuredClone(buildA),
      id: 11,
      version_id: 6,
      pptx_url: '/api/files/build-b',
      current_version: 6,
      findings: { status: 'pass', findings: [], warnings: [] },
      warnings: [],
    };

    let activeBuild = buildA;
    let etag = 'etag-a';
    let context;
    function Probe() { context = useDeckMaster(); return null; }

    globalThis.fetch = async (url) => {
      const target = String(url);
      if (target === '/api/builds/10') return Response.json(structuredClone(buildA));
      if (target === '/api/builds/11') return Response.json(structuredClone(buildB));
      if (target === '/api/export/pptx') return Response.json({ url: activeBuild.pptx_url, status: structuredClone(activeBuild) });
      if (target.startsWith('/api/files/')) return new Response(new Uint8Array([80, 75, 3, 4]));
      return Response.json(structuredClone(ws), { headers: { ETag: etag } });
    };

    root = createRoot(document.getElementById('root'));
    await act(async () => {
      root.render(createElement(DeckMasterProvider, null, createElement(Probe), createElement(App)));
    });
    await act(async () => { document.querySelector('#nav-delivery').click(); });

    const defaultPanel = document.querySelector('[aria-label="交付警告"]');
    assert.ok(defaultPanel);
    const defaultItems = [...defaultPanel.querySelectorAll('ul > li')];
    // 1 grouped shared_layout + p1 native_4 + p3 native_4 + 1 merged legacy native_9 (count 2) = 4 items
    assert.equal(defaultItems.length, 4);
    assert.ok(defaultPanel.textContent.includes('构建时原稿第 1 页（成品第 1 页）'));
    assert.ok(defaultPanel.textContent.includes('构建时原稿第 3 页（成品第 2 页）'));
    assert.ok(defaultPanel.textContent.includes('缺少 rsvg-convert'));
    assert.ok(defaultPanel.textContent.includes('请检查 rsvg-convert 与图标文件后重新构建'));
    assert.ok(defaultPanel.textContent.includes('历史构建未记录来源页，无法定位页码'));
    assert.ok(defaultPanel.textContent.includes('对象 native_9'));
    assert.ok(defaultPanel.textContent.includes('出现 2 次'));

    // Legacy item without page_id must have no jump button (never guesses page number).
    const legacyLi = defaultItems.find(li => li.textContent.includes('对象 native_9'));
    assert.equal(legacyLi.querySelectorAll('button').length, 0);

    // Clicking p3's warning jump button lands on p3 (currently index 01 in reordered deck), not p1!
    const p3Li = defaultItems.find(li => li.textContent.includes('构建时原稿第 3 页（成品第 2 页）'));
    const p3Jump = p3Li.querySelector('button');
    assert.equal(p3Jump.textContent, '查看第 01 页');
    await act(async () => { p3Jump.click(); });
    assert.ok(document.querySelector('h1').textContent.includes('第三页结论'));

    // Return to DeliveryView and download A (Session A downloads build A).
    await act(async () => { document.querySelector('#nav-delivery').click(); });
    const downloadBtn = [...document.querySelectorAll('button')].find(btn => btn.textContent === '下载 PPTX');
    await act(async () => { downloadBtn.click(); });
    assert.ok(document.querySelector('[aria-label="最近构建或下载的交付警告"]'));
    assert.ok(document.querySelector('[aria-label="最近构建或下载的交付警告"]').textContent.includes('构建时原稿第 3 页（成品第 2 页）'));

    // Session B restores rsvg-convert, edits speaker notes, and builds B (id 11, no warnings).
    ws.version = 6;
    ws.default_build = { id: 11, version_id: 6, input_changed: false, warning: '', build_missing_pages: ['p2'] };
    activeBuild = buildB;
    etag = 'etag-b';
    await act(async () => { await context.refresh(); });

    // Default build now refreshes to clean build B (no default warning panel), while downloaded snapshot stays A!
    assert.equal(document.querySelector('[aria-label="交付警告"]'), null);
    const frozenSnapshot = document.querySelector('[aria-label="最近构建或下载的交付警告"]');
    assert.ok(frozenSnapshot);
    assert.ok(frozenSnapshot.textContent.includes('最近下载快照 #10 的交付警告'));
    assert.ok(frozenSnapshot.textContent.includes('对象 native_4'));

    // Restore to older draft matching A's inputs -> default build flips back to A (id 10).
    ws.version = 7;
    ws.default_build = { id: 10, version_id: 4, input_changed: false, warning: '', build_missing_pages: ['p2'] };
    activeBuild = buildA;
    etag = 'etag-a-restored';
    await act(async () => { await context.refresh(); });

    const restoredDefault = document.querySelector('[aria-label="交付警告"]');
    assert.ok(restoredDefault);
    assert.equal(restoredDefault.querySelectorAll('ul > li').length, 4);
    assert.equal([...restoredDefault.querySelectorAll('ul > li')].filter(li => li.textContent.includes('共用同一题头')).length, 1);

    // Active re-download replaces recent snapshot with current matching build (shared_layout still folded once).
    const redownloadBtn = [...document.querySelectorAll('button')].find(btn => btn.textContent === '下载 PPTX');
    await act(async () => { redownloadBtn.click(); });
    const updatedSnapshot = document.querySelector('[aria-label="最近构建或下载的交付警告"]');
    assert.ok(updatedSnapshot);
    assert.equal([...updatedSnapshot.querySelectorAll('ul > li')].filter(li => li.textContent.includes('共用同一题头')).length, 1);
  } finally {
    globalThis.URL.createObjectURL = originalCreateObjectURL;
    globalThis.URL.revokeObjectURL = originalRevokeObjectURL;
    window.HTMLAnchorElement.prototype.click = originalAnchorClick;
  }
});
