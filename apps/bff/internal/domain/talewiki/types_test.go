package talewiki

import (
	"encoding/json"
	"sort"
	"testing"
)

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

func TestSanitizeImagePath(t *testing.T) {
	for _, ok := range []string{"images/item/herb.png", "images/skill/chogo.gif"} {
		if got := SanitizeImagePath(ok); got != ok {
			t.Fatalf("keep %q: got %q", ok, got)
		}
	}
	for _, bad := range []string{
		"", "https://example.com/x.png", "//example.com/x.png",
		"/UDM/talewiki-data/images/item/herb.png", "../secret.png",
		"images/../secret.png", "images//herb.png", "images/herb .png",
		`images\herb.png`, `images/"herb".png`,
	} {
		if got := SanitizeImagePath(bad); got != "" {
			t.Fatalf("drop %q: got %q", bad, got)
		}
	}
}

func TestDocumentEntityIDs(t *testing.T) {
	doc := json.RawMessage(`{"schemaVersion":1,"sections":[{"heading":"材料","blocks":[
		{"type":"entity_ref","entityId":"item:herb"},
		{"type":"entity_ref","entityIds":["item:herb","monster:slime"]},
		{"type":"paragraph","segments":[{"type":"entity_ref","entityId":"skill:chogo"}]}
	]}]}`)
	ids := DocumentEntityIDs(doc)
	sort.Strings(ids)
	want := []string{"item:herb", "monster:slime", "skill:chogo"}
	if len(ids) != len(want) {
		t.Fatalf("ids: %v", ids)
	}
	for i := range want {
		if ids[i] != want[i] {
			t.Fatalf("ids: %v want %v", ids, want)
		}
	}
	if got := DocumentEntityIDs(json.RawMessage(`not json`)); got != nil {
		t.Fatalf("invalid document: %v", got)
	}
}

func TestEntityRefImageJSONOmittedWhenEmpty(t *testing.T) {
	raw, err := json.Marshal(EntityRef{ID: "item:herb", Categories: []string{}})
	if err != nil {
		t.Fatal(err)
	}
	if string(raw) == "" || json.Valid(raw) == false {
		t.Fatalf("marshal: %s", raw)
	}
	var decoded map[string]any
	if err := json.Unmarshal(raw, &decoded); err != nil {
		t.Fatal(err)
	}
	if _, present := decoded["image"]; present {
		t.Fatalf("empty image must be omitted: %s", raw)
	}
	raw, err = json.Marshal(EntityRef{ID: "item:herb", Categories: []string{}, Image: "images/item/herb.png"})
	if err != nil {
		t.Fatal(err)
	}
	decoded = nil
	if err := json.Unmarshal(raw, &decoded); err != nil {
		t.Fatal(err)
	}
	if decoded["image"] != "images/item/herb.png" {
		t.Fatalf("image field: %s", raw)
	}
}
