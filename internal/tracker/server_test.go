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
