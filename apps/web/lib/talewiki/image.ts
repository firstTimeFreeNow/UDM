// 実体・装備アイコンの配布パス解決。
// 画像本体は packed データと同じ talewiki-data 配下へ自前配布する。
// 保持する値は配布ルート相対パス（例 "images/item/herb.png"）だけで、
// 表示直前にここでURLへ変える。対応できない実体は値を持たず、
// アイコンなしで表示する。

export const TALEWIKI_DATA_BASE = "/UDM/talewiki-data/";

/**
 * 配布パスとして安全な相対パスだけを通す。絶対URL・スキーム・
 * 先頭スラッシュ・親ディレクトリ参照・空白や引用符を含む値は
 * 外部参照や逸脱になるため落とす（BFF側 SanitizeImagePath と同じ規則）。
 */
export function sanitizeImagePath(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  const path = value.trim();
  if (
    !path ||
    path.length > 512 ||
    path.startsWith("/") ||
    path.includes("://") ||
    path.includes("\\") ||
    /[\s"'<>]/.test(path)
  ) {
    return undefined;
  }
  if (path.split("/").some((segment) => !segment || segment === "." || segment === "..")) {
    return undefined;
  }
  return path;
}

/**
 * attributes.image / 装備マスタの image 値から配布パスを取り出す。
 * 文字列そのものと、レジストリ記録の { path } 形の両方を受ける。
 */
export function imagePathOf(value: unknown): string | undefined {
  if (typeof value === "string") return sanitizeImagePath(value);
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return sanitizeImagePath((value as { path?: unknown }).path);
  }
  return undefined;
}

/** 配布パスを表示用URLへ。画像が無ければ undefined（アイコンなし）。 */
export function entityImageSrc(image: string | undefined): string | undefined {
  const path = sanitizeImagePath(image);
  return path ? `${TALEWIKI_DATA_BASE}${path}` : undefined;
}
