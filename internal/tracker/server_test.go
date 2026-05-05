package tracker

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestSubmissionLifecycle(t *testing.T) {
	server := NewServer(NewMemoryStore(), fixedS3Config())

	first := postJSON(
		t,
		server,
		"/api/v1/submission",
		map[string]any{"experiment": "exp1", "custom_field": map[string]any{"round": 1}},
	)
	if first.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", first.Code, first.Body.String())
	}
	var firstPayload map[string]any
	decodeResponse(t, first, &firstPayload)
	firstSubmission := firstPayload["submission"].(map[string]any)

	second := postJSON(
		t,
		server,
		"/api/v1/submission",
		map[string]any{
			"experiment":     "exp1",
			"parent_id_list": []string{firstSubmission["id"].(string)},
		},
	)
	if second.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", second.Code, second.Body.String())
	}

	children := getJSON(t, server, "/api/v1/submission/"+firstSubmission["id"].(string)+"/child?experiment=exp1")
	if children.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", children.Code, children.Body.String())
	}
	var childrenPayload map[string]any
	decodeResponse(t, children, &childrenPayload)
	childList := childrenPayload["child_list"].([]any)
	if len(childList) != 1 {
		t.Fatalf("child list len = %d, want 1", len(childList))
	}

	root := getJSON(t, server, "/api/v1/submission/root?experiment=exp1")
	var rootPayload map[string]any
	decodeResponse(t, root, &rootPayload)
	rootSubmission := rootPayload["submission"].(map[string]any)
	if rootSubmission["id"] != firstSubmission["id"] {
		t.Fatalf("root id = %v, want %v", rootSubmission["id"], firstSubmission["id"])
	}
}

func TestPresignedRoute(t *testing.T) {
	server := NewServer(NewMemoryStore(), fixedS3Config())
	resp := postJSON(
		t,
		server,
		"/api/v1/s3/presigned-url",
		map[string]any{"operation": "post", "blob_id": "blob-id"},
	)
	if resp.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", resp.Code, resp.Body.String())
	}

	var payload map[string]any
	decodeResponse(t, resp, &payload)
	if payload["operation"] != "post" {
		t.Fatalf("operation = %v", payload["operation"])
	}
	fields := payload["fields"].(map[string]any)
	if fields["key"] != "blob-id" {
		t.Fatalf("key field = %v", fields["key"])
	}
	if payload["presigned_post"] == nil {
		t.Fatal("missing presigned_post compatibility payload")
	}
}

func TestS3DoneUpdatesSubmissionState(t *testing.T) {
	server := NewServer(NewMemoryStore(), fixedS3Config())
	created := postJSON(t, server, "/api/v1/submission", map[string]any{"experiment": "exp1"})
	var createdPayload map[string]any
	decodeResponse(t, created, &createdPayload)
	submission := createdPayload["submission"].(map[string]any)

	done := postJSON(t, server, "/api/v1/s3", map[string]any{"blob_id": submission["blob_id"]})
	if done.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", done.Code, done.Body.String())
	}

	list := getJSON(t, server, "/api/v1/submission?experiment=exp1")
	var listPayload map[string]any
	decodeResponse(t, list, &listPayload)
	submissions := listPayload["submission_list"].([]any)
	if submissions[0].(map[string]any)["state"] != "uploaded" {
		t.Fatalf("state = %v", submissions[0].(map[string]any)["state"])
	}
}

func TestHealthzOptionsNotFoundAndMethodErrors(t *testing.T) {
	server := NewServer(NewMemoryStore(), fixedS3Config())

	health := httptest.NewRecorder()
	server.ServeHTTP(health, httptest.NewRequest(http.MethodGet, "/api/v1/healthz", nil))
	if health.Code != http.StatusOK {
		t.Fatalf("health status = %d, body = %s", health.Code, health.Body.String())
	}
	if health.Header().Get("Access-Control-Allow-Origin") != "*" {
		t.Fatalf("missing CORS header: %#v", health.Header())
	}

	options := httptest.NewRecorder()
	server.ServeHTTP(options, httptest.NewRequest(http.MethodOptions, "/api/v1/anything", nil))
	if options.Code != http.StatusNoContent {
		t.Fatalf("options status = %d", options.Code)
	}
	if options.Header().Get("Access-Control-Allow-Methods") == "" {
		t.Fatal("missing allowed methods header")
	}

	notFound := getJSON(t, server, "/api/v1/missing")
	if notFound.Code != http.StatusNotFound {
		t.Fatalf("not found status = %d", notFound.Code)
	}

	req := httptest.NewRequest(http.MethodPut, "/api/v1/submission?experiment=exp1", nil)
	addTrackerHeaders(req)
	methodNotAllowed := httptest.NewRecorder()
	server.ServeHTTP(methodNotAllowed, req)
	if methodNotAllowed.Code != http.StatusMethodNotAllowed {
		t.Fatalf("method status = %d, body = %s", methodNotAllowed.Code, methodNotAllowed.Body.String())
	}
}

func TestSubmissionValidationAndRelations(t *testing.T) {
	server := NewServer(NewMemoryStore(), fixedS3Config())

	missingHeaders := httptest.NewRecorder()
	server.ServeHTTP(missingHeaders, httptest.NewRequest(http.MethodPost, "/api/v1/submission", bytes.NewReader([]byte(`{}`))))
	if missingHeaders.Code != http.StatusBadRequest {
		t.Fatalf("missing header status = %d", missingHeaders.Code)
	}

	missingExperiment := postJSON(t, server, "/api/v1/submission", map[string]any{})
	if missingExperiment.Code != http.StatusBadRequest {
		t.Fatalf("missing experiment status = %d", missingExperiment.Code)
	}

	first := postJSON(
		t,
		server,
		"/api/v1/submission",
		map[string]any{"experiment": "exp1", "custom_field": map[string]any{"round": 1, "valid": true}},
	)
	var firstPayload map[string]any
	decodeResponse(t, first, &firstPayload)
	firstSubmission := firstPayload["submission"].(map[string]any)

	customField := getJSON(t, server, "/api/v1/submission/"+firstSubmission["id"].(string)+"/custom_field")
	var customFieldPayload map[string]any
	decodeResponse(t, customField, &customFieldPayload)
	if customFieldPayload["custom_field"].(map[string]any)["round"].(float64) != 1 {
		t.Fatalf("custom field = %#v", customFieldPayload["custom_field"])
	}

	second := postJSON(
		t,
		server,
		"/api/v1/submission",
		map[string]any{"experiment": "exp1", "parent_id_list": []string{firstSubmission["id"].(string)}},
	)
	var secondPayload map[string]any
	decodeResponse(t, second, &secondPayload)
	secondSubmission := secondPayload["submission"].(map[string]any)

	parents := getJSON(t, server, "/api/v1/submission/"+secondSubmission["id"].(string)+"/parent")
	var parentsPayload map[string]any
	decodeResponse(t, parents, &parentsPayload)
	parentList := parentsPayload["parent_list"].([]any)
	if len(parentList) != 1 || parentList[0].(map[string]any)["id"] != firstSubmission["id"] {
		t.Fatalf("parent list = %#v", parentList)
	}

	missingCustomField := getJSON(t, server, "/api/v1/submission/missing/custom_field")
	if missingCustomField.Code != http.StatusNotFound {
		t.Fatalf("missing custom field status = %d", missingCustomField.Code)
	}
}

func TestAdminPlanAndVitalSignRoutes(t *testing.T) {
	server := NewServer(NewMemoryStore(), fixedS3Config())

	study := postJSON(
		t,
		server,
		"/api/v1/admin/study",
		map[string]any{"name": "study1", "participants": []string{"site1", "site2"}},
	)
	if study.Code != http.StatusOK {
		t.Fatalf("study status = %d, body = %s", study.Code, study.Body.String())
	}

	experiment := postJSON(
		t,
		server,
		"/api/v1/admin/experiment",
		map[string]any{"name": "exp1", "participants": map[string]string{"site1": "trainer"}},
	)
	if experiment.Code != http.StatusOK {
		t.Fatalf("experiment status = %d, body = %s", experiment.Code, experiment.Body.String())
	}

	plan := postJSON(
		t,
		server,
		"/api/v1/admin/plan",
		map[string]any{
			"experiment":     "exp1",
			"name":           "plan1",
			"action":         "go",
			"effective_time": "2026-05-05T12:00:00Z",
		},
	)
	if plan.Code != http.StatusOK {
		t.Fatalf("plan status = %d, body = %s", plan.Code, plan.Body.String())
	}

	vitalSign := postJSON(
		t,
		server,
		"/api/v1/routine/vital_sign",
		map[string]any{"experiment": "exp1", "vital_sign": map[string]any{"cpu": 10}},
	)
	if vitalSign.Code != http.StatusOK {
		t.Fatalf("vital sign status = %d, body = %s", vitalSign.Code, vitalSign.Body.String())
	}
	var vitalSignPayload map[string]any
	decodeResponse(t, vitalSign, &vitalSignPayload)
	if vitalSignPayload["plan"].(map[string]any)["action"] != "go" {
		t.Fatalf("plan = %#v", vitalSignPayload["plan"])
	}

	withoutPlan := postJSON(
		t,
		server,
		"/api/v1/routine/vital_sign",
		map[string]any{"experiment": "missing", "vital_sign": map[string]any{"cpu": 20}},
	)
	var withoutPlanPayload map[string]any
	decodeResponse(t, withoutPlan, &withoutPlanPayload)
	if withoutPlanPayload["plan"] != nil {
		t.Fatalf("plan = %#v, want nil", withoutPlanPayload["plan"])
	}
}

func TestAdminRoutesValidateRequiredPayload(t *testing.T) {
	server := NewServer(NewMemoryStore(), fixedS3Config())

	if resp := postJSON(t, server, "/api/v1/admin/seed", map[string]any{"project": "proj1"}); resp.Code != http.StatusBadRequest {
		t.Fatalf("seed status = %d", resp.Code)
	}
	if resp := postJSON(t, server, "/api/v1/admin/study", map[string]any{}); resp.Code != http.StatusBadRequest {
		t.Fatalf("study status = %d", resp.Code)
	}
	if resp := postJSON(t, server, "/api/v1/admin/experiment", map[string]any{}); resp.Code != http.StatusBadRequest {
		t.Fatalf("experiment status = %d", resp.Code)
	}
	if resp := postJSON(t, server, "/api/v1/admin/plan", map[string]any{"experiment": "exp1", "effective_time": "not-time"}); resp.Code != http.StatusBadRequest {
		t.Fatalf("plan status = %d", resp.Code)
	}
}

func TestS3DoneHandlesEventRecordsAndErrors(t *testing.T) {
	server := NewServer(NewMemoryStore(), fixedS3Config())
	created := postJSON(t, server, "/api/v1/submission", map[string]any{"experiment": "exp1"})
	var createdPayload map[string]any
	decodeResponse(t, created, &createdPayload)
	submission := createdPayload["submission"].(map[string]any)

	done := postJSON(
		t,
		server,
		"/api/v1/s3",
		map[string]any{"Records": []any{map[string]any{"s3": map[string]any{"object": map[string]any{"key": "prefix/" + submission["blob_id"].(string)}}}}},
	)
	if done.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", done.Code, done.Body.String())
	}

	missingBlob := postJSON(t, server, "/api/v1/s3", map[string]any{})
	if missingBlob.Code != http.StatusBadRequest {
		t.Fatalf("missing blob status = %d", missingBlob.Code)
	}

	unknownBlob := postJSON(t, server, "/api/v1/s3", map[string]any{"BlobId": "missing"})
	if unknownBlob.Code != http.StatusNotFound {
		t.Fatalf("unknown blob status = %d", unknownBlob.Code)
	}
}

func TestPresignedRouteAliasesAndErrors(t *testing.T) {
	server := NewServer(NewMemoryStore(), fixedS3Config())

	getAccess := postJSON(t, server, "/api/v1/s3/presigned", map[string]any{"operation": "download", "Key": "blob-id"})
	if getAccess.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", getAccess.Code, getAccess.Body.String())
	}
	var payload map[string]any
	decodeResponse(t, getAccess, &payload)
	if payload["operation"] != "get" {
		t.Fatalf("operation = %v", payload["operation"])
	}

	invalid := postJSON(t, server, "/api/v1/s3/presigned_url", map[string]any{"operation": "delete", "blob_id": "blob-id"})
	if invalid.Code != http.StatusBadRequest {
		t.Fatalf("invalid status = %d", invalid.Code)
	}

	methodNotAllowed := getJSON(t, server, "/api/v1/s3/presigned-url")
	if methodNotAllowed.Code != http.StatusMethodNotAllowed {
		t.Fatalf("method status = %d", methodNotAllowed.Code)
	}
}

func postJSON(t *testing.T, handler http.Handler, path string, payload map[string]any) *httptest.ResponseRecorder {
	t.Helper()
	body, err := json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest(http.MethodPost, path, bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	addTrackerHeaders(req)
	resp := httptest.NewRecorder()
	handler.ServeHTTP(resp, req)
	return resp
}

func getJSON(t *testing.T, handler http.Handler, path string) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(http.MethodGet, path, nil)
	addTrackerHeaders(req)
	resp := httptest.NewRecorder()
	handler.ServeHTTP(resp, req)
	return resp
}

func addTrackerHeaders(req *http.Request) {
	req.Header.Set("X-Project", "proj1")
	req.Header.Set("X-Study", "study1")
	req.Header.Set("X-Pct", "site1")
}

func decodeResponse(t *testing.T, resp *httptest.ResponseRecorder, target any) {
	t.Helper()
	if err := json.Unmarshal(resp.Body.Bytes(), target); err != nil {
		t.Fatalf("failed to decode %s: %v", resp.Body.String(), err)
	}
}
