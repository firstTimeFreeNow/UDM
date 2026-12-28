"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import { Menu, Plus, Trash2, X, MessageSquare } from "lucide-react";
import styles from "../talewiki.module.css";
import BffAsk from "./BffAsk";
import BffExplorer from "./BffExplorer";
import { BffArticle } from "./BffView";
import { parseThreads, serializeThreads, updateThread, THREADS_STORAGE_KEY, type ChatThread, type ChatTurn } from "../../../lib/talewiki/threads";

type Panel = { kind: "chat" } | { kind: "search" } | { kind: "article"; type: string; slug: string };

export default function BffWorkspace() {
  const [threads, setThreads] = useState<ChatThread[]>([]);
  const [activeId, setActiveId] = useState("draft");
  const [ready, setReady] = useState(false);
  const [storageError, setStorageError] = useState<string | null>(null);
  const [panel, setPanel] = useState<Panel>({ kind: "chat" });
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [searchTarget, setSearchTarget] = useState<HTMLDivElement | null>(null);
  const sidebarRef = useRef<HTMLElement>(null);
  const menuRef = useRef<HTMLButtonElement>(null);
  const latestThreads = useRef(threads);
  const dirtyRef = useRef(false);
  const readableRef = useRef(true);
  latestThreads.current = threads;

  useEffect(() => {
    try {
      const saved = parseThreads(localStorage.getItem(THREADS_STORAGE_KEY));
      setThreads(saved);
      if (saved[0]) setActiveId(saved[0].id);
    } catch {
      readableRef.current = false;
      setStorageError("保存した会話を読み込めませんでした。この画面では会話を続けられます。");
    }
    setReady(true);
  }, []);

  const persist = useCallback(() => {
    if (!dirtyRef.current || !readableRef.current) return;
    try {
      localStorage.setItem(THREADS_STORAGE_KEY, serializeThreads(latestThreads.current));
      dirtyRef.current = false;
      setStorageError(null);
    } catch {
      setStorageError("会話をブラウザーに保存できませんでした。再読み込みすると今回の変更が失われる可能性があります。");
    }
  }, []);

  useEffect(() => {
    if (!ready) return;
    const timeout = window.setTimeout(persist, 250);
    return () => window.clearTimeout(timeout);
  }, [threads, ready, persist]);
  useEffect(() => {
    const onHidden = () => { if (document.visibilityState === "hidden") persist(); };
    window.addEventListener("pagehide", persist);
    document.addEventListener("visibilitychange", onHidden);
    return () => {
      window.removeEventListener("pagehide", persist);
      document.removeEventListener("visibilitychange", onHidden);
      persist();
    };
  }, [persist]);

  useEffect(() => {
    if (!sidebarOpen) return;
    sidebarRef.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") { setSidebarOpen(false); menuRef.current?.focus(); }
      if (event.key === "Tab" && window.matchMedia("(max-width: 860px)").matches) {
        const elements = sidebarRef.current?.querySelectorAll<HTMLElement>("button:not(:disabled), input, select, a[href]");
        if (!elements?.length) return;
        const first = elements[0], last = elements[elements.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [sidebarOpen]);

  const closeSidebar = useCallback(() => {
    setSidebarOpen(false);
    if (window.matchMedia("(max-width: 860px)").matches) menuRef.current?.focus();
  }, []);
  const showSearch = useCallback(() => { setPanel({ kind: "search" }); closeSidebar(); }, [closeSidebar]);
  const changeTurns = useCallback((turns: ChatTurn[]) => {
    dirtyRef.current = true;
    setThreads((previous) => updateThread(previous, activeId, turns, Date.now()));
  }, [activeId]);
  const newChat = () => {
    persist();
    setActiveId(crypto.randomUUID());
    setPanel({ kind: "chat" });
    closeSidebar();
  };
  const selectThread = (id: string) => {
    persist();
    setActiveId(id);
    setPanel({ kind: "chat" });
    closeSidebar();
  };
  const deleteThread = (id: string) => {
    dirtyRef.current = true;
    setThreads((previous) => previous.filter((thread) => thread.id !== id));
    if (activeId === id) { setActiveId(crypto.randomUUID()); setPanel({ kind: "chat" }); }
  };

  // Preserve normal modified clicks and link URLs; plain clicks show articles in this workspace.
  const openArticle = (event: MouseEvent<HTMLDivElement>) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const anchor = (event.target as Element).closest<HTMLAnchorElement>("a[href]");
    if (!anchor || (anchor.target && anchor.target !== "_self")) return;
    const url = new URL(anchor.href);
    if (url.origin !== window.location.origin) return;
    if (url.pathname.endsWith("/talewiki/view/")) {
      const type = url.searchParams.get("type"), slug = url.searchParams.get("slug");
      if (type && slug) { event.preventDefault(); setPanel({ kind: "article", type, slug }); }
    } else if (url.pathname.endsWith("/talewiki/")) {
      event.preventDefault(); showSearch();
    }
  };
  const active = threads.find((thread) => thread.id === activeId);

  return (
    <div className={styles.workspace}>
      <header className={styles.workspaceMobileHeader}>
        <button ref={menuRef} type="button" className={styles.iconButton} aria-label="メニューを開く" aria-expanded={sidebarOpen}
          aria-controls="talewiki-workspace-sidebar" onClick={() => setSidebarOpen(true)}><Menu size={20} /></button>
        <span>TaleWiki</span>
        <button type="button" className={styles.iconButton} aria-label="新しいチャット" onClick={newChat} disabled={!ready}><Plus size={20} /></button>
      </header>
      {sidebarOpen ? <button className={styles.workspaceBackdrop} aria-label="メニューを閉じる" onClick={closeSidebar} /> : null}
      <aside ref={sidebarRef} id="talewiki-workspace-sidebar" className={`${styles.workspaceSidebar} ${sidebarOpen ? styles.workspaceSidebarOpen : ""}`} aria-label="記事検索とチャット履歴">
        <div className={styles.workspaceBrand}><strong>TaleWiki</strong><button type="button" className={styles.mobileClose}
          aria-label="メニューを閉じる" onClick={closeSidebar}><X size={20} /></button></div>
        <button type="button" className={styles.newChatButton} onClick={newChat} disabled={!ready}><Plus size={18} />新しいチャット</button>
        <div ref={setSearchTarget} />
        <nav aria-label="計算機・シミュレータ">
          <Link href="/talewiki/simulator/" className={styles.newChatButton}>計算機・シミュレータ一覧</Link>
          <Link href="/talewiki/planner/" className={styles.newChatButton}>TalesNote 装備条件・強化計画</Link>
        </nav>
        <nav className={styles.threadHistory} aria-label="保存したチャット">
          <h2>チャット履歴</h2>
          {threads.length === 0 ? <p className={styles.sidebarHint}>質問すると、ここに会話が保存されます。</p> : null}
          <ul>{threads.map((thread) => <li key={thread.id} className={activeId === thread.id && panel.kind === "chat" ? styles.threadActive : styles.threadItem}>
            <button type="button" className={styles.threadSelect} onClick={() => selectThread(thread.id)} title={thread.title}
              aria-current={activeId === thread.id && panel.kind === "chat" ? "true" : undefined}>
              <MessageSquare size={15} aria-hidden="true" /><span>{thread.title}</span>
            </button>
            <button type="button" className={styles.threadDelete} aria-label={`「${thread.title}」を削除`} onClick={() => deleteThread(thread.id)}><Trash2 size={14} /></button>
          </li>)}</ul>
        </nav>
        <p className={styles.sidebarHint}>会話はこのブラウザーに保存されます。サイトデータを削除すると消えます。</p>
      </aside>
      <div className={styles.workspaceMain} onClickCapture={openArticle}>
        <header className={styles.workspaceTopbar}>
          <span>{panel.kind === "chat" ? active?.title ?? "新しいチャット" : panel.kind === "search" ? "記事検索" : "記事を読む"}</span>
          {panel.kind === "article" ? <button type="button" className={styles.clearButton} onClick={showSearch}>検索結果に戻る</button> : null}
        </header>
        {storageError ? <p className={styles.storageNotice} role="alert">{storageError}</p> : null}
        <div hidden={panel.kind !== "chat"} className={styles.chatPanel}>
          {ready ? <BffAsk key={activeId} initialTurns={active?.turns} onTurnsChange={changeTurns} visible={panel.kind === "chat"} /> : <p className={styles.empty}>会話を読み込んでいます…</p>}
        </div>
        <div hidden={panel.kind !== "search"} className={styles.workspaceContent}>
          <BffExplorer sidebarTarget={searchTarget} onSearchStart={showSearch} />
        </div>
        {panel.kind === "article" ? <div className={styles.workspaceContent} key={`${panel.type}/${panel.slug}`}>
          <BffArticle type={panel.type} slug={panel.slug} />
        </div> : null}
      </div>
    </div>
  );
}
