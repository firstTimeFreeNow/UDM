import type { ReactNode } from "react";
import localFont from "next/font/local";
import styles from "./talewiki.module.css";

const notoSans = localFont({
  src: "../../app/afetiria-extra/fonts/NotoSansJP-Variable.woff2",
  variable: "--tw-font",
  weight: "100 900",
  display: "swap",
  preload: false,
});

export default function TaleWikiLayout({ children }: { children: ReactNode }) {
  return (
    <div className={`${notoSans.variable} ${styles.page}`}>
      <div className={styles.shell}>{children}</div>
    </div>
  );
}
