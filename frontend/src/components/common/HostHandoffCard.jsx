import React, { useEffect, useRef } from 'react';
import { useDeckMaster } from '../../context/DeckMasterContext';

export function selectVisualBasis({ workspace, pageId = null }) {
  const deck = workspace?.deck || {};
  const style = deck.style || {};
  const canvas = style.canvas || null;
  const palette = Array.isArray(style.palette) ? style.palette.filter(Boolean) : [];
  const fonts = Array.isArray(style.fonts) ? style.fonts.filter(Boolean) : [];
  const theme = typeof style.theme === 'string' && style.theme.trim() ? style.theme : null;
  const allAssets = Array.isArray(style.assets) ? style.assets : [];
  const assets = pageId
    ? allAssets.filter(asset => !Array.isArray(asset.pages) || asset.pages.length === 0 || asset.pages.includes(pageId))
    : allAssets;
  const page = pageId ? (deck.pages || []).find(item => item.id === pageId) || null : null;
  const status = workspace?.artifact_status || {};
  const staleImages = Array.isArray(status.stale_images) ? status.stale_images : [];
  const stalePages = Array.isArray(status.stale_pages) ? status.stale_pages : [];
  return {
    canvas,
    palette,
    fonts,
    theme,
    assets,
    hasOriginal: pageId ? Boolean(page?.image?.file) : (deck.pages || []).some(item => item.image?.file),
    staleImage: Boolean(pageId && staleImages.includes(pageId)),
    stalePage: Boolean(pageId && stalePages.includes(pageId)),
    staleImageCount: staleImages.length,
    stalePageCount: stalePages.length,
  };
}

export function buildHostInstruction({ title, version, pageId, pageTitle, pageNumStr, intentLabel, note, reviewId }) {
  const scope = pageId
    ? `第 ${pageNumStr || pageId} 页（${pageId}${pageTitle ? ` · ${pageTitle}` : ''}）`
    : '整份作品';
  const lines = [
    `请在${title ? `《${title}》` : '当前作品'}中处理「${intentLabel}」，范围为${scope}。`,
  ];
  if (note.trim()) {
    lines.push(note.trim());
  }
  const review = reviewId == null ? 'review list' : `review get ${reviewId}`;
  const target = reviewId == null ? '待处理意见' : `意见 #${reviewId}`;
  const source = version == null ? '' : `（记录于版本 ${version}）`;
  lines.push(`请将 DECK_PROJECT 指向这份作品的目录，用 deck --project "$DECK_PROJECT" ${review} 读取${target}${source}。`);
  lines.push('用 deck --project "$DECK_PROJECT" get 核对当前稿，如有新修改请保留。');
  return lines.join('\n');
}

export default function HostHandoffCard({ pageId = null, pageTitle = '', pageNumStr = '' }) {
  const {
    workspace,
    getPageNumStr,
    addReview,
    busy,
    handoffDrafts,
    updateHandoffDraft,
    handoffRequest,
    consumeHandoffRequest,
  } = useDeckMaster();
  const scope = pageId ? `page:${pageId}` : 'deck';
  const intentSelect = useRef(null);
  const basis = selectVisualBasis({ workspace, pageId });
  const includeOriginal = pageId && basis.hasOriginal;
  const intents = [{ id: 'fill_content', label: '补齐内容/论证' }];
  if (pageId || workspace.deck.pages.length) {
    intents.push({ id: 'redraw_image', label: basis.hasOriginal ? (pageId ? '重绘原图' : '制作或重绘原图') : '制作原图' });
  }
  if (basis.hasOriginal) {
    intents.push({ id: 'rebuild_editable', label: pageId ? '按原图制作可编辑页' : '仅按已有原图制作可编辑页' });
  }
  const formatAssetScope = asset => {
    if (!Array.isArray(asset.pages) || asset.pages.length === 0) return '全稿';
    return `第 ${asset.pages.map(id => getPageNumStr(id)).join('、')} 页`;
  };
  const state = handoffDrafts[scope] || {
    open: false,
    intent: 'fill_content',
    note: '',
    instruction: '',
    copyStatus: '',
  };

  useEffect(() => {
    if (!handoffRequest) return;
    if ((handoffRequest.pageId || null) !== (pageId || null)) return;
    const intent = handoffRequest.intent || 'fill_content';
    if (!state.open || state.intent !== intent) {
      updateHandoffDraft(scope, { open: true, intent });
      return;
    }
    intentSelect.current?.focus();
    consumeHandoffRequest(handoffRequest.nonce);
  }, [handoffRequest, pageId, scope, state.open, state.intent, updateHandoffDraft, consumeHandoffRequest]);

  const saving = !!busy[`handoff-add-${scope}`];
  const currentIntent = intents.find(item => item.id === state.intent) || intents[0];

  const submitHandoff = async event => {
    event.preventDefault();
    const noteText = state.note || '';
    const reviewText = `[交给 Host · ${currentIntent.label}]${noteText.trim() ? ` ${noteText.trim()}` : ''}`;
    const review = await addReview(reviewText, pageId || undefined, {
      clearDraft: false,
      busyKey: `handoff-add-${scope}`,
    });
    if (!review) return;
    updateHandoffDraft(scope, {
      instruction: buildHostInstruction({
        title: workspace.deck.brief?.title,
        version: review.version_id,
        pageId,
        pageTitle,
        pageNumStr,
        intentLabel: currentIntent.label,
        note: noteText,
        reviewId: review.id,
      }),
      copyStatus: '',
      note: '',
    });
  };

  const copyInstruction = async () => {
    try {
      await navigator.clipboard.writeText(state.instruction);
      updateHandoffDraft(scope, { copyStatus: 'copied' });
    } catch {
      updateHandoffDraft(scope, { copyStatus: 'failed' });
    }
  };

  return <section id="host-handoff" className="s4-panel" aria-label={pageId ? '本页交给 Host' : '整稿交给 Host'}>
    <div className="row between">
      <div>
        <h2>{pageId ? '交给 Host 处理本页' : '交给 Host 继续制作'}</h2>
        <p className="muted">选择制作意图并写入人工意见，生成可复制的 Host 指令。</p>
      </div>
      <button
        type="button"
        className="button"
        aria-expanded={state.open}
        onClick={() => updateHandoffDraft(scope, { open: !state.open })}
      >
        {state.open ? '收起交给 Host' : '交给 Host'}
      </button>
    </div>
    {state.open && <>
      <section className="s4-panel visual-basis-panel" aria-label="当前视觉方向依据">
        <h3>当前视觉方向依据</h3>
        <div className="s4-reading">
          <p>
            <strong>画布与母版：</strong>
            {basis.canvas
              ? `${basis.canvas.width_px}×${basis.canvas.height_px} px（${basis.canvas.slide_width_in}×${basis.canvas.slide_height_in} in）`
              : '默认画布'}
            {' · '}
            {basis.theme ? '已绑定企业 PPTX 母版' : '未绑定企业母版'}
          </p>
          <p className="visual-basis-swatches">
            <strong>色板：</strong>
            {basis.palette.length > 0
              ? basis.palette.map((color, index) => (
                <span key={`${color}-${index}`} className="badge neutral visual-swatch">
                  <span className="visual-swatch-dot" style={{ backgroundColor: color }} aria-hidden="true" />
                  {color}
                </span>
              ))
              : <span className="muted">尚未设置色板</span>}
          </p>
          <p>
            <strong>字体：</strong>
            {basis.fonts.length > 0 ? basis.fonts.join('、') : <span className="muted">尚未设置字体</span>}
          </p>
          <div>
            <strong>{pageId ? '本页随附素材：' : '作品已登记素材：'}</strong>
            {basis.assets.length > 0 || includeOriginal ? (
              <ul>
                {basis.assets.map(asset => (
                  <li key={asset.id}>
                    {asset.id}（{formatAssetScope(asset)}）{asset.source ? ` · ${asset.source}` : ''}
                  </li>
                ))}
                {includeOriginal && <li>{currentIntent.id === 'redraw_image' ? '上一版原图（重绘参考）' : '本页已采用的原图'}</li>}
              </ul>
            ) : (
              <span className="muted">{pageId ? '无随附素材（无参考图）' : '尚未登记外部素材'}</span>
            )}
          </div>
          {(basis.staleImage || basis.stalePage || (!pageId && (basis.staleImageCount > 0 || basis.stalePageCount > 0))) && (
            <p className="row">
              {pageId && basis.staleImage && <span className="badge warn">本页原图制作依据已变</span>}
              {pageId && basis.stalePage && <span className="badge warn">本页可编辑页制作依据已变</span>}
              {!pageId && basis.staleImageCount > 0 && <span className="badge warn">共 {basis.staleImageCount} 页原图依据已变</span>}
              {!pageId && basis.stalePageCount > 0 && <span className="badge warn">共 {basis.stalePageCount} 页可编辑页依据已变</span>}
            </p>
          )}
        </div>
      </section>
      <form onSubmit={submitHandoff}>
        <label className="form-group s4-field">
          <span>交接意图</span>
          <select
            ref={intentSelect}
            value={currentIntent.id}
            disabled={saving}
            onChange={event => updateHandoffDraft(scope, { intent: event.target.value })}
          >
            {intents.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
        </label>
        <label className="form-group s4-field">
          <span>给 Host 的补充说明</span>
          <textarea
            rows={2}
            value={state.note}
            disabled={saving}
            placeholder="例如：把第二栏改成对比表，或重绘信息图并保留现有结论"
            onChange={event => updateHandoffDraft(scope, { note: event.target.value })}
          />
        </label>
        <div className="head-actions s4-actions">
          <button type="submit" className="primary" disabled={saving}>
            {saving ? '正在写入意见…' : '写入意见并生成 Host 指令'}
          </button>
        </div>
      </form>
      {state.instruction && <section className="s4-panel" aria-label="可复制的 Host 指令">
        <div className="row between">
          <strong>Host 指令</strong>
          <button type="button" className="button tiny" onClick={copyInstruction}>
            {state.copyStatus === 'copied' ? '已复制指令' : '复制指令'}
          </button>
        </div>
        {state.copyStatus === 'failed' && <p role="alert">复制失败，请选中下方指令手动复制。</p>}
        <pre className="s4-reading">{state.instruction}</pre>
        <p className="muted">注意：复制指令不会自动启动生成，请粘贴到当前 Host 会话中继续执行。</p>
      </section>}
    </>}
  </section>;
}
