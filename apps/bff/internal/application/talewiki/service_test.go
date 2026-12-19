package talewiki

import (
	"context"
	"testing"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

type askStore struct {
	Store
	candidatesErr error
	reservations  int
}

func (s *askStore) ReserveAsk(context.Context, string, knowledge.Limits) (*knowledge.Usage, error) {
	s.reservations++
	return &knowledge.Usage{UsageData: knowledge.UsageData{RemainingToday: 19}}, nil
}
func (s *askStore) Candidates(context.Context, string, []float32, string, bool, int) ([]knowledge.Candidate, string, error) {
	return nil, "fixture-1", s.candidatesErr
}
func testService(store Store) *Service {
	return New(Options{Enabled: true, QuestionEnabled: true, AskRatePerMinute: 100}, store, nil, nil)
}

func TestAskSessionOwnsAndReleasesUserReservation(t *testing.T) {
	store := &askStore{}
	service := testService(store)
	ctx := context.Background()
	req := AskRequest{Question: "調合スキル"}
	session, err := service.PrepareAsk(ctx, "user-1", req)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = service.PrepareAsk(ctx, "user-1", req); knowledge.CodeOf(err) != "RATE_LIMITED" {
		t.Fatalf("concurrent ask: %v", err)
	}
	if store.reservations != 1 {
		t.Fatalf("reserved twice: %d", store.reservations)
	}
	var events []Event
	session.Stream(ctx, func(event Event) error { events = append(events, event); return nil })
	session.Close() // The transport may close a session after Stream returns.
	if len(events) != 4 || events[0].Type != "status" || events[1].Type != "sources" || events[3].Type != "done" || events[3].DatasetVersion != "fixture-1" {
		t.Fatalf("events: %+v", events)
	}
	next, err := service.PrepareAsk(ctx, "user-1", req)
	if err != nil {
		t.Fatalf("reservation not released: %v", err)
	}
	next.Close()
}
func TestAskPreparationFailureReleasesUserReservation(t *testing.T) {
	store := &askStore{candidatesErr: knowledge.Fail("UPSTREAM_UNAVAILABLE")}
	service := testService(store)
	ctx := context.Background()
	req := AskRequest{Question: "調合スキル"}
	if _, err := service.PrepareAsk(ctx, "user-1", req); knowledge.CodeOf(err) != "UPSTREAM_UNAVAILABLE" {
		t.Fatalf("preparation: %v", err)
	}
	store.candidatesErr = nil
	session, err := service.PrepareAsk(ctx, "user-1", req)
	if err != nil {
		t.Fatalf("failed preparation retained reservation: %v", err)
	}
	session.Close()
}
