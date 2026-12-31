package talewiki

import (
	"strings"
	"unicode/utf8"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

type AskRequest struct {
	ContinuationToken string                  `json:"continuationToken,omitempty"`
	Question          string                  `json:"question"`
	History           []knowledge.HistoryItem `json:"history"`
	Inputs            map[string]any          `json:"inputs"`
}

func (req *AskRequest) validate() bool {
	if len(req.ContinuationToken) > 16384 {
		return false
	}
	req.Question = strings.TrimSpace(req.Question)
	if req.Question == "" || utf8.RuneCountInString(req.Question) > 1000 {
		return false
	}
	if len(req.History) > 6 {
		return false
	}
	total := 0
	for _, item := range req.History {
		if item.Role != "user" && item.Role != "assistant" {
			return false
		}
		if utf8.RuneCountInString(item.Text) > 4000 {
			return false
		}
		total += utf8.RuneCountInString(item.Text)
	}
	if total > 12000 || len(req.Inputs) > 20 {
		return false
	}
	for key, value := range req.Inputs {
		if key == "" || len(key) > 64 {
			return false
		}
		switch v := value.(type) {
		case string:
			if utf8.RuneCountInString(v) > 200 {
				return false
			}
		case []any:
			// Repeated string input. An empty array is an explicitly
			// empty repeated field and must pass validation.
			if len(v) > 20 {
				return false
			}
			for _, item := range v {
				text, ok := item.(string)
				if !ok || utf8.RuneCountInString(text) > 200 {
					return false
				}
			}
		case float64, bool:
		default:
			return false
		}
	}
	return true
}

type Event struct {
	ContinuationToken string                       `json:"continuationToken,omitempty"`
	Calculation       *knowledge.CalculationResult `json:"calculation,omitempty"`
	Type              string                       `json:"type"`
	Status            string                       `json:"status,omitempty"`
	Sources           []knowledge.EntityRef        `json:"sources,omitempty"`
	Text              string                       `json:"text,omitempty"`
	MissingInputs     []knowledge.MissingInput     `json:"missingInputs,omitempty"`
	DatasetVersion    string                       `json:"datasetVersion,omitempty"`
	Model             string                       `json:"model,omitempty"`
	RemainingToday    *int                         `json:"remainingToday,omitempty"`
	ErrorCode         string                       `json:"errorCode,omitempty"`
	Message           string                       `json:"message,omitempty"`
}

type FeedbackRequest struct {
	Rating             string   `json:"rating"`
	Category           *string  `json:"category"`
	Comment            *string  `json:"comment"`
	CandidateEntityIDs []string `json:"candidateEntityIds"`
	DatasetVersion     string   `json:"datasetVersion"`
	Model              string   `json:"model"`
	IncludedQuestion   *string  `json:"includedQuestion"`
	IncludedAnswer     *string  `json:"includedAnswer"`
}
