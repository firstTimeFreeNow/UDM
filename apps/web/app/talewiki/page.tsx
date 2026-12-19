import type { Metadata } from "next";
import TaleWikiIndex from "@/components/talewiki/TaleWikiIndex";

export const metadata: Metadata = {
  title: "TaleWiki",
  description: "TaleWikiクロールデータを見やすく再構成した個人用ビューア",
  robots: { index: false, follow: false },
};

export default TaleWikiIndex;
