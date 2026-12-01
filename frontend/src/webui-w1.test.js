import { test, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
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
const { formatTimestamp } = await import('./api.js');
const { DeckMasterProvider, useDeckMaster } = await import('./context/DeckMasterContext.jsx');
const { default: App } = await import('./App.jsx');

const originalFetch = globalThis.fetch;
let root;
let state;

function sampleWorkspace(overrides = {}) {
  return {
    workspace_id: 'ws-w1-audit',
    version: 5,
    deck: {
      brief: {
        title: '冷链调度首提方案',
        audience: '运营总监',
        task_type: '首提',
        goal: '确认试点范围',
        decision: '批准华东 3 仓试点预算',
        concerns: ['切换不影响现网'],
        constraints: ['复用现有硬件'],
        page_limit: 10,
        narrator: { role: '架构师', tone: '务实' },
      },
      framing: {
        thesis: '旁路试点验证后再扩面',
        storyline: ['现状瓶颈', '旁路架构'],
        pillars: [{ title: '业务切入', points: ['聚焦 3 仓'] }],
        facts: ['占旺季履约 42%'],
        assumptions: [],
        questions: [],
      },
      materials: [],
      style: { canvas: { width_px: 1280, height_px: 720, slide_width_in: 13.333, slide_height_in: 7.5 }, palette: ['#164267'], fonts: ['Noto Sans CJK SC'], assets: [] },
      pages: [
        {
          id: 'p1',
          kind: 'judgment',
          purpose: '说明零停机试点可行性',
          layout: '左瓶颈右闭环',
          argument: {
            reasons: ['旁路订阅无侵入'],
            evidence: [
              { text: '华东 3 仓占 42%', ref: '运营月报 §1.2' },
              { text: '宁波仓峰值待补', gap: '补 Q3 峰值单量' },
            ],
            reasoning: '覆盖主量同时隔离风险',
            rebuttal: '不含跨区拼车',
          },
          content: {
            title: '华东 3 仓 6 周闭环且零停机',
            subtitle: '异步旁路接入 WMS',
            body_blocks: [{ type: 'paragraph', id: 'b1', text: '仅订阅订单事件。' }],
            labels: [], callouts: [], footnotes: [],
          },
          notes: '先给结论',
          todo: ['核对接口负责人'],
          refs: ['运营月报 §1.2'],
          image: { file: 'orig-p1.png', basis: 'img-v2:1' },
          svg: null,
          native: null,
          preview: null,
        },
        {
          id: 'p2',
          kind: 'explanation',
          purpose: '讲清系统边界',
          layout: '三层泳道图',
          argument: null,
          content: { title: '旁路衔接 WMS 与温控', subtitle: '', body_blocks: [], labels: [], callouts: [], footnotes: [] },
          notes: '强调 30 秒回退',
          todo: [],
          refs: [],
          image: null,
          svg: null,
          native: null,
          preview: null,
        },
      ],
    },
    artifact_status: {
      build_mode: 'empty',
      page_modes: {},
      missing_pages: ['p1', 'p2'],
      stale_pages: [],
      stale_images: [],
      incomplete_basis_pages: [],
    },
    default_build: null,
    runs: [],
    runs_total: 0,
    runs_has_more: false,
    history: [{ id: 5, created_at: '2026-12-01T10:47:04.680Z', summary: '保存正文' }],
    history_total: 1,
    history_has_more: false,
    reviews: [{ id: 1, method: 'human', version_id: 5, page_id: 'p1', text: '核对宁波仓口径' }],
    open_reviews_total: 1,
    content_review: { status: 'unreviewed', methods: [], version_id: null, unreviewed_pages: ['p1', 'p2'] },
    ...overrides,
  };
}

function Harness() {
  state = useDeckMaster();
  return createElement(App);
}

async function mount(ws = sampleWorkspace()) {
  globalThis.fetch = async () => Response.json(structuredClone(ws));
  root = createRoot(document.getElementById('root'));
  await act(async () => { root.render(createElement(DeckMasterProvider, null, createElement(Harness))); });
}

afterEach(async () => {
  if (root) {
    await act(async () => { root.unmount(); });
    root = null;
  }
  globalThis.fetch = originalFetch;
  sessionStorage.clear();
  document.body.innerHTML = '<div id="root"></div>';
});

test('formatTimestamp formats valid ISO strings locally and preserves invalid values', () => {
  const formatted = formatTimestamp('2026-12-01T10:47:04.680Z');
  assert.match(formatted, /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);
  assert.equal(formatTimestamp('not-a-date'), 'not-a-date');
  assert.equal(formatTimestamp(''), '');
});

test('overview prioritizes page matrix above brief/framing, uses continue CTA as primary, shows kind badges, and uses 2.0 editable labels', async () => {
  await mount();
  const matrix = document.querySelector('.matrix-container');
  const briefPanel = document.querySelector('section[aria-label="任务信息"]');
  assert.ok(matrix && briefPanel);
  assert.ok(matrix.compareDocumentPosition(briefPanel) & Node.DOCUMENT_POSITION_FOLLOWING);
  assert.ok(matrix.textContent.includes('判断页'));
  assert.ok(matrix.textContent.includes('可编辑页'));
  assert.equal(matrix.textContent.includes('SVG'), false);
  const addBtn = [...document.querySelectorAll('.view-head button')].find(btn => btn.textContent === '新增页面');
  const continueBtn = [...document.querySelectorAll('.view-head button')].find(btn => btn.textContent === '继续制作');
  assert.equal(addBtn.classList.contains('primary'), false);
  assert.equal(continueBtn.classList.contains('primary'), true);
  await act(async () => { continueBtn.click(); });
  assert.equal(state.scene, 'page');
  assert.equal(state.currentPage, 'p1');
});

test('page reader supports prev/next navigation, read-only argument summary, and semantic tablist', async () => {
  await mount();
  await act(async () => { state.openPage('p1'); });
  const pager = document.querySelector('.reader-pager');
  assert.ok(pager);
  const prevBtn = [...pager.querySelectorAll('button')].find(btn => btn.textContent === '上一页');
  const nextBtn = [...pager.querySelectorAll('button')].find(btn => btn.textContent === '下一页');
  assert.equal(prevBtn.disabled, true);
  assert.equal(nextBtn.disabled, false);

  const argCard = document.querySelector('details[aria-label="页型、版式与论证结构"]');
  assert.ok(argCard);
  assert.ok(argCard.textContent.includes('判断页'));
  assert.ok(argCard.textContent.includes('左瓶颈右闭环'));
  assert.ok(argCard.textContent.includes('旁路订阅无侵入'));
  assert.ok(argCard.textContent.includes('运营月报 §1.2'));
  assert.ok(argCard.textContent.includes('补 Q3 峰值单量'));

  const tablist = document.querySelector('[role="tablist"][aria-label="单页查看层"]');
  assert.ok(tablist);
  assert.ok(tablist.textContent.includes('可编辑页预览'));

  await act(async () => { nextBtn.click(); });
  assert.equal(state.currentPage, 'p2');
  const updatedNext = [...document.querySelector('.reader-pager').querySelectorAll('button')].find(btn => btn.textContent === '下一页');
  assert.equal(updatedNext.disabled, true);
});

test('editor drawer section tabs filter views cleanly while preserving unsaved input across switches', async () => {
  await mount();
  await act(async () => { state.openPage('p1'); state.editPage('p1'); });
  const tabs = document.querySelector('[role="tablist"][aria-label="编辑分区筛选"]');
  assert.ok(tabs);

  const clickTab = async label => {
    const btn = [...tabs.querySelectorAll('button')].find(item => item.textContent === label);
    assert.ok(btn, `missing tab ${label}`);
    await act(async () => { btn.click(); });
  };

  await clickTab('讲稿与属性');
  assert.equal(document.querySelector('input[value="华东 3 仓 6 周闭环且零停机"]'), null);
  const notesField = [...document.querySelectorAll('label')].find(node => node.querySelector('span')?.textContent === '讲稿')?.querySelector('textarea');
  assert.ok(notesField);
  await act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set.call(notesField, '修改后的讲稿');
    notesField.dispatchEvent(new window.Event('input', { bubbles: true }));
  });

  await clickTab('页型与论证');
  assert.ok(document.querySelector('section[aria-label="页型与论证结构"]'));
  assert.equal([...document.querySelectorAll('label')].find(node => node.querySelector('span')?.textContent === '讲稿'), undefined);

  await clickTab('讲稿与属性');
  const restoredNotes = [...document.querySelectorAll('label')].find(node => node.querySelector('span')?.textContent === '讲稿')?.querySelector('textarea');
  assert.equal(restoredNotes.value, '修改后的讲稿');
});

test('content cards surface status badges with danger-styled remove button, and delivery disables PPTX download without build', async () => {
  await mount();
  await act(async () => { state.setScene('content'); });
  const firstCard = document.querySelector('article[aria-label^="第 1 页"]');
  assert.ok(firstCard.textContent.includes('判断页'));
  assert.ok(firstCard.textContent.includes('原图：已采用'));
  assert.ok(firstCard.textContent.includes('1 条待处理意见'));
  const removeBtn = [...firstCard.querySelectorAll('button')].find(btn => btn.textContent === '从当前稿件移除');
  assert.ok(removeBtn.classList.contains('danger'));

  await act(async () => { state.setScene('gallery'); });
  const layerSelect = document.querySelector('select[aria-label="展示产物层"]');
  assert.ok([...layerSelect.options].some(opt => opt.textContent === '可编辑页预览'));

  await act(async () => { state.setScene('delivery'); });
  const pptxBtn = [...document.querySelectorAll('button')].find(btn => btn.textContent === '下载 PPTX');
  assert.equal(pptxBtn.disabled, true);
  assert.ok(document.body.textContent.includes('缺可编辑页'));
  assert.ok(document.body.textContent.includes('尚无可用 PPTX 构建'));
});

test('dark-mode reading styles use adaptive text-secondary rather than fixed light ink-secondary', () => {
  const css = readFileSync(new URL('./styles/app.css', import.meta.url), 'utf8');
  assert.doesNotMatch(css, /\.manuscript-card\s+\.lead-text\s*\{[^}]*--dm-color-ink-secondary/);
  assert.doesNotMatch(css, /\.continuous-item\s+p\s*\{[^}]*--dm-color-ink-secondary/);
});

test('content cards and gallery subtitle follow build_mode terminology across svg, native, and empty decks', async () => {
  // Legacy pure SVG deck preserves SVG terminology for missing, stale, adopted, and gallery subtitle.
  const svgWs = sampleWorkspace({
    artifact_status: {
      build_mode: 'svg',
      page_modes: { p1: 'svg' },
      missing_pages: ['p2'],
      stale_pages: [],
      stale_images: [],
      incomplete_basis_pages: [],
    },
  });
  svgWs.deck.pages[0].svg = { file: 'p1.svg', basis: 'svg-v3:1' };
  await mount(svgWs);
  await act(async () => { state.setScene('content'); });
  const svgP1 = document.querySelector('article[aria-label^="第 1 页"]');
  const svgP2 = document.querySelector('article[aria-label^="第 2 页"]');
  assert.ok(svgP1.textContent.includes('SVG 已采用'));
  assert.ok(svgP2.textContent.includes('SVG：未制作'));
  assert.equal(svgP2.textContent.includes('可编辑页'), false);
  await act(async () => { state.setScene('gallery'); });
  assert.ok(document.querySelector('.view-head p').textContent.includes('SVG 预览'));

  // Empty build_mode never labels an adopted non-native page as SVG.
  await act(async () => { root.unmount(); root = null; });
  const emptyWs = sampleWorkspace({
    artifact_status: {
      build_mode: 'empty',
      page_modes: {},
      missing_pages: ['p2'],
      stale_pages: [],
      stale_images: [],
      incomplete_basis_pages: [],
    },
  });
  emptyWs.deck.pages[0].svg = { file: 'p1.svg', basis: 'svg-v3:1' };
  await mount(emptyWs);
  await act(async () => { state.setScene('content'); });
  const emptyP1 = document.querySelector('article[aria-label^="第 1 页"]');
  const emptyP2 = document.querySelector('article[aria-label^="第 2 页"]');
  assert.ok(emptyP1.textContent.includes('已采用'));
  assert.equal(emptyP1.textContent.includes('SVG'), false);
  assert.ok(emptyP2.textContent.includes('可编辑页：未制作'));

  // Native deck uses native labels across content cards and gallery subtitle.
  await act(async () => { root.unmount(); root = null; });
  const nativeWs = sampleWorkspace({
    artifact_status: {
      build_mode: 'native',
      page_modes: { p1: 'native' },
      missing_pages: ['p2'],
      stale_pages: [],
      stale_images: [],
      incomplete_basis_pages: [],
    },
  });
  nativeWs.deck.pages[0].native = { file: 'p1.native.json', basis: 'svg-v3:1' };
  await mount(nativeWs);
  await act(async () => { state.setScene('content'); });
  assert.ok(document.querySelector('article[aria-label^="第 1 页"]').textContent.includes('原生已采用'));
  assert.ok(document.querySelector('article[aria-label^="第 2 页"]').textContent.includes('原生还原：未制作'));
  await act(async () => { state.setScene('gallery'); });
  assert.ok(document.querySelector('.view-head p').textContent.includes('原生渲染预览'));
});
