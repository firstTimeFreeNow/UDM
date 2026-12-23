package main

import (
	"context"
	"errors"
	"log"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/appsscript"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/cache"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/firebase"
	talewikigemini "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/gemini/talewiki"
	httpadapter "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/http"
	talewikihttp "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/http/talewiki"
	talewikipg "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/postgres/talewiki"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/application"
	talewikiapp "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/config"
)

func main() {
	slog.SetDefault(slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{
		ReplaceAttr: func(groups []string, attr slog.Attr) slog.Attr {
			if len(groups) == 0 && attr.Key == slog.LevelKey {
				attr.Key = "severity"
			}
			return attr
		},
	})))
	cfg := config.Config{Project: os.Getenv("UDM_FIREBASE_PROJECT_ID"), SharedSecret: os.Getenv("UDM_BFF_SHARED_SECRET"), UpstreamURL: os.Getenv("AF_EXEC_URL")}
	for _, origin := range strings.Split(os.Getenv("UDM_ALLOWED_ORIGINS"), ",") {
		if v := strings.TrimSpace(origin); v != "" {
			cfg.Origins = append(cfg.Origins, v)
		}
	}
	if e := cfg.Validate(); e != nil {
		log.Fatal("BFF configuration is incomplete or invalid")
	}
	client := &http.Client{Timeout: 26 * time.Second, CheckRedirect: func(r *http.Request, via []*http.Request) error {
		if len(via) >= 10 || r.URL.Scheme != "https" || (r.URL.Host != "script.google.com" && r.URL.Host != "script.googleusercontent.com") {
			return errors.New("unexpected redirect")
		}
		return nil
	}}
	service := application.New(appsscript.New(cfg, client), cache.New(), time.Now)
	verifier := firebase.New(cfg.Project, client, time.Now)
	handler := httpadapter.New(cfg.Origins, service, verifier.Verify, taleWikiHandler(verifier))
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}
	server := &http.Server{Addr: net.JoinHostPort("", port), Handler: handler, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 60 * time.Second, IdleTimeout: 60 * time.Second, MaxHeaderBytes: 32 * 1024}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	go func() {
		<-ctx.Done()
		shutdown, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		_ = server.Shutdown(shutdown)
	}()
	log.Print("BFF listening")
	if e := server.ListenAndServe(); e != nil && e != http.ErrServerClosed {
		log.Fatal("BFF server stopped unexpectedly")
	}
}

// taleWikiHandler builds the optional TaleWiki module. When it is disabled
// or misconfigured the module answers 503 and the rest of the BFF keeps
// working. Configuration values are never logged.
func taleWikiHandler(verifier interface {
	VerifyWithProvider(context.Context, string) (string, string, error)
}) *talewikihttp.Handler {
	cfg, ok := config.LoadTaleWiki(os.Getenv)
	if !ok {
		log.Print("TaleWiki configuration is invalid; module disabled")
		cfg.Enabled = false
		return talewikihttp.New(talewikiapp.New(cfg.Options(), nil, nil, verifier.VerifyWithProvider))
	}
	if !cfg.Active() {
		return talewikihttp.New(talewikiapp.New(cfg.Options(), nil, nil, verifier.VerifyWithProvider))
	}
	store, err := talewikipg.NewPGStore(context.Background(), cfg.DatabaseURL)
	if err != nil {
		log.Print("TaleWiki database configuration is invalid; module disabled")
		cfg.Enabled = false
		return talewikihttp.New(talewikiapp.New(cfg.Options(), nil, nil, verifier.VerifyWithProvider))
	}
	var gen talewikiapp.Generator
	if cfg.GeminiAPIKey != "" {
		gen = talewikigemini.NewGeminiClient(cfg.GeminiAPIKey, cfg.GeminiModel, cfg.EmbeddingModel,
			&http.Client{Timeout: 55 * time.Second})
	}
	extractor, _ := gen.(talewikiapp.CalculationExtractor)
	return talewikihttp.New(talewikiapp.New(cfg.Options(), store, gen, verifier.VerifyWithProvider).WithCalculations(store).WithCalculationChat(store, extractor))
}
