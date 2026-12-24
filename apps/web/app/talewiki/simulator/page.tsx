import type { Metadata } from "next";
import SimulatorWorkspace from "@/components/talewiki/calc/SimulatorWorkspace";

export const metadata: Metadata = {
  title: "シミュレータ | TaleWiki",
  description: "日本版定義に基づく計算機・シミュレータ",
  robots: { index: false, follow: false },
};

export default SimulatorWorkspace;
