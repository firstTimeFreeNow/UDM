package config

import (
	"regexp"
	"strconv"
	"strings"
	"time"

	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

// TaleWiki holds the optional TaleWiki module configuration. The module is
// disabled unless Enabled is true and a database URL is present; in that
// state the TaleWiki endpoints answer 503 and the rest of the BFF is
// unaffected. Secret values (DatabaseURL, GeminiAPIKey) must only ever come
// from the environment / Secret Manager and are never logged.
type TaleWiki struct {
	CalculationEnabled          bool
	CalculationMaxContinuations int
	CalculationTTLMinutes       int
	CalculationMaxRandomTrials  int
	Enabled                     bool
	QuestionEnabled             bool
	DatabaseURL                 string
	GeminiAPIKey                string
	GeminiModel                 string
	EmbeddingModel              string
	GlobalDailyLimit            int
	UserDailyLimit              int
	TrustedDailyLimit           int
	// AdminDailyLimit of 0 means admins are unlimited: neither the
	// per-user cap nor the global daily cap applies to them.
	AdminDailyLimit     int
	SearchRatePerMinute int
	AskRatePerMinute    int
}

var modelPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`)

// LoadTaleWiki reads UDM_TALEWIKI_* settings through getenv. The second
// return value is false when a provided value is invalid; callers should
// then run with the module disabled rather than fail the whole BFF.
func LoadTaleWiki(getenv func(string) string) (TaleWiki, bool) {
	cfg := TaleWiki{
		CalculationMaxContinuations: usecase.DefaultCalculationMaxContinuations,
		CalculationTTLMinutes:       usecase.DefaultCalculationTTLMinutes,
		CalculationMaxRandomTrials:  usecase.DefaultCalculationMaxRandomTrials,
		QuestionEnabled:             true,
		GeminiModel:                 "gemini-3.5-flash-lite",
		EmbeddingModel:              "gemini-embedding-001",
		GlobalDailyLimit:            300,
		UserDailyLimit:              100,
		TrustedDailyLimit:           100,
		AdminDailyLimit:             0,
		SearchRatePerMinute:         60,
		AskRatePerMinute:            3,
	}
	ok := true
	boolean := func(name string, dst *bool) {
		switch strings.ToLower(strings.TrimSpace(getenv(name))) {
		case "":
		case "true", "1":
			*dst = true
		case "false", "0":
			*dst = false
		default:
			ok = false
		}
	}
	integer := func(name string, dst *int, min, max int) {
		v := strings.TrimSpace(getenv(name))
		if v == "" {
			return
		}
		n, err := strconv.Atoi(v)
		if err != nil || n < min || n > max {
			ok = false
			return
		}
		*dst = n
	}
	boolean("UDM_TALEWIKI_ENABLED", &cfg.Enabled)
	boolean("UDM_TALEWIKI_QUESTION_ENABLED", &cfg.QuestionEnabled)
	boolean("UDM_TALEWIKI_CALCULATION_ENABLED", &cfg.CalculationEnabled)
	integer("UDM_TALEWIKI_CALCULATION_MAX_CONTINUATIONS", &cfg.CalculationMaxContinuations, 1, 100)
	integer("UDM_TALEWIKI_CALCULATION_TTL_MINUTES", &cfg.CalculationTTLMinutes, 1, 1440)
	integer("UDM_TALEWIKI_CALCULATION_MAX_RANDOM_TRIALS", &cfg.CalculationMaxRandomTrials, 1, 1000000)
	cfg.DatabaseURL = strings.TrimSpace(getenv("UDM_TALEWIKI_DATABASE_URL"))
	cfg.GeminiAPIKey = strings.TrimSpace(getenv("UDM_TALEWIKI_GEMINI_API_KEY"))
	if v := strings.TrimSpace(getenv("UDM_TALEWIKI_GEMINI_MODEL")); v != "" {
		cfg.GeminiModel = v
	}
	if v := strings.TrimSpace(getenv("UDM_TALEWIKI_EMBEDDING_MODEL")); v != "" {
		cfg.EmbeddingModel = v
	}
	if !modelPattern.MatchString(cfg.GeminiModel) || !modelPattern.MatchString(cfg.EmbeddingModel) {
		ok = false
	}
	integer("UDM_TALEWIKI_GLOBAL_DAILY_LIMIT", &cfg.GlobalDailyLimit, 1, 100000)
	integer("UDM_TALEWIKI_USER_DAILY_LIMIT", &cfg.UserDailyLimit, 1, 100000)
	integer("UDM_TALEWIKI_TRUSTED_DAILY_LIMIT", &cfg.TrustedDailyLimit, 1, 100000)
	integer("UDM_TALEWIKI_ADMIN_DAILY_LIMIT", &cfg.AdminDailyLimit, 0, 100000)
	integer("UDM_TALEWIKI_SEARCH_RATE_PER_MINUTE", &cfg.SearchRatePerMinute, 1, 100000)
	integer("UDM_TALEWIKI_ASK_RATE_PER_MINUTE", &cfg.AskRatePerMinute, 1, 1000)
	return cfg, ok
}

// Active reports whether the module can serve requests at all.
func (c TaleWiki) Active() bool { return c.Enabled && c.DatabaseURL != "" }

// Options excludes database credentials and API keys from application policy.
func (c TaleWiki) Options() usecase.Options {
	return usecase.Options{
		CalculationEnabled: c.CalculationEnabled, CalculationMaxContinuations: c.CalculationMaxContinuations,
		CalculationTTL: time.Duration(c.CalculationTTLMinutes) * time.Minute, CalculationMaxRandomTrials: c.CalculationMaxRandomTrials,
		Enabled: c.Active(), QuestionEnabled: c.QuestionEnabled, GeminiModel: c.GeminiModel, EmbeddingModel: c.EmbeddingModel,
		Limits:              knowledge.Limits{UserDaily: c.UserDailyLimit, TrustedDaily: c.TrustedDailyLimit, AdminDaily: c.AdminDailyLimit, GlobalDaily: c.GlobalDailyLimit},
		SearchRatePerMinute: c.SearchRatePerMinute, AskRatePerMinute: c.AskRatePerMinute,
	}
}
