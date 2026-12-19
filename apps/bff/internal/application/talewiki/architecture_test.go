package talewiki

import (
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

func TestInnerLayersDoNotDependOnAdapters(t *testing.T) {
	for _, layer := range []string{"domain", "application"} {
		directory := filepath.Join("..", "..", layer, "talewiki")
		entries, err := os.ReadDir(directory)
		if err != nil {
			t.Fatal(err)
		}
		for _, entry := range entries {
			if !strings.HasSuffix(entry.Name(), ".go") || strings.HasSuffix(entry.Name(), "_test.go") {
				continue
			}
			path := filepath.Join(directory, entry.Name())
			file, err := parser.ParseFile(token.NewFileSet(), path, nil, parser.ImportsOnly)
			if err != nil {
				t.Fatal(err)
			}
			for _, spec := range file.Imports {
				imported, err := strconv.Unquote(spec.Path.Value)
				if err != nil {
					t.Fatal(err)
				}
				if strings.Contains(imported, "/internal/adapter/") || strings.Contains(imported, "/internal/config") || imported == "net/http" || imported == "database/sql" || strings.HasPrefix(imported, "github.com/jackc/") || (layer == "domain" && strings.Contains(imported, "/internal/application")) {
					t.Errorf("%s must not depend on %s", path, imported)
				}
			}
		}
	}
}
