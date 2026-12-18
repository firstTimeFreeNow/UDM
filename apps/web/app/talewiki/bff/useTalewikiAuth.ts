"use client";

// 質問機能だけに使う Google ログイン。既存の Firebase 設定・認証インスタンス
// （lib/afetiria/firebase）を再利用し、検索・閲覧では読み込まない。
// このフックは質問セクション（BffAsk）からだけ呼ぶこと。

import { useCallback, useEffect, useRef, useState } from "react";
import type { Auth, User } from "firebase/auth";

export type TalewikiAuth = {
  /** 認証状態の確認が終わったか */
  ready: boolean;
  user: User | null;
  busy: boolean;
  error: string | null;
  login: () => Promise<void>;
  logout: () => Promise<void>;
  getIdToken: () => Promise<string>;
};

function authErrorMessage(error: unknown): string {
  const code = (error as { code?: string })?.code;
  const messages: Record<string, string> = {
    "auth/popup-closed-by-user": "Googleログインをキャンセルしました。",
    "auth/popup-blocked": "ブラウザーのポップアップを許可してください。",
    "auth/unauthorized-domain":
      "このサイトからのログインは現在利用できません。管理者に確認してください。",
    "auth/too-many-requests": "少し待ってからログインしてください。",
    "auth/network-request-failed":
      "通信できませんでした。接続を確認して、もう一度お試しください。",
  };
  return (
    messages[code ?? ""] ??
    "ログインを完了できませんでした。接続と設定を確認してください。"
  );
}

export function useTalewikiAuth(): TalewikiAuth {
  const [ready, setReady] = useState(false);
  const [user, setUser] = useState<User | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const authRef = useRef<Auth | null>(null);
  const userRef = useRef<User | null>(null);

  useEffect(() => {
    let active = true;
    let unsubscribe = () => {};
    (async () => {
      try {
        const [{ getServiceAuth }, { onAuthStateChanged }] = await Promise.all([
          import("@/lib/afetiria/firebase"),
          import("firebase/auth"),
        ]);
        const auth = await getServiceAuth();
        if (!active) return;
        authRef.current = auth;
        unsubscribe = onAuthStateChanged(
          auth,
          (nextUser) => {
            if (!active) return;
            userRef.current = nextUser;
            setUser(nextUser);
            setReady(true);
          },
          () => {
            if (!active) return;
            setError("ログイン状態を確認できませんでした。");
            setReady(true);
          },
        );
      } catch {
        if (!active) return;
        setError(
          "ログインの準備ができていません。検索と閲覧はそのまま使えます。",
        );
        setReady(true);
      }
    })();
    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  const login = useCallback(async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const auth = authRef.current;
      if (!auth) throw new Error("CONFIG_REQUIRED");
      const { GoogleAuthProvider, signInWithPopup } = await import(
        "firebase/auth"
      );
      const provider = new GoogleAuthProvider();
      provider.setCustomParameters({ prompt: "select_account" });
      await signInWithPopup(auth, provider);
    } catch (loginError) {
      setError(authErrorMessage(loginError));
    } finally {
      setBusy(false);
    }
  }, [busy]);

  const logout = useCallback(async () => {
    if (busy || !authRef.current) return;
    setBusy(true);
    setError(null);
    try {
      const { signOut } = await import("firebase/auth");
      await signOut(authRef.current);
    } catch (logoutError) {
      setError(authErrorMessage(logoutError));
    } finally {
      setBusy(false);
    }
  }, [busy]);

  const getIdToken = useCallback(async () => {
    const current = userRef.current;
    if (!current) throw new Error("AUTH_REQUIRED");
    return current.getIdToken();
  }, []);

  return { ready, user, busy, error, login, logout, getIdToken };
}
