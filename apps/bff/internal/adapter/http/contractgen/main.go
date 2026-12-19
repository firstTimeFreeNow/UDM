// Command contractgen derives the legacy action mapping from the OpenAPI operations.
package main

import (
	"encoding/json"
	"fmt"
	"go/format"
	"os"
	"sort"
	"strings"
)

type parameter struct {
	Name   string `json:"name"`
	In     string `json:"in"`
	Schema struct {
		Ref    string `json:"$ref"`
		Type   string `json:"type"`
		Format string `json:"format"`
	} `json:"schema"`
}

// goType mirrors the types oapi-codegen uses for path parameters in the
// generated ServerInterface.
func (p parameter) goType() string {
	if p.Schema.Ref != "" {
		parts := strings.Split(p.Schema.Ref, "/")
		return parts[len(parts)-1]
	}
	switch p.Schema.Type {
	case "integer":
		if p.Schema.Format == "int64" {
			return "int64"
		}
		return "int"
	case "number":
		if p.Schema.Format == "float" {
			return "float32"
		}
		return "float64"
	case "boolean":
		return "bool"
	default:
		return "string"
	}
}

func main() {
	raw, err := os.ReadFile(os.Args[1])
	must(err)
	var spec struct {
		Paths map[string]map[string]struct {
			OperationID string      `json:"operationId"`
			Action      string      `json:"x-udm-action"`
			View        string      `json:"x-udm-view"`
			Parameters  []parameter `json:"parameters"`
		} `json:"paths"`
	}
	must(json.Unmarshal(raw, &spec))
	var routes, methods []string
	for path, operations := range spec.Paths {
		for method, op := range operations {
			if op.Action != "" {
				routes = append(routes, fmt.Sprintf("%q: {Action: %q, View: %q},", strings.ToUpper(method)+" "+path, op.Action, op.View))
			}
			name := strings.ToUpper(op.OperationID[:1]) + op.OperationID[1:]
			// oapi-codegen passes path parameters as individual arguments
			// and query/header parameters as a <Operation>Params struct.
			var args []string
			hasParamsStruct := false
			for i, p := range op.Parameters {
				if p.In == "path" {
					args = append(args, fmt.Sprintf("p%d %s", i, p.goType()))
				} else {
					hasParamsStruct = true
				}
			}
			if hasParamsStruct {
				args = append(args, "_ "+name+"Params")
			}
			params := ""
			if len(args) > 0 {
				params = ", " + strings.Join(args, ", ")
			}
			body := "h.handleHTTP(w,r)"
			// Route TaleWiki through the same generated ServerInterface as every other API.
			endpoints := map[string]string{"talewikiSearch": "Search(w,r)", "talewikiView": "View(w,r,string(p0),p1)", "talewikiAsk": "Ask(w,r)", "talewikiUsage": "Usage(w,r)", "talewikiFeedback": "Feedback(w,r)"}
			if endpoint, ok := endpoints[op.OperationID]; ok {
				body = "h.serveTaleWiki(w,r,func(w http.ResponseWriter,r *http.Request){h.talewiki." + endpoint + "})"
			}
			methods = append(methods, fmt.Sprintf("func (h *APIHandler) %s(w http.ResponseWriter, r *http.Request%s) { %s }", name, params, body))
		}
	}
	sort.Strings(routes)
	sort.Strings(methods)
	code := "// Code generated from openapi.json; DO NOT EDIT.\npackage httpadapter\nimport \"net/http\"\nvar _ ServerInterface = (*APIHandler)(nil)\ntype operationInfo struct { Action, View string }\nvar operationCatalog = map[string]operationInfo{\n" + strings.Join(routes, "\n") + "\n}\n" + strings.Join(methods, "\n")
	out, err := format.Source([]byte(code))
	must(err)
	must(os.WriteFile("routes.gen.go", out, 0644))
}
func must(err error) {
	if err != nil {
		panic(err)
	}
}
