import { isPageDraftDirty } from '../../api.js';
import { PAGE_KIND_LABELS, evidenceMode, missingPageHints } from '../../schema/fields.js';
import React, { useEffect, useRef, useState } from 'react';
import { useDeckMaster } from '../../context/DeckMasterContext';
import FieldConflictDiff from '../common/FieldConflictDiff';
import PageContent from '../common/PageContent';
import ContentEditor from '../editor/ContentEditor';
import { Field, TextList } from '../editor/EditorFields';
import useDialogFocus from './useDialogFocus';
import HistoryPanel from '../history/HistoryPanel.jsx';

const EDITOR_SECTIONS = [
  ['all', '全部字段'],
  ['content', '正文内容'],
  ['argument', '页型与论证'],
  ['notes', '讲稿与属性'],
];

function ArgumentSummary({ kind, argument }) {
  return <>
    <p>页型：{PAGE_KIND_LABELS[kind] || kind || '未指定'}</p>
    {argument && <div className="s4-reading">
      {(argument.reasons || []).length > 0 && <p>理由：{argument.reasons.join('；')}</p>}
      {(argument.evidence || []).length > 0 && <ul>{argument.evidence.map((item, idx) => {
        const mode = evidenceMode(item);
        return <li key={idx}>{item.text || '（空证据）'}（{mode === 'gap' ? `缺口：${item.gap}` : `出处：${item.ref || '未填'}`}）</li>;
      })}</ul>}
      {argument.reasoning && <p>推理：{argument.reasoning}</p>}
      {argument.rebuttal && <p>反驳与边界：{argument.rebuttal}</p>}
    </div>}
  </>;
}

export default function DrawerPanel() {
  const { drawer, closeDrawer, drafts, currentPage, updateDraft, saveDraft, rebaseDraft, discardDraft, workspace, busy, actionError } = useDeckMaster();
  const [section, setSection] = useState('all');
  const bodyRef = useRef(null);
  useEffect(() => { setSection('all'); }, [drawer, currentPage]);
  const selectSection = next => {
    setSection(next);
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
  };
  const panel = useDialogFocus(!!(drawer && workspace), closeDrawer);
  if (!drawer || !workspace) return null;
  const draft = drafts[currentPage];
  const page = draft?.page;
  const deleted = page && !workspace.deck.pages.some(item => item.id === page.id);
  const title = drawer === 'history' ? '版本历史与正文对比' : deleted ? '查看未保存输入' : '修改正文与讲稿';
  return <div className="drawer-backdrop open"><section ref={panel} tabIndex={-1} className="drawer-panel open wide" role="dialog" aria-modal="true" aria-label={title}>
    <div className="drawer-head"><h2>{title}</h2><button className="button" onClick={closeDrawer}>{drawer === 'editor' ? '收起并保留输入' : '关闭'}</button></div>
    <div className="drawer-body" ref={bodyRef}>
      {actionError && <p className="s4-message" role="alert">{actionError}</p>}
      {drawer === 'history' ? <HistoryPanel /> : deleted ? <>
        <p className="s4-message">当前页面已不存在。以下输入只读，可选中复制，转移后再放弃。</p>
        <PageContent content={page.content} />
        <ArgumentSummary kind={page.kind} argument={page.argument} />
        <Field label="本页目的" value={page.purpose} multiline readOnly />
        <Field label="版式要求" value={page.layout} multiline readOnly />
        <Field label="讲稿" value={page.notes} multiline readOnly />
      </> : page && <>
        {draft.conflict && <section className="s4-message" role="alert"><h3>保存冲突，您的输入仍保留</h3><p>当前内容已被修改。请通过下方字段级对照逐项选择并合并，不会自动覆盖。</p>
          {(() => {
            const current = workspace.deck.pages.find(item => item.id === page.id);
            return <>
              {current ? <FieldConflictDiff
                schemaKind="page"
                base={draft.original}
                server={current}
                mine={page}
                applyLabel="按所选字段合并，以当前版本继续"
                onApply={merged => rebaseDraft(merged)}
              /> : <p>页面已移除或页序已改变。请保留输入，返回作品核对。</p>}
              <details><summary>查看当前保存内容（版本 {workspace.version}）</summary>{current ? <><PageContent content={current.content} /><ArgumentSummary kind={current.kind} argument={current.argument} /><p>讲稿：{current.notes}</p><p>目的：{current.purpose}</p><p>布局：{current.layout}</p></> : <p>页面已移除或页序已改变。请保留输入，返回作品核对。</p>}</details>
            </>;
          })()}
        </section>}
        <div className="drawer-section-tabs" role="tablist" aria-label="编辑分区筛选">
          {EDITOR_SECTIONS.map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={section === key}
              className={`button tiny ${section === key ? 'primary' : ''}`}
              onClick={() => selectSection(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <fieldset disabled={busy.save} className="s4-fieldset">
          {(section === 'all' || section === 'content' || section === 'argument') && (
            <ContentEditor
              section={section}
              content={page.content}
              change={content => updateDraft({ ...page, content })}
              kind={page.kind ?? ''}
              onKindChange={kind => updateDraft({ ...page, kind })}
              argument={page.argument ?? null}
              onArgumentChange={argument => updateDraft({ ...page, argument })}
            />
          )}
          {(section === 'all' || section === 'notes') && <>
            <Field label="本页目的" value={page.purpose} onChange={purpose => updateDraft({ ...page, purpose })} />
            <Field label="版式要求" value={page.layout} onChange={layout => updateDraft({ ...page, layout })} />
            <Field label="讲稿" value={page.notes} multiline onChange={notes => updateDraft({ ...page, notes })} />
            <TextList label="待补" items={page.todo} change={todo => updateDraft({ ...page, todo })} />
            <TextList label="出处" items={page.refs} change={refs => updateDraft({ ...page, refs })} />
          </>}
        </fieldset>
        {(() => {
          const hints = missingPageHints(page);
          return hints.length > 0 && <p className="muted">待补提示（不影响保存）：{hints.join('、')}</p>;
        })()}
      </>}
    </div>
    {drawer === 'editor' && page && <div className="drawer-foot"><button className="button" disabled={busy.save} onClick={() => { if ((!deleted && !draft.conflict && !isPageDraftDirty(draft)) || window.confirm('确定放弃本地修改？未保存的输入将丢失。')) discardDraft(); }}>放弃本地修改</button>{!deleted && <button className="primary" disabled={busy.save || !!draft.conflict} onClick={saveDraft}>{busy.save ? '正在保存…' : '保存正文与讲稿'}</button>}</div>}
  </section></div>;
}
