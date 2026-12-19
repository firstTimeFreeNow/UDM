package talewiki

import "testing"

func TestNormalizeAndHistoryDetection(t *testing.T) {
	if got := Normalize(" 調合 スキル！ＡＢＣ "); got != "調合スキルabc" {
		t.Fatalf("normalize: %q", got)
	}
	if got := Normalize("ルーンの原石"); got != "ルーンの原石" {
		t.Fatalf("katakana preserved: %q", got)
	}
	if !WantsHistory("旧仕様ではどうでしたか") || WantsHistory("調合スキルの上げ方") {
		t.Fatal("history detection wrong")
	}
}
