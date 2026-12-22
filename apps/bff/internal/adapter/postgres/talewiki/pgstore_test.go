package postgres

import (
	"testing"
	"time"
)

func TestUsageFrom(t *testing.T) {
	date := time.Date(2026, 12, 22, 0, 0, 0, 0, time.UTC)
	for _, tc := range []struct {
		name                              string
		role                              string
		askCount, userLimit               int
		globalCount, globalLimit          int
		wantDailyLimit, wantRemainingToday int
	}{
		{"general user under both caps", "user", 3, 100, 10, 300, 100, 97},
		{"global cap is the tighter bound", "user", 3, 100, 250, 300, 100, 50},
		{"at the per-user cap", "user", 100, 100, 150, 300, 100, 0},
		{"admin unlimited ignores both caps", "admin", 500, 0, 300, 300, 0, -1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got := usageFrom(tc.role, date, tc.askCount, tc.userLimit, tc.globalCount, tc.globalLimit)
			if got.DailyLimit != tc.wantDailyLimit || got.RemainingToday != tc.wantRemainingToday {
				t.Fatalf("usageFrom = limit %d remaining %d, want %d / %d",
					got.DailyLimit, got.RemainingToday, tc.wantDailyLimit, tc.wantRemainingToday)
			}
			if got.Role != tc.role || got.AskCount != tc.askCount || got.UsageDate != "2026-12-22" {
				t.Fatalf("unexpected usage: %+v", got.UsageData)
			}
		})
	}
}
