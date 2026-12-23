package config

import "testing"

func TestCalculationPolicyDefaultsAndOverrides(t *testing.T) {
	cfg, ok := LoadTaleWiki(func(string) string { return "" })
	if !ok || cfg.CalculationEnabled || cfg.CalculationMaxContinuations != 10 || cfg.CalculationTTLMinutes != 60 || cfg.CalculationMaxRandomTrials != 10000 {
		t.Fatal(cfg, ok)
	}
	values := map[string]string{"UDM_TALEWIKI_CALCULATION_ENABLED": "true", "UDM_TALEWIKI_CALCULATION_MAX_CONTINUATIONS": "2", "UDM_TALEWIKI_CALCULATION_TTL_MINUTES": "5", "UDM_TALEWIKI_CALCULATION_MAX_RANDOM_TRIALS": "100"}
	cfg, ok = LoadTaleWiki(func(key string) string { return values[key] })
	if !ok || !cfg.CalculationEnabled || cfg.Options().CalculationMaxContinuations != 2 || cfg.Options().CalculationTTL.Minutes() != 5 || cfg.CalculationMaxRandomTrials != 100 {
		t.Fatal(cfg, ok)
	}
	for _, key := range []string{"UDM_TALEWIKI_CALCULATION_MAX_CONTINUATIONS", "UDM_TALEWIKI_CALCULATION_TTL_MINUTES", "UDM_TALEWIKI_CALCULATION_MAX_RANDOM_TRIALS"} {
		if _, ok := LoadTaleWiki(func(name string) string {
			if name == key {
				return "0"
			}
			return ""
		}); ok {
			t.Fatal("accepted zero", key)
		}
	}
}

func TestLoadTaleWikiDefaults(t *testing.T) {
	cfg, ok := LoadTaleWiki(func(string) string { return "" })
	if !ok || cfg.Enabled || cfg.Active() {
		t.Fatalf("defaults should be disabled: %+v ok=%v", cfg, ok)
	}
	if cfg.GeminiModel != "gemini-3.5-flash-lite" || cfg.EmbeddingModel != "gemini-embedding-001" ||
		cfg.GlobalDailyLimit != 300 || cfg.UserDailyLimit != 100 || cfg.TrustedDailyLimit != 100 ||
		cfg.AdminDailyLimit != 0 ||
		!cfg.QuestionEnabled {
		t.Fatalf("unexpected defaults: %+v", cfg)
	}
}

func TestLoadTaleWikiEmptyModelsUseDefaults(t *testing.T) {
	cfg, ok := LoadTaleWiki(func(k string) string {
		return map[string]string{
			"UDM_TALEWIKI_GEMINI_MODEL":    "   ",
			"UDM_TALEWIKI_EMBEDDING_MODEL": "",
		}[k]
	})
	if !ok || cfg.GeminiModel != "gemini-3.5-flash-lite" ||
		cfg.EmbeddingModel != "gemini-embedding-001" {
		t.Fatalf("empty models should use defaults: %+v ok=%v", cfg, ok)
	}
}

func TestLoadTaleWikiInvalid(t *testing.T) {
	for name, env := range map[string]map[string]string{
		"bool":  {"UDM_TALEWIKI_ENABLED": "yes"},
		"limit": {"UDM_TALEWIKI_GLOBAL_DAILY_LIMIT": "-1"},
		"model": {"UDM_TALEWIKI_GEMINI_MODEL": "../evil"},
	} {
		cfg, ok := LoadTaleWiki(func(k string) string { return env[k] })
		if ok {
			t.Fatalf("%s: expected invalid, got %+v", name, cfg)
		}
	}
	cfg, ok := LoadTaleWiki(func(k string) string {
		return map[string]string{
			"UDM_TALEWIKI_ENABLED":          "true",
			"UDM_TALEWIKI_DATABASE_URL":     "postgres://fixture.invalid/db",
			"UDM_TALEWIKI_QUESTION_ENABLED": "false",
		}[k]
	})
	if !ok || !cfg.Active() || cfg.QuestionEnabled {
		t.Fatalf("enabled config: %+v ok=%v", cfg, ok)
	}
}
