package gemini

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/observability"
	"io"
	"log/slog"
	"math"
	"net/http"
	"strings"
	"time"

	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

const defaultGeminiBaseURL = "https://generativelanguage.googleapis.com/v1beta"

type GeminiClient struct {
	apiKey         string
	model          string
	embeddingModel string
	baseURL        string
	client         *http.Client
}

func NewGeminiClient(apiKey, model, embeddingModel string, client *http.Client) *GeminiClient {
	if client == nil {
		client = &http.Client{}
	}
	return &GeminiClient{
		apiKey: apiKey, model: model, embeddingModel: embeddingModel,
		baseURL: defaultGeminiBaseURL, client: client,
	}
}

func (g *GeminiClient) post(ctx context.Context, path string, body any) (*http.Response, error) {
	raw, err := json.Marshal(body)
	if err != nil {
		return nil, geminiFailure(ctx)
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, g.baseURL+path, bytes.NewReader(raw))
	if err != nil {
		return nil, geminiFailure(ctx)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("x-goog-api-key", g.apiKey)
	resp, err := g.client.Do(req)
	if err != nil {
		return nil, geminiFailure(ctx)
	}
	if resp.StatusCode != http.StatusOK {
		raw, _ := io.ReadAll(io.LimitReader(resp.Body, 8192))
		resp.Body.Close()
		// Upstream text may echo input or credentials. Keep only an
		// allowlisted status, HTTP code and correlation ID in logs.
		slog.ErrorContext(ctx, "Gemini HTTP request failed", "component", "bff",
			"operation", "gemini.post", "requestId", observability.RequestID(ctx),
			"upstreamHttpStatus", resp.StatusCode, "upstreamStatus", geminiErrorStatus(raw))
		return nil, geminiFailure(ctx)
	}
	return resp, nil
}

func geminiErrorStatus(raw []byte) string {
	var parsed struct {
		Error struct {
			Status string `json:"status"`
		} `json:"error"`
	}
	if json.Unmarshal(raw, &parsed) != nil {
		return "UNKNOWN"
	}
	switch parsed.Error.Status {
	case "INVALID_ARGUMENT", "FAILED_PRECONDITION", "OUT_OF_RANGE", "UNAUTHENTICATED",
		"PERMISSION_DENIED", "NOT_FOUND", "ALREADY_EXISTS", "ABORTED", "RESOURCE_EXHAUSTED",
		"CANCELLED", "DATA_LOSS", "UNKNOWN", "INTERNAL", "UNAVAILABLE", "DEADLINE_EXCEEDED", "UNIMPLEMENTED":
		return parsed.Error.Status
	default:
		return "UNKNOWN"
	}
}

func geminiFailure(ctx context.Context) error {
	observability.Failure(ctx, "bff", "gemini", "UPSTREAM_UNAVAILABLE", "")
	return knowledge.Fail("UPSTREAM_UNAVAILABLE")
}

// Embed returns a 768-dimension question embedding.
func (g *GeminiClient) Embed(ctx context.Context, text string) ([]float32, error) {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	resp, err := g.post(ctx, "/models/"+g.embeddingModel+":embedContent", map[string]any{
		"model":   "models/" + g.embeddingModel,
		"content": map[string]any{"parts": []any{map[string]any{"text": text}}},
		// Both spellings: the API has ignored embedContentConfig alone
		// and returned the model's full 3072 dimensions.
		"taskType":             "RETRIEVAL_QUERY",
		"outputDimensionality": 768,
		"embedContentConfig": map[string]any{
			"taskType":             "RETRIEVAL_QUERY",
			"outputDimensionality": 768,
		},
	})
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	var out struct {
		Embedding struct {
			Values []float32 `json:"values"`
		} `json:"embedding"`
	}
	if json.NewDecoder(io.LimitReader(resp.Body, 4<<20)).Decode(&out) != nil ||
		len(out.Embedding.Values) < 768 {
		return nil, geminiFailure(ctx)
	}
	// Matryoshka truncation, matching ingest: the API may ignore the
	// requested output dimensionality. Keep the trained prefix and
	// renormalize so query and document vectors stay comparable.
	values := out.Embedding.Values[:768]
	var norm float64
	for _, v := range values {
		norm += float64(v) * float64(v)
	}
	norm = math.Sqrt(norm)
	if norm == 0 {
		return nil, geminiFailure(ctx)
	}
	for i := range values {
		values[i] = float32(float64(values[i]) / norm)
	}
	return values, nil
}

type geminiChunk struct {
	Candidates []struct {
		Content struct {
			Parts []struct {
				Text string `json:"text"`
			} `json:"parts"`
		} `json:"content"`
	} `json:"candidates"`
	UsageMetadata *struct {
		PromptTokenCount     int `json:"promptTokenCount"`
		CandidatesTokenCount int `json:"candidatesTokenCount"`
	} `json:"usageMetadata"`
}

// Generate streams via streamGenerateContent (SSE). If the upstream does
// not stream, the same parser still delivers the single payload as one
// delta.
func (g *GeminiClient) Generate(ctx context.Context, system string, history []knowledge.HistoryItem, prompt string, onDelta func(string) error) (int, int, error) {
	ctx, cancel := context.WithTimeout(ctx, 50*time.Second)
	defer cancel()
	contents := make([]any, 0, len(history)+1)
	for _, h := range history {
		role := "user"
		if h.Role == "assistant" {
			role = "model"
		}
		contents = append(contents, map[string]any{
			"role":  role,
			"parts": []any{map[string]any{"text": h.Text}},
		})
	}
	contents = append(contents, map[string]any{
		"role":  "user",
		"parts": []any{map[string]any{"text": prompt}},
	})
	resp, err := g.post(ctx, "/models/"+g.model+":streamGenerateContent?alt=sse", map[string]any{
		"systemInstruction": map[string]any{"parts": []any{map[string]any{"text": system}}},
		"contents":          contents,
		"generationConfig": map[string]any{
			"temperature":     0.2,
			"maxOutputTokens": 2048,
		},
	})
	if err != nil {
		return 0, 0, err
	}
	defer resp.Body.Close()
	inputTokens, outputTokens := 0, 0
	delivered := false
	scanner := bufio.NewScanner(io.LimitReader(resp.Body, 4<<20))
	scanner.Buffer(make([]byte, 64*1024), 1<<20)
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if !strings.HasPrefix(line, "data:") {
			continue
		}
		payload := strings.TrimSpace(strings.TrimPrefix(line, "data:"))
		if payload == "" || payload == "[DONE]" {
			continue
		}
		var chunk geminiChunk
		if json.Unmarshal([]byte(payload), &chunk) != nil {
			continue
		}
		if chunk.UsageMetadata != nil {
			inputTokens = chunk.UsageMetadata.PromptTokenCount
			outputTokens = chunk.UsageMetadata.CandidatesTokenCount
		}
		for _, cand := range chunk.Candidates {
			for _, part := range cand.Content.Parts {
				if part.Text == "" {
					continue
				}
				delivered = true
				if err := onDelta(part.Text); err != nil {
					return inputTokens, outputTokens, err
				}
			}
		}
	}
	if scanner.Err() != nil || !delivered {
		return inputTokens, outputTokens, geminiFailure(ctx)
	}
	return inputTokens, outputTokens, nil
}

var _ usecase.Generator = (*GeminiClient)(nil)
