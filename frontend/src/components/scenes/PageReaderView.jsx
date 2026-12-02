import { isNativePage, isPageDraftDirty } from '../../api.js';
import { PAGE_KIND_LABELS, evidenceMode } from '../../schema/fields.js';
import React, { useRef, useState } from 'react';
import { useDeckMaster } from '../../context/DeckMasterContext';
import PageArtwork from '../common/PageArtwork';
import PageContent from '../common/PageContent';
import HostHandoffCard from '../common/HostHandoffCard';
import ReviewPanel from '../common/ReviewPanel';
import PageComparison from '../common/PageComparison';

function PageArgumentReadCard({ page }) {
  const hasKind = Boolean(page.kind);
  const hasLayout = Boolean(page.layout && page.layout.trim());
  const arg = page.argument;
  const hasRefs = Array.isArray(page.refs) && page.refs.length > 0;
  if (!hasKind && !hasLayout && !arg && !hasRefs) return null;
  return <details className="s4-panel reader-argument-card" open={Boolean(arg)} aria-label="页型、版式与论证结构">
    <summary>
      页型、版式与论证结构
      {hasKind && <> · <span className="badge neutral">{PAGE_KIND_LABELS[page.kind] || page.kind}</span></>}
    </summary>
    <div className="reader-argument-body">
      {hasLayout && <div><h4>版式要求</h4><p className="s4-reading">{page.layout}</p></div>}
      {arg && <>
        {(arg.reasons || []).length > 0 && <div><h4>理由</h4><ul>{arg.reasons.map((item, idx) => <li key={idx}>{item}</li>)}</ul></div>}
        {(arg.evidence || []).length > 0 && <div><h4>证据</h4><ul>{arg.evidence.map((item, idx) => {
          const mode = evidenceMode(item);
          return <li key={idx}>
            {item.text || '（空证据）'}
            {' '}
            <span className={`badge ${mode === 'gap' ? 'warn' : 'neutral'}`}>
              {mode === 'gap' ? `待补：${item.gap || '未填'}` : `出处：${item.ref || '未填'}`}
            </span>
          </li>;
        })}</ul></div>}
        {arg.reasoning && <div><h4>推理</h4><p className="s4-reading">{arg.reasoning}</p></div>}
        {arg.rebuttal && <div><h4>反驳与边界</h4><p className="s4-reading">{arg.rebuttal}</p></div>}
      </>}
      {hasRefs && <div><h4>出处</h4><ul>{page.refs.map((ref, idx) => <li key={idx}>{ref}</li>)}</ul></div>}
    </div>
  </details>;
}

export default function PageReaderView() {
  const { workspace, pages, currentPage, getPage, getPageNumStr, openPage, editPage, createPage, busy, drafts, uploadPageImage } = useDeckMaster();
  const [layer, setLayer] = useState('text');
  const imageInputRef = useRef(null);
  const currentPageRef = useRef(currentPage);
  currentPageRef.current = currentPage;
  const page = getPage(currentPage);
  const pageIndex = pages.findIndex(item => item.id === currentPage);
  const prevPage = pageIndex > 0 ? pages[pageIndex - 1] : null;
  const nextPage = pageIndex >= 0 && pageIndex < pages.length - 1 ? pages[pageIndex + 1] : null;
  const deletedDrafts = Object.values(drafts).filter(draft => !getPage(draft.page.id));
  const savedInput = deletedDrafts.length > 0 && <section className="s4-panel">
    <h2>已删除页面的未保存输入</h2>
    {deletedDrafts.map(draft => <div key={draft.page.id}><p>{draft.page.content.title || '未命名页面'}</p><button className="button" onClick={() => editPage(draft.page.id)}>查看未保存输入</button></div>)}
  </section>;
  if (!page) return <><div className="s4-empty"><p>当前页面已不存在，或尚无页面</p><button className="primary" onClick={createPage} disabled={busy.create}>新增页面</button></div>{savedInput}</>;
  const nativePreview = isNativePage(page, workspace.artifact_status);
  const emptyBuildMode = workspace.artifact_status?.build_mode === 'empty';
  const editableTabLabel = nativePreview ? '原生渲染预览' : emptyBuildMode ? '可编辑页预览' : 'SVG 预览';
  const compareTabLabel = nativePreview ? '原图／原生渲染对照' : emptyBuildMode ? '原图／可编辑页对照' : '原图／编译预览对照';
  const handleImageUpload = async event => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const targetPageId = page.id;
    const result = await uploadPageImage(targetPageId, file);
    if (result && currentPageRef.current === targetPageId) {
      setLayer('original');
    }
  };
  return <div>
    <div className="view-head">
      <div><h1>第 {getPageNumStr(page.id)} 页 · {page.content.title || '未命名页面'}</h1><p>{page.purpose}</p></div>
      <div className="head-actions">
        {pages.length > 1 && <div className="reader-pager" aria-label="页面切换">
          <button type="button" className="button" disabled={!prevPage} onClick={() => prevPage && openPage(prevPage.id)}>上一页</button>
          <span className="reader-pager-pos num">{pageIndex + 1} / {pages.length}</span>
          <button type="button" className="button" disabled={!nextPage} onClick={() => nextPage && openPage(nextPage.id)}>下一页</button>
        </div>}
        <button
          type="button"
          disabled={!!busy['upload-image']}
          onClick={() => imageInputRef.current?.click()}
        >
          {busy['upload-image'] ? '正在上传原图…' : '上传原图'}
        </button>
        <input
          ref={imageInputRef}
          className="sr-only"
          type="file"
          accept="image/png,image/jpeg"
          aria-label="上传原图"
          disabled={!!busy['upload-image']}
          onChange={handleImageUpload}
        />
        <button className="primary" onClick={() => editPage(page.id)}>{isPageDraftDirty(drafts[page.id]) ? '继续未保存的修改' : '修改正文与讲稿'}</button>
      </div>
    </div>
    <div className="toolbar"><div className="segmented-control reader-layers" role="tablist" aria-label="单页查看层">{[['text', '正文'], ['original', '原图'], ['svg', editableTabLabel], ['compare', compareTabLabel]].map(([key, label]) => <button key={key} role="tab" aria-selected={layer === key} className={layer === key ? 'active' : ''} onClick={() => setLayer(key)}>{label}</button>)}</div></div>
    {layer === 'compare' ? <PageComparison key={page.id} page={page} /> : <div className="reader-container"><article className="manuscript-card">{layer === 'text' ? <><PageContent content={page.content} /><PageArgumentReadCard page={page} /></> : <PageArtwork page={page} layer={layer} />}</article><aside className="s4-panel"><h2>讲稿</h2><p className="s4-reading">{page.notes || '尚未填写讲稿'}</p>{page.todo.length > 0 && <><h3>待补内容</h3><ul>{page.todo.map((todo, index) => <li key={index}>{todo}</li>)}</ul></>}</aside></div>}
    {savedInput}
    <HostHandoffCard
      pageId={page.id}
      pageTitle={page.content.title}
      pageNumStr={getPageNumStr(page.id)}
    />
    <ReviewPanel pageId={page.id} />
  </div>;
}
