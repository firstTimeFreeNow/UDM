import type { Metadata } from "next";
import { Planner } from "@/components/talewiki/planner/planner";
export const metadata: Metadata = {
  title: "装備条件・強化計画 | TalesNote",
  description: "TalesNoteの装備一式・予算・期間の強化計画",
  robots: { index: false, follow: false },
};
export default function TalesNotePlannerPage() {
  return <Planner />;
}
