"use client";

// 実体・装備アイコン。大きさは周囲の文字に合わせる（em基準）ため、
// 本文では小さく、見出しでは大きくなる。画像が無い実体では何も出さず、
// レイアウトも崩れない。読み込みに失敗した場合も同様に消える。

import { useState } from "react";
import { entityImageSrc } from "../../lib/talewiki/image.ts";

export default function EntityIcon({
  image,
  alt = "",
}: {
  /** 配布パス（talewiki-data相対）。undefined ならアイコンなし */
  image?: string;
  alt?: string;
}) {
  const src = entityImageSrc(image);
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  if (!src || failedSrc === src) return null;
  return (
    // 配布画像は静的書き出し配下の小さいアイコンで、next/image の
    // 最適化対象にしない（basePath配下の相対配布のため素のimgを使う）。
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={alt}
      aria-hidden={alt ? undefined : true}
      loading="lazy"
      onError={() => setFailedSrc(src)}
      style={{
        height: "1.2em",
        width: "auto",
        maxWidth: "2.4em",
        objectFit: "contain",
        verticalAlign: "-0.25em",
        marginRight: "0.3em",
        imageRendering: "pixelated",
      }}
    />
  );
}
