import type { Metadata } from "next";
import TaleWikiView from "@/components/talewiki/TaleWikiView";

export const metadata: Metadata = {
  title: "TaleWiki 記事",
  description: "TaleWikiクロールデータの記事表示",
  robots: { index: false, follow: false },
};

export default TaleWikiView;
