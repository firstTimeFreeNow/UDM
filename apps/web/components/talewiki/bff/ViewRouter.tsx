"use client";

// /talewiki/view/ の振り分け。
// - 従来リンク（?p=...）はフラグの状態によらず従来表示で開く（既存リンクを壊さない）
// - BFFモードで ?type=...&slug=... のときだけBFFビューを開く
// - フラグOFFでは常に従来表示

import { useSearchParams } from "next/navigation";
import ArticleView from "../legacy/ArticleView";
import BffView from "./BffView";
import { isBffEnabled } from "../../../lib/talewiki/bff/client";

export default function ViewRouter() {
  const searchParams = useSearchParams();
  const hasLegacyId = Boolean(searchParams.get("p"));
  const hasBffTarget = Boolean(
    searchParams.get("type") && searchParams.get("slug"),
  );
  if (isBffEnabled() && hasBffTarget && !hasLegacyId) {
    return <BffView />;
  }
  return <ArticleView />;
}
