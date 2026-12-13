import React, { createContext, useContext, useState, useEffect, useCallback, useRef, useMemo } from 'react';
import * as api from '../api.js';

const DeckMasterContext = createContext(null);

function draftStorageKey(workspace) {
  const id = workspace?.workspace_id || 'default';
  return `deck-master-drafts:${id}`;
}

function safeSessionRead(key) {
  try {
    const raw = globalThis.sessionStorage?.getItem(key);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function safeSessionWrite(key, value) {
  try {
    globalThis.sessionStorage?.setItem(key, JSON.stringify(value));
  } catch {
    // Session draft caching is best-effort and must never interrupt editing.
  }
}

function safeSessionRemove(key) {
  try {
    globalThis.sessionStorage?.removeItem(key);
  } catch {
    // Ignore unavailable storage.
  }
}

export function DeckMasterProvider({ children }) {
  const [initialWorkspace, setInitialWorkspace] = useState(null);
  return <WorkspaceProvider key={initialWorkspace?.workspace_id || 'initial'} initialWorkspace={initialWorkspace} onWorkspaceChange={setInitialWorkspace}>{children}</WorkspaceProvider>;
}

function WorkspaceProvider({ children, initialWorkspace, onWorkspaceChange }) {
  const [workspace, setWorkspace] = useState(initialWorkspace);
  const lastPolledWorkspace = useRef(initialWorkspace);
  const identityRef = useRef(initialWorkspace?.workspace_id);
  const lifetime = useRef(new AbortController());
  const requestScope = () => ({ workspaceId: workspace?.workspace_id, signal: lifetime.current.signal });
  useEffect(() => {
    if (lifetime.current.signal.aborted) lifetime.current = new AbortController();
    return () => lifetime.current.abort();
  }, []);
  const [olderHistory, setOlderHistory] = useState([]);
  const [olderRuns, setOlderRuns] = useState([]);
  const [historyCursor, setHistoryCursor] = useState(undefined);
  const [runsCursor, setRunsCursor] = useState(undefined);
  const history = api.mergeById(workspace?.history, olderHistory);
  const runs = api.mergeById(workspace?.runs, olderRuns);
  const shownWorkspace = workspace && { ...workspace,
    history,
    runs,
    history_has_more: workspace.history_total !== undefined ? history.length < workspace.history_total
      : historyCursor === undefined ? workspace.history_has_more : historyCursor !== null,
    runs_has_more: workspace.runs_total !== undefined ? runs.length < workspace.runs_total
      : runsCursor === undefined ? workspace.runs_has_more : runsCursor !== null,
  };
  const [connectionError, setConnectionError] = useState('');
  const [actionError, setActionError] = useState('');
  const [scene, setScene] = useState('overview');
  const [currentPage, setCurrentPage] = useState(null);
  const [drawer, setDrawer] = useState(null);
  const [drafts, setDrafts] = useState({});
  const [contextDrafts, setContextDrafts] = useState({ brief: null, framing: null });
  const [busy, setBusy] = useState({});
  const locks = useRef(new Set());
  const readId = useRef(0);
  const etagRef = useRef(null);
  const [workspaceEtag, setWorkspaceEtag] = useState(null);
  const [downloadSnapshot, setDownloadSnapshot] = useState(null);
  const [buildResult, setBuildResult] = useState(null);
  const [buildError, setBuildError] = useState('');
  const [buildLoading, setBuildLoading] = useState(false);
  const [galleryLayer, setGalleryLayer] = useState('original');
  const [galleryView, setGalleryView] = useState('grid');
  const [query, setQuery] = useState('');
  const [presentation, setPresentation] = useState(null);
  const [comparison, setComparison] = useState(null);
  // Removal can finish after the author has opened another page or comparison.
  const pageNavigation = useRef({ currentPage, comparison });
  useEffect(() => { pageNavigation.current = { currentPage, comparison }; }, [currentPage, comparison]);
  const [reviewDrafts, setReviewDrafts] = useState({});
  const [handoffDrafts, setHandoffDrafts] = useState({});
  const [handoffRequest, setHandoffRequest] = useState(null);
  const [pendingDraftRecovery, setPendingDraftRecovery] = useState(null);
  const recoveryCheckedRef = useRef(false);
  const pendingRecoveryRef = useRef(false);
  const handoffNonceRef = useRef(0);
  const [toast, setToast] = useState(null);
  const [theme, setTheme] = useState(() => {
    try { return localStorage.getItem('deck-master-theme') || 'light'; }
    catch { return 'light'; }
  });

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    try { localStorage.setItem('deck-master-theme', theme); } catch { /* Theme persistence is optional. */ }
  }, [theme]);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 3400);
    return () => clearTimeout(timer);
  }, [toast]);

  const hasUnsavedInputs = api.hasUnsavedInputs(drafts, contextDrafts, reviewDrafts, handoffDrafts);
  useEffect(() => {
    setActionError('');
  }, [scene]);
  useEffect(() => {
    if (!workspace || recoveryCheckedRef.current) return;
    recoveryCheckedRef.current = true;
    if (Object.keys(drafts).length > 0 || contextDrafts.brief || contextDrafts.framing) return;
    const cached = safeSessionRead(draftStorageKey(workspace));
    if (!cached || typeof cached !== 'object') return;
    const cachedDrafts = cached.drafts && typeof cached.drafts === 'object' ? cached.drafts : {};
    const cachedContext = cached.contextDrafts && typeof cached.contextDrafts === 'object'
      ? { brief: cached.contextDrafts.brief || null, framing: cached.contextDrafts.framing || null }
      : { brief: null, framing: null };
    const dirtyPages = Object.entries(cachedDrafts).filter(([, draft]) => api.isPageDraftDirty(draft));
    const dirtyContexts = Object.entries(cachedContext).filter(([kind, draft]) => draft && api.contextUnitPatch(kind, draft) !== null);
    if (dirtyPages.length === 0 && dirtyContexts.length === 0) return;
    // Block the write effect synchronously in the same render cycle so cached drafts
    // are never deleted before the author chooses Restore or Dismiss.
    pendingRecoveryRef.current = true;
    setPendingDraftRecovery({
      version: cached.version ?? workspace.version,
      pageCount: dirtyPages.length,
      contextKinds: dirtyContexts.map(([kind]) => kind),
      drafts: Object.fromEntries(dirtyPages),
      contextDrafts: {
        brief: dirtyContexts.some(([kind]) => kind === 'brief') ? cachedContext.brief : null,
        framing: dirtyContexts.some(([kind]) => kind === 'framing') ? cachedContext.framing : null,
      },
    });
  }, [workspace, drafts, contextDrafts]);
  useEffect(() => {
    if (!workspace || !recoveryCheckedRef.current || pendingRecoveryRef.current || pendingDraftRecovery) return;
    const key = draftStorageKey(workspace);
    const dirtyDrafts = Object.fromEntries(Object.entries(drafts).filter(([, draft]) => api.isPageDraftDirty(draft)));
    const dirtyContext = {
      brief: contextDrafts.brief && api.contextUnitPatch('brief', contextDrafts.brief) !== null ? contextDrafts.brief : null,
      framing: contextDrafts.framing && api.contextUnitPatch('framing', contextDrafts.framing) !== null ? contextDrafts.framing : null,
    };
    if (Object.keys(dirtyDrafts).length > 0 || dirtyContext.brief || dirtyContext.framing) {
      safeSessionWrite(key, { version: workspace.version, drafts: dirtyDrafts, contextDrafts: dirtyContext });
    } else {
      safeSessionRemove(key);
    }
  }, [workspace, drafts, contextDrafts, pendingDraftRecovery]);
  useEffect(() => {
    if (!hasUnsavedInputs) return;
    const warn = event => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [hasUnsavedInputs]);

  const refresh = useCallback(async (signal, { conditional = false } = {}) => {
    const id = ++readId.current;
    const result = await api.pollDeck({ signal, etag: conditional ? etagRef.current : null });
    lifetime.current.signal.throwIfAborted();
    if (signal?.aborted || id !== readId.current) return result.data;
    if (!result.unchanged && result.data) {
      if (identityRef.current && identityRef.current !== result.data.workspace_id) {
        lifetime.current.abort();
        onWorkspaceChange(result.data);
        lifetime.current.signal.throwIfAborted();
      }
      const previous = lastPolledWorkspace.current;
      // An old open run can close outside the recent window; retain its final state.
      const finishedRuns = await Promise.all((previous?.runs || [])
        .filter(run => run.status === 'open' && !result.data.runs.some(item => item.id === run.id))
        .map(run => api.getRun(run.id, { workspaceId: result.data.workspace_id, signal: signal || lifetime.current.signal })));
      lifetime.current.signal.throwIfAborted();
      if (signal?.aborted || id !== readId.current) return result.data;
      // Keep records that roll out of the first page after the author has seen them.
      setOlderHistory(items => api.mergeById(previous?.history, items));
      setOlderRuns(items => api.mergeById([...(previous?.runs || []), ...finishedRuns], items));
      lastPolledWorkspace.current = result.data;
      identityRef.current = result.data.workspace_id;
      setWorkspace(current => api.mergeWorkspace(current, result.data));
    }
    if (result.etag) etagRef.current = result.etag;
    if (result.data) setWorkspaceEtag(result.etag || JSON.stringify([result.data.version, result.data.default_build, result.data.content_review]));
    setConnectionError('');
    return result.data;
  }, [onWorkspaceChange]);

  useEffect(() => api.createVisibilityPoller({
    poll: async (signal) => {
      try {
        await refresh(signal, { conditional: true });
      } catch (error) {
        if (!signal.aborted) setConnectionError(`与本地服务断开，正在重试。${error.message}`);
        throw error;
      }
    },
  }), [refresh]);

  const defaultBuildId = workspace?.default_build?.id;
  const workspaceVersion = workspace?.version;
  const downloadStatus = downloadSnapshot?.status || null;
  const needsReadback = scene === 'delivery' || scene === 'page';
  useEffect(() => {
    if (!needsReadback || !defaultBuildId) {
      setBuildResult(null);
      setBuildError('');
      setBuildLoading(false);
      return;
    }
    const controller = new AbortController();
    setBuildLoading(true);
    setBuildError('');
    api.getBuild(defaultBuildId, controller.signal, { workspaceId: workspace?.workspace_id }).then(result => {
      if (!controller.signal.aborted) setBuildResult(result);
    }).catch(error => {
      if (!controller.signal.aborted) {
        setBuildResult(null);
        setBuildError(error.message);
      }
    }).finally(() => {
      if (!controller.signal.aborted) setBuildLoading(false);
    });
    return () => controller.abort();
  }, [defaultBuildId, workspaceVersion, workspaceEtag, needsReadback]);
  const displayedBuildResult = useMemo(() => buildResult && {
    ...buildResult,
    readback_matches_current: buildResult.id === defaultBuildId && buildResult.current_version === workspaceVersion
      ? buildResult.readback_matches_current : null,
  }, [buildResult, defaultBuildId, workspaceVersion]);

  const perform = async (key, work) => {
    if (locks.current.has(key)) return;
    locks.current.add(key);
    setBusy(value => ({ ...value, [key]: true }));
    setActionError('');
    try { return await work(); }
    catch (error) { if (!lifetime.current.signal.aborted) setActionError(error.message); }
    finally {
      locks.current.delete(key);
      setBusy(value => ({ ...value, [key]: false }));
    }
  };
  const acceptSave = (result) => {
    ++readId.current;
    setWorkspace(current => api.mergeWorkspace(current, { ...current, ...result }));
  };
  const reload = async () => {
    try { await refresh(); }
    catch (error) { setConnectionError(error.message); }
  };
  const pages = workspace?.deck.pages || [];
  const getPage = (id) => pages.find(page => page.id === id);
  const getPageNumStr = (id) => String(pages.findIndex(page => page.id === id) + 1).padStart(2, '0');
  const openPage = (id) => { setCurrentPage(id); setScene('page'); setDrawer(null); };
  const openHostHandoff = (pageId, intent = 'fill_content') => {
    setPresentation(null);
    setDrawer(null);
    if (pageId) {
      setCurrentPage(pageId);
      setScene('page');
    } else {
      setScene('overview');
    }
    setHandoffRequest({ pageId: pageId || null, intent, nonce: ++handoffNonceRef.current });
    setTimeout(() => document.querySelector('#host-handoff select')?.focus(), 0);
  };
  const consumeHandoffRequest = useCallback((nonce) => {
    setHandoffRequest(current => (current && current.nonce === nonce ? null : current));
  }, []);
  const updateHandoffDraft = useCallback((scope, patch) => {
    setHandoffDrafts(prev => ({
      ...prev,
      [scope]: {
        open: false,
        intent: 'fill_content',
        note: '',
        instruction: '',
        copyStatus: '',
        ...(prev[scope] || {}),
        ...patch,
      },
    }));
  }, []);
  const openPageReviews = (id) => {
    setCurrentPage(id);
    setScene('page');
    setDrawer(null);
    setTimeout(() => {
      document.getElementById('page-reviews')?.scrollIntoView?.({ behavior: 'smooth' });
    }, 0);
  };
  const editPage = (id) => {
    const page = getPage(id);
    if (!page && !drafts[id]) return;
    setCurrentPage(id);
    if (page) setDrafts(value => value[id] && (value[id].conflict || api.isPageDraftDirty(value[id])) ? value : { ...value, [id]: api.createDraft(page, workspace.version) });
    setDrawer('editor');
  };
  const updateDraft = (page) => setDrafts(value => ({ ...value, [page.id]: { ...value[page.id], page } }));
  const saveDraft = () => perform('save', async () => {
    const draft = drafts[currentPage];
    try {
      const result = await api.putDeck(draft.base, api.draftPatch(draft), requestScope());
      acceptSave(result);
      setDrafts(value => { const next = { ...value }; delete next[draft.page.id]; return next; });
      setDrawer(null);
      setToast('正文与讲稿已保存');
      await reload();
    } catch (error) {
      if (error.status !== 409 || error.data?.code === 'workspace_mismatch') throw error;
      setDrafts(value => ({ ...value, [draft.page.id]: { ...value[draft.page.id], conflict: error.data } }));
      await reload();
    }
  });
  const rebaseDraft = (mergedPage = null) => {
    const current = getPage(currentPage);
    setDrafts(value => ({
      ...value,
      [currentPage]: {
        ...value[currentPage],
        base: workspace.version,
        original: mergedPage && current ? structuredClone(current) : value[currentPage].original,
        page: mergedPage ? structuredClone(mergedPage) : value[currentPage].page,
        conflict: null,
      },
    }));
    setToast(mergedPage ? '已按所选字段合并；请核对后再次保存' : '已保留输入；请核对后再次保存');
  };
  const discardDraft = () => {
    setDrafts(value => { const next = { ...value }; delete next[currentPage]; return next; });
    setDrawer(null);
  };
  const openContextEdit = (kind) => {
    setContextDrafts(value => {
      const draft = value[kind];
      if (draft && (draft.conflict || api.contextUnitPatch(kind, draft) !== null)) return value;
      return { ...value, [kind]: api.createContextDraft(workspace.deck[kind], workspace.version) };
    });
  };
  const updateContextDraft = (kind, next) => {
    setContextDrafts(value => ({ ...value, [kind]: { ...value[kind], value: next } }));
  };
  const refreshContextConflict = async (kind) => {
    try {
      const snapshot = await refresh();
      setContextDrafts(value => ({ ...value, [kind]: { ...value[kind], error: '', conflict: { ...value[kind].conflict, snapshot } } }));
    } catch (error) {
      setContextDrafts(value => ({ ...value, [kind]: { ...value[kind], error: error.message } }));
    }
  };
  const resolveContextConflict = (kind, keepMine, mergedValue = null) => {
    setContextDrafts(value => {
      const draft = value[kind];
      const snapshot = draft.conflict?.snapshot;
      if (!snapshot) return value;
      const next = api.createContextDraft(snapshot.deck[kind], snapshot.version);
      if (mergedValue) {
        return { ...value, [kind]: { ...next, value: structuredClone(mergedValue) } };
      }
      return {
        ...value,
        [kind]: keepMine ? { ...next, value: api.mergeContextConflictValue(snapshot.deck[kind], draft) } : next,
      };
    });
  };
  const saveContext = (kind) => perform(`save-${kind}`, async () => {
    const draft = contextDrafts[kind];
    const patch = api.contextUnitPatch(kind, draft);
    if (!patch || draft.conflict) return;
    setContextDrafts(value => ({ ...value, [kind]: { ...value[kind], error: '' } }));
    try {
      const result = await api.putDeck(draft.base, patch, requestScope());
      acceptSave(result);
      setContextDrafts(value => ({ ...value, [kind]: api.createContextDraft(result.deck[kind], result.version) }));
      setToast(kind === 'brief'
        ? (result.deck.pages.length ? '任务信息已保存，可在当前 Codex 会话中据此调整正文' : '任务信息已保存')
        : (result.deck.pages.length ? '框架已修改；正文如需按新框架调整，请在当前 Codex 会话继续' : '框架已保存'));
      await reload();
    } catch (error) {
      if (error.data?.code === 'workspace_mismatch') throw error;
      setContextDrafts(value => ({ ...value, [kind]: { ...value[kind], error: error.status === 409 ? '' : error.message, conflict: error.status === 409 ? error.data : value[kind].conflict } }));
      if (error.status === 409) await refreshContextConflict(kind);
    }
  });
  const createPage = () => perform('create', async () => {
    const id = api.createPageId(pages, drafts);
    const result = await api.putDeck(workspace.version, { order: [...pages.map(page => page.id), id], pages: [{ id }] }, requestScope());
    acceptSave(result);
    const page = result.deck.pages.find(page => page.id === id);
    setDrafts(value => ({ ...value, [id]: api.createDraft(page, result.version) }));
    setCurrentPage(id);
    setScene('page');
    setDrawer('editor');
    await reload();
  });
  const savePageOrder = async (patch) => {
    try {
      const result = await api.putDeck(workspace.version, patch, requestScope());
      acceptSave(result);
      return result;
    } catch (error) {
      if (error.status === 409 && error.data?.code !== 'workspace_mismatch') {
        setToast('页面或页序已变化，请核对最新内容后重新操作');
        await reload();
      }
      throw error;
    }
  };
  const movePage = (pageId, toIndex) => perform('page-order', async () => {
    const order = pages.map(page => page.id);
    const nextOrder = api.reorderPages(order, pageId, toIndex);
    if (nextOrder === order) return;
    await savePageOrder({ order: nextOrder });
    setToast('页序已保存');
    await reload();
    return true;
  });
  const removePage = (pageId) => perform('page-order', async () => {
    const index = pages.findIndex(page => page.id === pageId);
    if (index < 0) return;
    const result = await savePageOrder(api.removePagePatch(pages.map(page => page.id), pageId));
    const remaining = new Set(result.deck.pages.map(page => page.id));
    const neighbor = [...pages.slice(0, index).reverse(), ...pages.slice(index + 1)]
      .find(page => remaining.has(page.id))?.id || result.deck.pages[0]?.id || null;
    const navigation = pageNavigation.current;
    setCurrentPage(current => current === pageId ? neighbor : current);
    setPresentation(current => current === pageId ? null : current);
    setComparison(current => current?.pageId === pageId ? null : current);
    if (navigation.currentPage === pageId) setDrawer(null);
    setScene(current => (current === 'compare' && navigation.comparison?.pageId === pageId)
      || (['page', 'presentation'].includes(current) && navigation.currentPage === pageId && !neighbor) ? 'content' : current);
    setToast('已从当前稿件移除（历史仍保留）');
    await reload();
  });
  const stopRun = (id) => perform(`cancel-${id}`, async () => {
    const result = await api.cancelRun(id, requestScope());
    ++readId.current;
    setWorkspace(current => ({ ...current, runs: current.runs.map(run => result.runs.find(item => item.id === run.id) || run) }));
    setToast('任务已停止，迟到结果仅保存');
    await reload();
  });
  const build = () => perform('build', async () => {
    const result = await api.buildDeck(undefined, requestScope());
    setDownloadSnapshot({ kind: 'build', status: result });
    setToast(result.findings?.status === 'fail'
      ? 'PPTX 已生成，回读发现问题。请核对后再交付'
      : 'PPTX 已构建，可下载');
    await reload();
  });
  const download = (format) => perform(`export-${format}`, async () => {
    const result = await api.exportDeck(format, workspace?.deck?.brief?.title, requestScope());
    setDownloadSnapshot({ kind: `export-${format}`, status: result.status });
    const url = URL.createObjectURL(result.blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = result.filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setToast(result.status?.findings?.status === 'fail'
      ? '已开始下载，文件仍有回读问题'
      : '已开始下载');
  });
  const restoreSavedDrafts = () => {
    if (!pendingDraftRecovery) return;
    pendingRecoveryRef.current = false;
    setDrafts(value => ({ ...pendingDraftRecovery.drafts, ...value }));
    setContextDrafts(value => ({
      brief: value.brief || pendingDraftRecovery.contextDrafts.brief,
      framing: value.framing || pendingDraftRecovery.contextDrafts.framing,
    }));
    setPendingDraftRecovery(null);
    setToast('已恢复上次未保存的草稿');
  };
  const dismissSavedDrafts = () => {
    pendingRecoveryRef.current = false;
    if (workspace) safeSessionRemove(draftStorageKey(workspace));
    setPendingDraftRecovery(null);
  };
  const restore = (version) => perform('restore', async () => {
    acceptSave(await api.restoreVersion(version, requestScope()));
    setToast('已恢复为新版本，历史和未保存输入仍保留');
    await reload();
  });
  const addReview = (text, pageId, { clearDraft = true, busyKey } = {}) => perform(
    busyKey || `review-add-${pageId ? `page:${pageId}` : 'deck'}`,
    async () => {
      const review = await api.addReview(text, pageId, requestScope());
      if (clearDraft) {
        setReviewDrafts(value => ({ ...value, [pageId ? `page:${pageId}` : 'deck']: '' }));
      }
      setToast('意见已保存');
      await reload();
      return review;
    },
  );
  const resolveReview = (id) => perform(`review-resolve-${id}`, async () => {
    await api.resolveReview(id, requestScope());
    setToast('意见已标记为已处理');
    await reload();
  });
  const loadMoreHistory = () => perform('history-more', async () => {
    const before = historyCursor ?? workspace.history?.at(-1)?.id;
    if (!before) return;
    const page = await api.getWorkspacePage('versions', before, requestScope());
    setOlderHistory(items => api.mergeById(items, page.items));
    setHistoryCursor(page.next_before);
  });
  const loadMoreRuns = () => perform('runs-more', async () => {
    const before = runsCursor ?? workspace.runs?.filter(run => run.status !== 'open').at(-1)?.id;
    if (!before) return;
    const page = await api.getWorkspacePage('runs', before, requestScope());
    setOlderRuns(items => api.mergeById(items, page.items));
    setRunsCursor(page.next_before);
  });
  const compareCandidate = (run, result) => perform('compare', async () => {
    // Historical pages are retained across polls; refresh the chosen older run before comparing.
    if (olderRuns.some(item => item.id === run.id) && !workspace.runs.some(item => item.id === run.id)) {
      run = await api.getRun(run.id, requestScope());
      setOlderRuns(items => api.mergeById([run], items));
      result = run.pages.find(item => item.page_id === result.page_id);
    }
    const page = getPage(result?.page_id);
    if (!page || !result.result_file) return;
    setComparison(api.comparisonSnapshot(run, result, page, workspace.version));
    setScene('compare');
  });
  const adoptCandidate = (note) => perform('adopt', async () => {
    const target = {
      runId: comparison.runId,
      pageId: comparison.pageId,
      candidateFile: comparison.candidateFile,
    };
    const result = await api.adoptCandidate(target.runId, target.pageId, target.candidateFile, note, requestScope());
    const warnings = Array.isArray(result?.warnings) ? result.warnings : [];
    const updatedPage = result?.runs?.[0]?.pages?.find(item => item.page_id === target.pageId);
    const adoptedFile = updatedPage?.result_file || target.candidateFile;
    setComparison(current => (
      current
      && current.runId === target.runId
      && current.pageId === target.pageId
      && current.candidateFile === target.candidateFile
        ? { ...current, adoptedFile, adoptedWarnings: warnings }
        : current
    ));
    setToast(warnings.length ? '候选已采用（有警告提示）' : '候选已采用');
    await reload();
    return result;
  });

  const uploadPageImage = (pageId, file) => perform('upload-image', async () => {
    const result = await api.uploadPageImage(pageId, file, requestScope());
    setToast('页面原图已上传');
    await reload();
    return result;
  });

  return <DeckMasterContext.Provider value={{
    workspace: shownWorkspace, loadMoreHistory, loadMoreRuns, pages, revision: workspace?.version, activeProject: workspace?.deck.brief.title || '未命名作品',
    connectionError, actionError, busy, refresh: reload, scene, setScene, currentPage,
    getPage, getPageNumStr, openPage, openPageReviews, openHostHandoff, handoffRequest, consumeHandoffRequest, handoffDrafts, updateHandoffDraft, editPage, createPage, movePage, removePage, drafts, updateDraft, saveDraft, rebaseDraft, discardDraft,
    contextDrafts, openContextEdit, updateContextDraft, saveContext, refreshContextConflict, resolveContextConflict,
    pendingDraftRecovery, restoreSavedDrafts, dismissSavedDrafts,
    drawer, openDrawer: setDrawer, closeDrawer: () => setDrawer(null),
    stopRun, build, buildResult: displayedBuildResult, buildLoading, buildError, defaultBuild: workspace?.default_build, download, downloadStatus, downloadSnapshot, restore,
    addReview, resolveReview, reviewDrafts, setReviewDrafts,
    comparison, compareCandidate, adoptCandidate, uploadPageImage,
    galleryLayer, setGalleryLayer, galleryView, setGalleryView, query, setQuery,
    presentation, setPresentation, toast, theme, toggleTheme: () => setTheme(value => value === 'dark' ? 'light' : 'dark'),
  }}>{children}</DeckMasterContext.Provider>;
}

export function useDeckMaster() {
  return useContext(DeckMasterContext);
}
