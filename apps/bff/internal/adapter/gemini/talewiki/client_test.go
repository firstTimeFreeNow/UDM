package gemini

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/observability"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestGeminiClientAgainstFakeServer(t *testing.T) {
	var sawKey string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sawKey = r.Header.Get("x-goog-api-key")
		switch {
		case strings.HasSuffix(r.URL.Path, ":embedContent"):
			values := make([]float32, 768)
			values[0] = 1
			_ = json.NewEncoder(w).Encode(map[string]any{
				"embedding": map[string]any{"values": values}})
		case strings.HasSuffix(r.URL.Path, ":streamGenerateContent"):
			w.Header().Set("Content-Type", "text/event-stream")
			fmt.Fprint(w, "data: {\"candidates\":[{\"content\":{\"parts\":[{\"text\":\"こん\"}]}}]}\n\n")
			fmt.Fprint(w, "data: {\"candidates\":[{\"content\":{\"parts\":[{\"text\":\"にちは\"}]}}],\"usageMetadata\":{\"promptTokenCount\":10,\"candidatesTokenCount\":5}}\n\n")
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer server.Close()
	client := NewGeminiClient("fixture-key", "gemini-3.5-flash-lite", "gemini-embedding-001", server.Client())
	client.baseURL = server.URL
	emb, err := client.Embed(context.Background(), "調合")
	if err != nil || len(emb) != 768 {
		t.Fatalf("embed: %v len=%d", err, len(emb))
	}
	var answer strings.Builder
	in, out, err := client.Generate(context.Background(), "sys", nil, "q",
		func(s string) error { answer.WriteString(s); return nil })
	if err != nil || answer.String() != "こんにちは" || in != 10 || out != 5 {
		t.Fatalf("generate: %v %q %d %d", err, answer.String(), in, out)
	}
	if sawKey != "fixture-key" {
		t.Fatal("api key header not sent")
	}
}

func TestGeminiEmbedErrorLogsRedactedDetail(t *testing.T) {
	var payload map[string]any
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		_ = json.Unmarshal(raw, &payload)
		w.WriteHeader(http.StatusNotFound)
		fmt.Fprint(w, `{"error":{"code":404,"message":"model is not found for fixture-key","status":"NOT_FOUND"}}`)
	}))
	defer server.Close()
	var logs bytes.Buffer
	previous := slog.Default()
	slog.SetDefault(slog.New(slog.NewJSONHandler(&logs, nil)))
	defer slog.SetDefault(previous)
	client := NewGeminiClient("fixture-key", "gemini-3.5-flash-lite", "gemini-embedding-001", server.Client())
	client.baseURL = server.URL
	if _, err := client.Embed(observability.WithRequestID(context.Background(), "gemini-trace-123"), "調合"); err == nil ||
		err.Error() != "UPSTREAM_UNAVAILABLE" {
		t.Fatalf("embed error: %v", err)
	}
	if !strings.Contains(logs.String(), `"upstreamHttpStatus":404`) ||
		!strings.Contains(logs.String(), "NOT_FOUND") ||
		strings.Contains(logs.String(), "model is not found") ||
		!strings.Contains(logs.String(), "gemini-trace-123") ||
		!strings.Contains(logs.String(), `"stack"`) ||
		strings.Contains(logs.String(), "fixture-key") {
		t.Fatalf("log detail not redacted: %q", logs.String())
	}
	config, ok := payload["embedContentConfig"].(map[string]any)
	if !ok || config["taskType"] != "RETRIEVAL_QUERY" ||
		config["outputDimensionality"] != float64(768) {
		t.Fatalf("embed payload config: %#v", payload)
	}
}

func TestGeminiEmbedTruncatesOversizedVector(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		values := make([]float32, 3072)
		values[0], values[1] = 3, 4
		for i := 768; i < len(values); i++ {
			values[i] = 100
		}
		_ = json.NewEncoder(w).Encode(map[string]any{
			"embedding": map[string]any{"values": values}})
	}))
	defer server.Close()
	client := NewGeminiClient("fixture-key", "gemini-3.5-flash-lite", "gemini-embedding-001", server.Client())
	client.baseURL = server.URL
	emb, err := client.Embed(context.Background(), "調合")
	if err != nil || len(emb) != 768 {
		t.Fatalf("embed: %v len=%d", err, len(emb))
	}
	if emb[0] < 0.59 || emb[0] > 0.61 || emb[1] < 0.79 || emb[1] > 0.81 {
		t.Fatalf("truncated vector not renormalized: %v %v", emb[0], emb[1])
	}
}

func TestGeminiEmbedRejectsUndersizedVector(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(map[string]any{
			"embedding": map[string]any{"values": make([]float32, 100)}})
	}))
	defer server.Close()
	client := NewGeminiClient("fixture-key", "gemini-3.5-flash-lite", "gemini-embedding-001", server.Client())
	client.baseURL = server.URL
	if _, err := client.Embed(observability.WithRequestID(context.Background(), "gemini-trace-123"), "調合"); err == nil {
		t.Fatal("undersized embedding accepted")
	}
}
