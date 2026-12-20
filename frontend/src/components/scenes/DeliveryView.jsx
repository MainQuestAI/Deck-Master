import React from 'react';
import { useDeckMaster } from '../../context/DeckMasterContext';
import { fileUrl, formatFinding, formatTimestamp } from '../../api.js';
import ArtifactStatus from '../common/ArtifactStatus';

const states = { open: '进行中', cancelled: '已停止', done: '已完成', pending: '等待执行', started: '结果未知', adopted: '已采用', unadopted: '未采用' };
const runKinds = { image: '原图制作', svg: 'SVG 制作', native: '原生还原' };
const reviewMethods = { self_check: '自检', other_model: '另一模型检查', human: '人工意见' };
const reviewStatuses = { reviewed: '已审阅', stale: '需复审（内容已变更）', unreviewed: '未审阅' };

function ContentReviewSummary({ title, review, getPage, getPageNumStr, openPage }) {
  if (!review) return null;
  const methods = (review.methods || []).map(method => reviewMethods[method] || method).join('、');
  const unreviewed = review.unreviewed_pages || [];
  return <div className="s4-panel" aria-label={title}>
    <h3>{title}</h3>
    <p>
      状态：<span className={`badge ${review.status === 'reviewed' ? 'neutral' : 'warn'}`}>{reviewStatuses[review.status] || review.status}</span>
      {review.version_id != null && ` · 来源版本 ${review.version_id}`}
      {methods && ` · 方式：${methods}`}
    </p>
    {unreviewed.length > 0 && <div>
      <span>未审页面：</span>
      {unreviewed.map(pageId => getPage(pageId)
        ? <button key={pageId} type="button" className="button tiny quiet" onClick={() => openPage(pageId)}>第 {getPageNumStr(pageId)} 页</button>
        : <span key={pageId} className="badge neutral">{pageId}</span>)}
    </div>}
  </div>;
}

const MAX_INLINE_WARNING_PAGES = 6;

export function collectBuildWarnings(record) {
  if (!record || typeof record !== 'object') return [];
  const top = Array.isArray(record.warnings) ? record.warnings : [];
  const nested = Array.isArray(record.findings?.warnings) ? record.findings.warnings : [];
  return [...top, ...nested];
}

export function groupDeliveryWarnings(warnings, { buildId } = {}) {
  if (!Array.isArray(warnings) || warnings.length === 0) return [];
  const grouped = [];
  const sharedByGroup = new Map();
  const deduped = new Map();
  for (const item of warnings) {
    if (!item || typeof item !== 'object') continue;
    const rawPages = Array.isArray(item.pages) ? item.pages : item.page_id ? [item.page_id] : [];
    if (item.code === 'shared_layout') {
      if (item.group == null && Array.isArray(item.pages)) {
        grouped.push({ ...item, pages: [...item.pages] });
        continue;
      }
      const key = item.group != null ? `group:${item.group}` : `msg:${item.message || '__shared_layout__'}`;
      let bucket = sharedByGroup.get(key);
      if (!bucket) {
        bucket = { ...item, pages: [] };
        sharedByGroup.set(key, bucket);
        grouped.push(bucket);
      }
      for (const pageId of rawPages) {
        if (pageId && !bucket.pages.includes(pageId)) {
          bucket.pages.push(pageId);
        }
      }
    } else {
      const increment = Number.isInteger(item.count) && item.count > 0 ? item.count : 1;
      const scopeBuild = item.build_id ?? buildId ?? '';
      const scopePage = item.page_id ? String(item.page_id) : rawPages.join(',');
      const scopePart = item.part || item.element || '';
      const scopeText = item.message || item.detail || '';
      const key = JSON.stringify([scopeBuild, item.code || '', scopePage, scopePart, scopeText]);
      let bucket = deduped.get(key);
      if (!bucket) {
        bucket = { ...item, pages: rawPages, count: increment };
        deduped.set(key, bucket);
        grouped.push(bucket);
      } else {
        bucket.count += increment;
      }
    }
  }
  return grouped;
}

function buildPageLocationLabel(pageId, buildPages) {
  if (!pageId) return '历史构建未记录来源页，无法定位页码';
  const info = buildPages?.get(pageId);
  if (info) {
    const parts = [];
    if (info.source_order != null) parts.push(`构建时原稿第 ${info.source_order} 页`);
    if (info.pptx_slide != null) parts.push(`成品第 ${info.pptx_slide} 页`);
    if (parts.length > 0) return parts.join('（') + (parts.length > 1 ? '）' : '');
  }
  return `来源页 ${pageId}（本次构建记录未含成品页码）`;
}

function withRebuildGuidance(text) {
  const cleaned = String(text || '').trim();
  if (!cleaned) return 'SVG 图标备用图未能渲染，已保留透明占位。请检查 rsvg-convert 与图标文件后重新构建。';
  if (cleaned.includes('重新构建')) return cleaned;
  const separator = /[。！？.!?]$/.test(cleaned) ? '' : '。';
  return `${cleaned}${separator}请检查 rsvg-convert 与图标文件后重新构建。`;
}

function formatDeliveryWarning(item, getPage, getPageNumStr, buildPages) {
  const countText = item.count > 1 ? `出现 ${item.count} 次` : '';
  const partText = item.part ? `对象 ${item.part}` : '';
  if (item.code === 'svg_png_fallback') {
    const location = buildPageLocationLabel(item.page_id, buildPages);
    const body = withRebuildGuidance(item.message || item.detail);
    return [location, partText, countText, body].filter(Boolean).join(' · ');
  }
  if (item.message) {
    const extras = [partText, countText].filter(Boolean);
    return extras.length > 0 ? `${item.message}（${extras.join('，')}）` : item.message;
  }
  if (item.code === 'stale_image') {
    const label = item.page_id
      ? (getPage(item.page_id) ? `第 ${getPageNumStr(item.page_id)} 页` : `页面 ${item.page_id}`)
      : '部分页面';
    return `${label}原图制作依据已变，请核对或重绘原图`;
  }
  if (item.code === 'shared_layout') {
    return '多页复用相同结构，请核对整稿节奏';
  }
  if (item.detail) {
    const location = item.page_id ? buildPageLocationLabel(item.page_id, buildPages) : '';
    return [location, partText, countText, item.detail].filter(Boolean).join(' · ');
  }
  return item.code || '交付提示';
}

function DeliveryWarningsPanel({ title, ariaLabel, record, getPage, getPageNumStr, openPage }) {
  const warnings = groupDeliveryWarnings(collectBuildWarnings(record), { buildId: record?.id });
  if (warnings.length === 0) return null;
  const buildPages = new Map((record?.pages || []).map(page => [page.page_id, page]));
  return <div className="s4-panel" aria-label={ariaLabel}>
    <h3>{title}</h3>
    <ul>{warnings.map((item, index) => {
      const visiblePages = (item.pages || []).filter(pageId => getPage(pageId));
      const inlinePages = visiblePages.slice(0, MAX_INLINE_WARNING_PAGES);
      const extraPages = visiblePages.slice(MAX_INLINE_WARNING_PAGES);
      return <li key={index}>
        <span>{formatDeliveryWarning(item, getPage, getPageNumStr, buildPages)}</span>
        {inlinePages.map(pageId => (
          <button key={pageId} type="button" className="button tiny quiet" onClick={() => openPage(pageId)}>查看第 {getPageNumStr(pageId)} 页</button>
        ))}
        {extraPages.length > 0 && (
          <details className="warning-pages-more">
            <summary>展开其余 {extraPages.length} 页</summary>
            <div className="row">
              {extraPages.map(pageId => (
                <button key={pageId} type="button" className="button tiny quiet" onClick={() => openPage(pageId)}>查看第 {getPageNumStr(pageId)} 页</button>
              ))}
            </div>
          </details>
        )}
      </li>;
    })}</ul>
  </div>;
}

function ReadbackFindings({ result, loading }) {
  const { getPage, getPageNumStr, openPage } = useDeckMaster();
  if (!result || result.readback_available === false) return null;
  const findings = result.findings?.findings || [];
  const failed = result.findings?.status === 'fail';
  const label = loading ? `上次读取构建 #${result.id} 的回读发现` : '默认构建的回读发现';
  const pages = new Map((result.pages || []).map(page => [page.page_id, page.source_order]));
  return <details key={result.id} open={failed} className={failed ? 's4-message' : undefined}>
    <summary>{label}（{findings.length}）{failed && ' · 回读未通过，请核对文件后再交付'}</summary>
    <ul>{findings.map((finding, index) => {
      const id = finding.page_id;
      const pageNumber = pages.get(id);
      const location = pageNumber != null ? `构建时第 ${pageNumber} 页`
        : id && getPage(id) ? `第 ${getPageNumStr(id)} 页` : id ? '历史页面' : '整稿';
      return <li key={index}>
        {id && getPage(id)
          ? <button type="button" className="button tiny quiet" onClick={() => openPage(id)}>{location}</button>
          : location} · {formatFinding(finding)}
      </li>;
    })}</ul>
  </details>;
}

export default function DeliveryView() {
  const { workspace, stopRun, loadMoreRuns, busy, build, buildResult, buildLoading, buildError, defaultBuild, download, downloadStatus, downloadSnapshot, openDrawer, getPage, getPageNumStr, openPage, openHostHandoff, compareCandidate } = useDeckMaster();
  const runs = workspace.runs || [];
  const liveContentReview = workspace.content_review || null;
  const snapshotReview = (downloadSnapshot?.kind === 'build' || downloadSnapshot?.kind === 'export-pptx')
    && downloadSnapshot?.status?.content_review
    ? {
        title: downloadSnapshot.kind === 'build' ? '最近构建来源版本内容审阅' : '最近导出快照内容审阅',
        review: downloadSnapshot.status.content_review,
      }
    : buildResult?.content_review
      ? { title: '默认构建来源版本内容审阅', review: buildResult.content_review }
      : null;
  const snapshotWarningTitle = downloadSnapshot?.kind === 'build'
    ? (downloadStatus?.id != null ? `最近构建 #${downloadStatus.id} 的交付警告` : '最近构建的交付警告')
    : (downloadStatus?.id != null ? `最近下载快照 #${downloadStatus.id} 的交付警告` : '最近下载快照的交付警告');
  const hasDownloadablePptx = Boolean(defaultBuild || buildResult);
  const empty = workspace.artifact_status?.build_mode === 'empty';
  const pages = workspace.deck.pages;
  const nextPage = pages.find(item => item.image?.file) || pages[0];
  const nextIntent = !nextPage ? 'fill_content' : nextPage.image?.file ? 'rebuild_editable' : 'redraw_image';
  return <div>
    <div className="view-head"><div><h1>任务与交付</h1><p>停止进行中的任务，构建并下载当前作品。</p></div><button className="button" onClick={() => openDrawer('history')}>版本历史与恢复</button></div>
    <section className="s4-panel"><h2>构建与下载</h2>
      <div className="head-actions s4-actions">
        {empty && <button className="primary" onClick={() => openHostHandoff(nextPage?.id, nextIntent)}>
          {nextPage ? `制作第 ${getPageNumStr(nextPage.id)} 页${nextPage.image?.file ? '可编辑页' : '原图'}` : '交给 Host 起稿'}
        </button>}
        <button className={empty ? 'button' : 'primary'} onClick={build} disabled={busy.build || empty}>{busy.build ? '正在构建…' : '构建 PPTX'}</button>
        <button className="button" onClick={() => download('md')} disabled={busy['export-md']}>下载 Markdown</button>
        <button className="button" onClick={() => download('pptx')} disabled={busy['export-pptx'] || !hasDownloadablePptx}>下载 PPTX</button>
      </div>
      {empty && <p className="muted delivery-disabled-hint">{hasDownloadablePptx ? '可下载上次构建的 PPTX。' : '尚无可用 PPTX 构建。'}至少采用一页可编辑页后即可构建。</p>}
      {!empty && !hasDownloadablePptx && <p className="muted delivery-disabled-hint">尚无可用 PPTX 构建。点击「构建 PPTX」后即可下载。</p>}
      <ReadbackFindings result={buildResult} loading={buildLoading} />
      <ArtifactStatus status={workspace.artifact_status} />
      {defaultBuild && <><p>默认构建 #{defaultBuild.id} · 来源版本 {defaultBuild.version_id}</p><ArtifactStatus status={defaultBuild} /></>}
      {buildError && <p role="alert">回读结果不可读取：{buildError}</p>}
      {buildLoading && <p role="status">{buildResult ? `正在刷新构建回读；暂留构建 #${buildResult.id}（来源版本 ${buildResult.version_id}）的历史结果。` : '正在读取构建回读…'}</p>}
      {buildResult && <p>来源版本 {buildResult.version_id} · <time dateTime={buildResult.created_at} title={buildResult.created_at}>{formatTimestamp(buildResult.created_at)}</time> · {buildResult.readback_available === false ? '导入成品没有构建回读' : buildResult.readback_matches_current === true ? '该次检查输入仍匹配；未重新执行检查' : '历史检查，不代表当前正文已检查'}</p>}
      {downloadStatus && <>
        <h3>最近构建或下载的状态</h3>
        <ArtifactStatus status={downloadStatus} />
        <DeliveryWarningsPanel
          title={snapshotWarningTitle}
          ariaLabel="最近构建或下载的交付警告"
          record={downloadStatus}
          getPage={getPage}
          getPageNumStr={getPageNumStr}
          openPage={openPage}
        />
      </>}
      <ContentReviewSummary title="当前作品内容审阅" review={liveContentReview} getPage={getPage} getPageNumStr={getPageNumStr} openPage={openPage} />
      {snapshotReview && (
        <ContentReviewSummary title={snapshotReview.title} review={snapshotReview.review} getPage={getPage} getPageNumStr={getPageNumStr} openPage={openPage} />
      )}
      <DeliveryWarningsPanel
        title="交付警告"
        ariaLabel="交付警告"
        record={buildResult}
        getPage={getPage}
        getPageNumStr={getPageNumStr}
        openPage={openPage}
      />
    </section>
    <h2>制作任务</h2>
    {!runs.length && <p className="s4-empty">暂无制作任务。Host 开始制作后，进度将在这里显示。</p>}
    {runs.map(run => <section className="s4-panel" key={run.id}><div className="row between"><h3>{runKinds[run.kind] || run.kind} · {states[run.status] || run.status}</h3>{run.status === 'open' && <button className="button" disabled={busy[`cancel-${run.id}`]} onClick={() => stopRun(run.id)}>{busy[`cancel-${run.id}`] ? '正在停止…' : '停止任务'}</button>}</div>
      <ul className="delivery-run-pages">{run.pages.map(page => <li key={page.page_id}><span>{getPage(page.page_id) ? `第 ${getPageNumStr(page.page_id)} 页` : '已移除页面'} · {states[page.status] || page.status}{page.reason && ` · ${page.reason}`}{page.basis_changed && ' · 依据已变'}{page.basis_incomplete && ' · 旧依据未记录目的和布局'}</span>{page.result_file && <div className="delivery-run-actions">{getPage(page.page_id) && <button className="button tiny" onClick={() => compareCandidate(run, page)}>比对与采用</button>}{run.kind === 'native' && page.result_preview ? <a className="button tiny quiet" href={fileUrl(page.result_preview)} target="_blank" rel="noreferrer">查看渲染预览</a> : <a className="button tiny quiet" href={fileUrl(page.result_file)} target="_blank" rel="noreferrer">查看结果</a>}</div>}</li>)}</ul>
    </section>)}
    {workspace.runs_has_more && <button className="button" disabled={busy['runs-more']} onClick={loadMoreRuns}>{busy['runs-more'] ? '正在加载…' : '加载更早任务'}</button>}
  </div>;
}
