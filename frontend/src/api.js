import { PAGE_AUTHOR_FIELDS } from './schema/fields.js';

export class ApiError extends Error {
  constructor(status, data) {
    super(data.error || `请求失败（${status}），请重试`);
    this.status = status;
    this.data = data;
  }
}

async function request(path, options = {}, timeout = 15000, read = response => response.json(), timeoutMessage = '请求本地服务超时，请检查服务状态后重试') {
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (options.signal?.aborted) abort();
  else options.signal?.addEventListener('abort', abort, { once: true });
  const timer = timeout === null ? null : setTimeout(abort, timeout);
  try {
    const response = await fetch(path, { ...options, signal: controller.signal }).catch(error => {
      if (options.signal?.aborted) throw error;
      throw new Error('无法连接本地服务，请检查 deck serve 是否仍在运行后重试');
    });
    if (!response.ok && response.status !== 304) {
      const data = await response.json().catch(() => ({ error: `请求失败（${response.status}），请重试` }));
      throw new ApiError(response.status, data);
    }
    const result = await read(response);
    options.signal?.throwIfAborted();
    return result;
  } catch (error) {
    if (options.signal?.aborted) throw error;
    if (controller.signal.aborted) throw new Error(timeoutMessage);
    throw error;
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener('abort', abort);
  }
}

function scoped(scope = {}, headers = {}) {
  return { signal: scope.signal, headers: { ...headers, ...(scope.workspaceId ? { 'X-Deck-Workspace': scope.workspaceId } : {}) } };
}

const post = (path, scope, timeout, timeoutMessage) => request(path, { method: 'POST', ...scoped(scope) }, timeout, undefined, timeoutMessage);

export const getDeck = (signal) => request('/api/deck', { signal });

export async function pollDeck({ signal, etag } = {}) {
  const headers = etag ? { 'If-None-Match': etag } : undefined;
  return request('/api/deck', { signal, ...(headers ? { headers } : {}) }, 15000, async response => {
    const nextEtag = response.headers?.get?.('ETag') || etag || null;
    if (response.status === 304) {
      return { unchanged: true, etag: nextEtag, data: null };
    }
    return { unchanged: false, etag: nextEtag, data: await response.json() };
  });
}

export function createVisibilityPoller({ poll, intervalMs = 1500, maxBackoffMs = 15000, doc = globalThis.document }) {
  const controller = new AbortController();
  let timer = null;
  let retryDelay = intervalMs;
  let inFlight = false;

  const isHidden = () => doc?.visibilityState === 'hidden'
    || (Boolean(doc) && !('visibilityState' in doc) && Boolean(doc.hidden));

  const clearTimer = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };

  const run = async (force = false) => {
    if (controller.signal.aborted || (!force && isHidden()) || inFlight) return;
    inFlight = true;
    clearTimer();
    let delay = intervalMs;
    try {
      await poll(controller.signal);
      retryDelay = intervalMs;
    } catch {
      delay = retryDelay;
      retryDelay = Math.min(retryDelay * 2, maxBackoffMs);
    } finally {
      inFlight = false;
    }
    if (!controller.signal.aborted && !isHidden()) {
      timer = setTimeout(run, delay);
    }
  };

  const onVisibilityChange = () => {
    if (controller.signal.aborted) return;
    if (isHidden()) {
      clearTimer();
    } else {
      retryDelay = intervalMs;
      run();
    }
  };

  doc?.addEventListener?.('visibilitychange', onVisibilityChange);
  run(true);

  return () => {
    controller.abort();
    clearTimer();
    doc?.removeEventListener?.('visibilitychange', onVisibilityChange);
  };
}
export const putDeck = (base, patch, scope) => request(`/api/deck?base=${base}`, {
  method: 'PUT',
  ...scoped(scope, { 'Content-Type': 'application/json' }),
  body: JSON.stringify(patch),
});
export const cancelRun = (id, scope) => post(`/api/runs/${encodeURIComponent(id)}/cancel`, scope);
export const buildDeck = (signal, scope) => request('/api/build', { method: 'POST', ...scoped({ ...scope, signal: signal || scope?.signal }) }, null);
export const restoreVersion = (version, scope) => post(`/api/restore/${version}`, scope, undefined, '结果未知，请刷新查看当前版本');
export const addReview = (text, pageId, scope) => request('/api/reviews', {
  method: 'POST', ...scoped(scope, { 'Content-Type': 'application/json' }),
  body: JSON.stringify({ text, ...(pageId ? { page_id: pageId } : {}) }),
});
export const resolveReview = (id, scope) => post(`/api/reviews/${id}/resolve`, scope);
export const adoptCandidate = (runId, pageId, file, note, scope) => request(`/api/runs/${runId}/adopt/${encodeURIComponent(pageId)}`, {
  method: 'POST', ...scoped(scope, { 'Content-Type': 'application/json' }),
  body: JSON.stringify({ expected_file: file, ...(note !== undefined ? { note } : {}) }),
}, null);

function inferImageContentType(file) {
  if (file?.type) return file.type;
  const name = (file?.name || '').toLowerCase();
  if (name.endsWith('.png')) return 'image/png';
  if (name.endsWith('.jpg') || name.endsWith('.jpeg')) return 'image/jpeg';
  return 'application/octet-stream';
}

export const uploadPageImage = (pageId, file, scope) => request(`/api/pages/${encodeURIComponent(pageId)}/image`, {
  method: 'POST',
  ...scoped(scope, { 'Content-Type': inferImageContentType(file) }),
  body: file,
}, 30000);

export function comparisonSnapshot(run, result, page, version) {
  const svg = run.kind === 'svg';
  const native = run.kind === 'native';
  return {
    runId: run.id, pageId: page.id, kind: run.kind, title: page.content.title,
    currentFile: page[run.kind]?.file || null, candidateFile: result.result_file,
    // SVG compares compiled previews; native compares the original image against the rendered native PNG.
    currentView: native ? page.image?.file || null : svg ? (page.svg_preview !== undefined ? page.svg_preview : page.preview) || null : page[run.kind]?.file || null,
    candidateView: (svg || native) ? result.result_preview || null : result.result_file,
    version, reason: result.reason, basisChanged: result.basis_changed,
    currentBasis: result.current_basis ?? null,
    adoptedFile: null,
    adoptedWarnings: [],
  };
}

export function fileUrl(reference) {
  if (!reference) return null;
  const sha = reference.split('.')[0];
  return `/api/files/${sha}`;
}

// Resolve whether a page's active editable artifact is native or svg,
// following the backend's per-page build mode before falling back to artifact presence.
export function pageRenderMode(page, status) {
  const explicit = status?.page_modes?.[page?.id];
  if (explicit === 'native' || explicit === 'svg') return explicit;
  if (page?.native && !page?.svg) return 'native';
  if (page?.svg && !page?.native) return 'svg';
  if (page?.native && page?.svg) return status?.build_mode === 'svg' ? 'svg' : 'native';
  return status?.build_mode === 'native' ? 'native' : 'svg';
}

export function isNativePage(page, status) {
  return pageRenderMode(page, status) === 'native';
}

export function safeExportFilename(title, format) {
  const cleaned = String(title || '')
    .replace(/[\\/:*?"<>|\u0000-\u001f]/g, ' ')
    .replace(/\s+/g, ' ')
    .replace(/^[.\s]+|[.\s]+$/g, '')
    .slice(0, 80);
  return `${cleaned || 'deck'}.${format}`;
}

export async function exportDeck(format, title, scope) {
  const result = await request(`/api/export/${format}`, scoped(scope, { Accept: 'application/json' }));
  const blob = format === 'md' ? new Blob([result.text], { type: 'text/markdown;charset=utf-8' })
    : await request(result.url, scoped(scope), 15000, response => response.blob());
  return { blob, filename: safeExportFilename(title, format), status: result.status };
}

// Runs can change without a new deck version. A late poll must not undo a save.
export function mergeWorkspace(current, incoming) {
  if (current?.workspace_id !== incoming.workspace_id) return incoming;
  if (current && incoming.version < current.version) return current;
  return incoming;
}

export function createDraft(page, base) {
  return { base, original: structuredClone(page), page: structuredClone(page), conflict: null };
}

export function createPageId(pages, drafts, randomUUID = () => crypto.randomUUID()) {
  const used = new Set([...pages.map(page => page.id), ...Object.keys(drafts)]);
  let id;
  do { id = `p${randomUUID().slice(0, 8)}`; } while (used.has(id));
  return id;
}

function normalizedAuthorFieldValue(field, value) {
  if (field === 'kind') return value ?? '';
  if (field === 'argument') return value ?? null;
  return value;
}

export function draftPatch(draft) {
  const page = { id: draft.page.id };
  for (const field of Object.keys(PAGE_AUTHOR_FIELDS)) {
    const before = normalizedAuthorFieldValue(field, draft.original[field]);
    const after = normalizedAuthorFieldValue(field, draft.page[field]);
    if (JSON.stringify(before) !== JSON.stringify(after)) {
      page[field] = after;
    }
  }
  return { pages: [page] };
}

export function createContextDraft(value, base) {
  return { base, original: structuredClone(value), value: structuredClone(value), conflict: null, error: '' };
}

export function contextUnitPatch(kind, draft) {
  return JSON.stringify(draft.original) === JSON.stringify(draft.value) ? null : { [kind]: structuredClone(draft.value) };
}

// Keep only keys the author actually changed so concurrent edits to other (including v7) fields are preserved.
export function mergeContextConflictValue(serverValue, draft) {
  const merged = structuredClone(serverValue);
  for (const key of Object.keys(draft.value)) {
    if (JSON.stringify(draft.value[key]) !== JSON.stringify(draft.original[key])) {
      merged[key] = structuredClone(draft.value[key]);
    }
  }
  return merged;
}

export function reorderPages(order, pageId, toIndex) {
  const fromIndex = order.indexOf(pageId);
  if (fromIndex < 0 || !Number.isFinite(toIndex)) return order;
  const target = Math.max(0, Math.min(order.length - 1, Math.trunc(toIndex)));
  if (fromIndex === target) return order;
  const next = [...order];
  next.splice(fromIndex, 1);
  next.splice(target, 0, pageId);
  return next;
}

export function movePageRelative(order, pageId, delta) {
  return reorderPages(order, pageId, order.indexOf(pageId) + delta);
}

export function removePagePatch(order, pageId) {
  return { order: order.filter(id => id !== pageId), pages: [{ id: pageId }] };
}

const findingLabels = {
  notes_page_identity_mismatch: '讲稿对应的页面不一致', speaker_notes_mismatch: '讲稿内容不一致',
  slide_count_mismatch: '幻灯片数量不一致', missing_slide: '缺少幻灯片',
  unreadable_text: '文字不可读', svg_ppt_text_mismatch: 'SVG 与 PPTX 文字不一致',
  missing_visible_atom: '缺少正文文字', shape_outside_slide: '元素超出页面',
  missing_node: '缺少节点', missing_edge: '缺少连线',
  unverifiable_edge_geometry: '无法核对连线位置', reversed_arrow: '箭头方向相反', edge_not_connected: '连线未连接到节点',
  unverifiable_text_mapping: '无法核对文字对应关系', hidden_or_tiny_text: '文字隐藏或过小',
  title_occluded: '标题被不透明矩形完全遮挡',
  unverifiable_table_ownership: '无法核对表格归属', table_cell_ownership_mismatch: '表格单元格归属不一致',
  table_cell_text_mismatch: '表格单元格文字不一致',
  node_atom_ownership_mismatch: '节点与正文归属不一致',
};

export function formatFinding(finding) {
  const parts = [
    `${findingLabels[finding.code] || finding.code}${finding.text ? `：${finding.text}` : ''}${finding.element && finding.element !== finding.table_id ? `（${finding.element}）` : ''}`,
  ];
  if (finding.table_id != null) {
    parts.push(`表格 ${finding.table_id}`);
    if (finding.row_id != null) parts.push(`行 ${finding.row_id}`);
    else if (Number.isInteger(finding.row)) parts.push(`第 ${finding.row + 1} 行`);
    if (finding.column_id != null) parts.push(`列 ${finding.column_id}`);
    else if (Number.isInteger(finding.column)) parts.push(`第 ${finding.column + 1} 列`);
  }
  if ('expected' in finding) parts.push(`期望：${JSON.stringify(finding.expected)}`);
  if ('actual' in finding) parts.push(`实际：${JSON.stringify(finding.actual)}`);
  return parts.join(' · ');
}

export const getVersion = (version, signal, scope) => request(`/api/versions/${encodeURIComponent(version)}`, scoped({ ...scope, signal: signal || scope?.signal }));


export function isPageDraftDirty(draft) {
  return !!draft && Object.keys(draftPatch(draft).pages[0]).some(key => key !== 'id');
}

export function hasUnsavedInputs(drafts, contextDrafts, reviewDrafts, handoffDrafts = {}) {
  return Object.values(drafts).some(isPageDraftDirty)
    || Object.entries(contextDrafts).some(([kind, draft]) => draft && contextUnitPatch(kind, draft) !== null)
    || Object.values(reviewDrafts).some(text => text.trim().length > 0)
    || Object.values(handoffDrafts).some(item => (item?.note || '').trim().length > 0);
}

export const getBuild = (id, signal, scope) => request(`/api/builds/${encodeURIComponent(id)}`, scoped({ ...scope, signal: signal || scope?.signal }));

export const getWorkspacePage = (kind, before, scope) => request(`/api/${kind}?before=${before}`, scoped(scope));
export const getRun = (id, scope) => request(`/api/runs/${id}`, scoped(scope));

export function mergeById(recent = [], older = []) {
  return [...new Map([...older, ...recent].map(item => [item.id, item])).values()].sort((a, b) => b.id - a.id);
}

export function formatTimestamp(value) {
  if (!value || typeof value !== 'string') return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = n => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}
