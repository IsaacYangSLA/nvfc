package tracker

import (
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"net/url"
	"strings"
	"time"
)

type Server struct {
	store *MemoryStore
	s3    S3Config
}

func NewServer(store *MemoryStore, s3 S3Config) *Server {
	return &Server{store: store, s3: s3}
}

func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	start := time.Now()
	recorder := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
	defer func() {
		log.Printf(
			"[tracker] %s %s status=%d participant=%s duration=%s",
			r.Method,
			r.URL.RequestURI(),
			recorder.status,
			firstNonEmpty(r.Header.Get("X-Pct"), "-"),
			time.Since(start).Round(time.Millisecond),
		)
	}()

	w = recorder
	if r.Method == http.MethodOptions {
		writeCORS(w)
		w.WriteHeader(http.StatusNoContent)
		return
	}
	writeCORS(w)

	path := strings.TrimSuffix(r.URL.Path, "/")
	switch {
	case path == "/api/v1/healthz":
		writeJSON(w, http.StatusOK, map[string]any{"status": "success"})
	case path == "/api/v1/submission":
		s.handleSubmission(w, r)
	case path == "/api/v1/submission/root":
		s.handleRootSubmission(w, r)
	case strings.HasPrefix(path, "/api/v1/submission/"):
		s.handleSubmissionRelation(w, r, strings.TrimPrefix(path, "/api/v1/submission/"))
	case path == "/api/v1/admin/refresh":
		s.handleRefresh(w, r)
	case path == "/api/v1/admin/seed":
		s.handleSeed(w, r)
	case path == "/api/v1/admin/study":
		s.handleStudy(w, r)
	case path == "/api/v1/admin/experiment":
		s.handleExperiment(w, r)
	case path == "/api/v1/admin/plan":
		s.handlePlan(w, r)
	case path == "/api/v1/routine/vital_sign":
		s.handleVitalSign(w, r)
	case path == "/api/v1/s3":
		s.handleS3Done(w, r)
	case path == "/api/v1/s3/presigned-url" || path == "/api/v1/s3/presigned_url" || path == "/api/v1/s3/presigned":
		s.handlePresignedURL(w, r)
	default:
		writeError(w, http.StatusNotFound, "not found")
	}
}

func (s *Server) handleSubmission(w http.ResponseWriter, r *http.Request) {
	key, err := mandatoryHeaders(r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	payload := map[string]any{}
	if r.Method == http.MethodPost {
		if err := readJSON(r, &payload); err != nil {
			writeError(w, http.StatusBadRequest, err.Error())
			return
		}
	}
	experiment := experimentName(r, payload)
	if experiment == "" {
		writeError(w, http.StatusBadRequest, "Experiment name is required")
		return
	}

	switch r.Method {
	case http.MethodGet:
		writeJSON(
			w,
			http.StatusOK,
			map[string]any{
				"status":          "success",
				"submission_list": s.store.ListSubmissions(key.project, key.study, experiment),
			},
		)
	case http.MethodPost:
		submission := s.store.AddSubmission(
			key.project,
			key.study,
			experiment,
			key.participant,
			stringSliceFromAny(payload["parent_id_list"]),
			anyMapFromAny(payload["custom_field"]),
		)
		log.Printf(
			"[tracker] registered submission id=%s blob=%s participant=%s parents=%d",
			submission.ID,
			submission.BlobID,
			key.participant,
			len(submission.ParentIDs),
		)
		writeJSON(w, http.StatusOK, map[string]any{"status": "success", "submission": submission})
	default:
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
	}
}

func (s *Server) handleRootSubmission(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	key, err := mandatoryHeaders(r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	payload := map[string]any{}
	_ = readJSON(r, &payload)
	experiment := experimentName(r, payload)
	if experiment == "" {
		writeError(w, http.StatusBadRequest, "Experiment name is required")
		return
	}
	submission, ok := s.store.RootSubmission(key.project, key.study, experiment)
	if !ok {
		writeJSON(w, http.StatusOK, map[string]any{"status": "error"})
		return
	}
	log.Printf("[tracker] returned root model submission id=%s blob=%s to participant=%s", submission.ID, submission.BlobID, key.participant)
	writeJSON(w, http.StatusOK, map[string]any{"status": "success", "submission": submission})
}

func (s *Server) handleSubmissionRelation(w http.ResponseWriter, r *http.Request, tail string) {
	if r.Method != http.MethodGet {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	parts := strings.Split(strings.Trim(tail, "/"), "/")
	if len(parts) != 2 {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	submissionID, relation := parts[0], parts[1]
	switch relation {
	case "custom_field":
		customField, ok := s.store.CustomField(submissionID)
		if !ok {
			writeError(w, http.StatusNotFound, "submission not found")
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"status": "success", "custom_field": customField})
	case "parent":
		writeJSON(w, http.StatusOK, map[string]any{"status": "success", "parent_list": s.store.Parents(submissionID)})
	case "child":
		writeJSON(w, http.StatusOK, map[string]any{"status": "success", "child_list": s.store.Children(submissionID)})
	default:
		writeError(w, http.StatusNotFound, "not found")
	}
}

func (s *Server) handleRefresh(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost && r.Method != http.MethodGet {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	s.store.Reset()
	writeJSON(w, http.StatusOK, map[string]any{"status": "success"})
}

func (s *Server) handleSeed(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	var payload map[string]any
	if err := readJSON(r, &payload); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	project := stringFromAny(payload["project"])
	study := firstNonEmpty(stringFromAny(payload["study"]), stringFromAny(payload["study_name"]))
	if project == "" || study == "" {
		writeError(w, http.StatusBadRequest, "project and study are required")
		return
	}
	result := s.store.AddStudy(project, study, stringSliceFromAny(payload["participants"]))
	writeJSON(w, http.StatusOK, map[string]any{"status": "success", "project": project, "study": result})
}

func (s *Server) handleStudy(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	var payload map[string]any
	if err := readJSON(r, &payload); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	project := firstNonEmpty(r.Header.Get("X-Project"), stringFromAny(payload["project"]))
	study := firstNonEmpty(stringFromAny(payload["study"]), stringFromAny(payload["study_name"]), stringFromAny(payload["name"]))
	if project == "" || study == "" {
		writeError(w, http.StatusBadRequest, "project and study are required")
		return
	}
	result := s.store.AddStudy(project, study, stringSliceFromAny(payload["participants"]))
	writeJSON(w, http.StatusOK, map[string]any{"status": "success", "study": result})
}

func (s *Server) handleExperiment(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	var payload map[string]any
	if err := readJSON(r, &payload); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	project := firstNonEmpty(r.Header.Get("X-Project"), stringFromAny(payload["project"]), stringFromAny(payload["project_name"]))
	study := firstNonEmpty(r.Header.Get("X-Study"), stringFromAny(payload["study"]), stringFromAny(payload["study_name"]))
	experiment := firstNonEmpty(
		stringFromAny(payload["experiment"]),
		stringFromAny(payload["exp_name"]),
		stringFromAny(payload["name"]),
	)
	if project == "" || study == "" || experiment == "" {
		writeError(w, http.StatusBadRequest, "project, study, and experiment are required")
		return
	}
	result := s.store.AddExperiment(project, study, experiment, stringMapFromAny(payload["participants"]))
	writeJSON(w, http.StatusOK, map[string]any{"status": "success", "experiment": result})
}

func (s *Server) handlePlan(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	var payload map[string]any
	if err := readJSON(r, &payload); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	project := firstNonEmpty(r.Header.Get("X-Project"), stringFromAny(payload["project"]), stringFromAny(payload["project_name"]))
	study := firstNonEmpty(r.Header.Get("X-Study"), stringFromAny(payload["study"]), stringFromAny(payload["study_name"]))
	experiment := firstNonEmpty(
		r.Header.Get("X-Experiment"),
		stringFromAny(payload["experiment"]),
		stringFromAny(payload["exp_name"]),
	)
	name := firstNonEmpty(stringFromAny(payload["plan_name"]), stringFromAny(payload["name"]))
	if project == "" || study == "" || experiment == "" {
		writeError(w, http.StatusBadRequest, "project, study, and experiment are required")
		return
	}
	effectiveTime, err := parseOptionalTime(stringFromAny(payload["effective_time"]))
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	result := s.store.AddPlan(project, study, experiment, name, stringFromAny(payload["action"]), effectiveTime)
	writeJSON(w, http.StatusOK, map[string]any{"status": "success", "plan": result})
}

func (s *Server) handleVitalSign(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	key, err := mandatoryHeaders(r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	var payload map[string]any
	if err := readJSON(r, &payload); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	experiment := experimentName(r, payload)
	s.store.AddVitalSign(key.project, key.study, key.participant, anyMapFromAny(payload["vital_sign"]))
	plan, ok := s.store.CurrentPlan(key.project, key.study, experiment)
	if !ok {
		writeJSON(w, http.StatusOK, map[string]any{"status": "success", "plan": nil})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"status": "success", "plan": plan})
}

func (s *Server) handleS3Done(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	var payload map[string]any
	if err := readJSON(r, &payload); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	blobID := firstNonEmpty(stringFromAny(payload["blob_id"]), stringFromAny(payload["BlobId"]))
	if blobID == "" {
		key := firstNonEmpty(stringFromAny(payload["Key"]), stringFromAny(payload["key"]), keyFromRecords(payload["Records"]))
		if key != "" {
			blobID = blobIDFromKey(key)
		}
	}
	if blobID == "" {
		writeError(w, http.StatusBadRequest, "Unable to determine uploaded blob id")
		return
	}
	if _, ok := s.store.UpdateBlobState(blobID, "uploaded"); !ok {
		writeError(w, http.StatusNotFound, "Submission blob was not found")
		return
	}
	log.Printf("[tracker] marked blob=%s as uploaded", blobID)
	writeJSON(w, http.StatusOK, map[string]any{"status": "success"})
}

func (s *Server) handlePresignedURL(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	var payload map[string]any
	if err := readJSON(r, &payload); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	key := firstNonEmpty(stringFromAny(payload["key"]), stringFromAny(payload["Key"]))
	if key == "" {
		key = firstNonEmpty(stringFromAny(payload["blob_id"]), stringFromAny(payload["BlobId"]))
	}
	access, err := s.s3.Presign(PresignInput{
		Operation:  stringFromAny(payload["operation"]),
		Key:        key,
		Bucket:     firstNonEmpty(stringFromAny(payload["bucket_name"]), stringFromAny(payload["bucket"])),
		ExpiresIn:  intFromAny(payload["expires_in"]),
		Fields:     stringMapFromAny(payload["fields"]),
		Conditions: anySliceFromAny(payload["conditions"]),
		Params:     stringMapFromAny(payload["params"]),
	})
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	log.Printf("[tracker] issued pre-signed %s access for bucket=%s key=%s", access.Operation, access.Bucket, access.Key)
	response := map[string]any{
		"status":     "success",
		"operation":  access.Operation,
		"bucket":     access.Bucket,
		"key":        access.Key,
		"expires_in": access.ExpiresIn,
		"url":        access.URL,
	}
	if access.Operation == "post" {
		response["fields"] = access.Fields
		response["presigned_post"] = map[string]any{"url": access.URL, "fields": access.Fields}
	}
	writeJSON(w, http.StatusOK, response)
}

type statusRecorder struct {
	http.ResponseWriter
	status int
}

func (r *statusRecorder) WriteHeader(status int) {
	r.status = status
	r.ResponseWriter.WriteHeader(status)
}

type requestKey struct {
	project     string
	study       string
	participant string
}

func mandatoryHeaders(r *http.Request) (requestKey, error) {
	key := requestKey{
		project:     r.Header.Get("X-Project"),
		study:       r.Header.Get("X-Study"),
		participant: r.Header.Get("X-Pct"),
	}
	if key.project == "" || key.study == "" || key.participant == "" {
		return requestKey{}, errors.New("X-Project, X-Study, and X-Pct headers are required")
	}
	return key, nil
}

func experimentName(r *http.Request, payload map[string]any) string {
	return firstNonEmpty(
		r.Header.Get("X-Experiment"),
		r.URL.Query().Get("experiment"),
		stringFromAny(payload["experiment"]),
		stringFromAny(payload["exp_name"]),
	)
}

func readJSON(r *http.Request, v any) error {
	if r.Body == nil {
		return nil
	}
	defer r.Body.Close()
	decoder := json.NewDecoder(r.Body)
	if err := decoder.Decode(v); err != nil {
		if errors.Is(err, http.ErrBodyReadAfterClose) {
			return nil
		}
		return err
	}
	return nil
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeError(w http.ResponseWriter, status int, message string) {
	writeJSON(w, status, map[string]any{"status": "error", "message": message})
}

func writeCORS(w http.ResponseWriter) {
	w.Header().Set("Access-Control-Allow-Origin", "*")
	w.Header().Set("Access-Control-Allow-Headers", "Content-Type, X-Project, X-Study, X-Pct, X-Experiment")
	w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
}

func parseOptionalTime(raw string) (time.Time, error) {
	if raw == "" {
		return time.Time{}, nil
	}
	formats := []string{time.RFC3339, "2006-01-02T15:04:05", "2006-01-02"}
	for _, format := range formats {
		if parsed, err := time.Parse(format, raw); err == nil {
			return parsed.UTC(), nil
		}
	}
	return time.Time{}, errors.New("effective_time must be RFC3339 or YYYY-MM-DD")
}

func stringFromAny(value any) string {
	switch v := value.(type) {
	case string:
		return v
	case nil:
		return ""
	default:
		return strings.TrimSpace(toJSONScalar(v))
	}
}

func intFromAny(value any) int {
	switch v := value.(type) {
	case int:
		return v
	case int64:
		return int(v)
	case float64:
		return int(v)
	case json.Number:
		parsed, _ := v.Int64()
		return int(parsed)
	case string:
		parsed, _ := time.ParseDuration(v + "s")
		return int(parsed.Seconds())
	default:
		return 0
	}
}

func stringSliceFromAny(value any) []string {
	switch v := value.(type) {
	case []string:
		return append([]string(nil), v...)
	case []any:
		result := make([]string, 0, len(v))
		for _, item := range v {
			if str := stringFromAny(item); str != "" {
				result = append(result, str)
			}
		}
		return result
	default:
		return nil
	}
}

func anySliceFromAny(value any) []any {
	switch v := value.(type) {
	case []any:
		return append([]any(nil), v...)
	default:
		return nil
	}
}

func anyMapFromAny(value any) map[string]any {
	switch v := value.(type) {
	case map[string]any:
		return cloneAnyMap(v)
	default:
		return nil
	}
}

func stringMapFromAny(value any) map[string]string {
	switch v := value.(type) {
	case map[string]string:
		return cloneStringMap(v)
	case map[string]any:
		result := make(map[string]string, len(v))
		for key, item := range v {
			result[key] = stringFromAny(item)
		}
		return result
	default:
		return nil
	}
}

func keyFromRecords(value any) string {
	records, ok := value.([]any)
	if !ok || len(records) == 0 {
		return ""
	}
	record, ok := records[0].(map[string]any)
	if !ok {
		return ""
	}
	s3Record, ok := record["s3"].(map[string]any)
	if !ok {
		return ""
	}
	object, ok := s3Record["object"].(map[string]any)
	if !ok {
		return ""
	}
	return stringFromAny(object["key"])
}

func blobIDFromKey(key string) string {
	decoded, err := url.QueryUnescape(key)
	if err == nil {
		key = decoded
	}
	key = strings.Trim(key, "/")
	if key == "" {
		return ""
	}
	parts := strings.Split(key, "/")
	return parts[len(parts)-1]
}

func toJSONScalar(value any) string {
	raw, err := json.Marshal(value)
	if err != nil {
		return ""
	}
	return strings.Trim(string(raw), "\"")
}
