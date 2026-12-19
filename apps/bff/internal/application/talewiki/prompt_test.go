package talewiki

import "testing"

func TestParseMissingInputs(t *testing.T) {
	got := ParseMissingInputs("\n[{\"id\":\"mr\",\"label\":\"MR\",\"inputType\":\"number\"}," +
		"{\"id\":\"\",\"label\":\"x\",\"inputType\":\"number\"}," +
		"{\"id\":\"y\",\"label\":\"y\",\"inputType\":\"bogus\"}]\n```")
	if len(got) != 1 || got[0].ID != "mr" {
		t.Fatalf("parse: %+v", got)
	}
	if ParseMissingInputs("no json here") != nil {
		t.Fatal("expected nil for garbage")
	}
}
