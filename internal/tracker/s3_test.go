package tracker

import (
	"encoding/base64"
	"encoding/json"
	"net/url"
	"strings"
	"testing"
	"time"
)

func fixedS3Config() S3Config {
	return S3Config{
		Bucket:      "test-bucket",
		EndpointURL: "http://127.0.0.1:9000",
		Region:      "us-east-1",
		AccessKey:   "test-access",
		SecretKey:   "test-secret",
		ExpiresIn:   900,
		Now: func() time.Time {
			return time.Date(2026, 5, 5, 12, 30, 0, 0, time.UTC)
		},
	}
}

func TestPresignGetURL(t *testing.T) {
	access, err := fixedS3Config().Presign(PresignInput{
		Operation: "get_object",
		Key:       "blob id",
		Params:    map[string]string{"response-content-type": "application/octet-stream"},
	})
	if err != nil {
		t.Fatal(err)
	}

	parsed, err := url.Parse(access.URL)
	if err != nil {
		t.Fatal(err)
	}
	if access.Operation != "get" {
		t.Fatalf("operation = %q, want get", access.Operation)
	}
	if parsed.Path != "/test-bucket/blob id" {
		t.Fatalf("path = %q", parsed.Path)
	}
	query := parsed.Query()
	if query.Get("X-Amz-Algorithm") != sigV4Algorithm {
		t.Fatalf("algorithm = %q", query.Get("X-Amz-Algorithm"))
	}
	if query.Get("X-Amz-SignedHeaders") != "host" {
		t.Fatalf("signed headers = %q", query.Get("X-Amz-SignedHeaders"))
	}
	if query.Get("X-Amz-Signature") == "" {
		t.Fatal("missing signature")
	}
	if query.Get("response-content-type") != "application/octet-stream" {
		t.Fatalf("response-content-type = %q", query.Get("response-content-type"))
	}
}

func TestPresignPutURL(t *testing.T) {
	access, err := fixedS3Config().Presign(PresignInput{Operation: "put", Key: "blob-id"})
	if err != nil {
		t.Fatal(err)
	}
	if access.Operation != "put" {
		t.Fatalf("operation = %q, want put", access.Operation)
	}
	if !strings.Contains(access.URL, "X-Amz-Signature=") {
		t.Fatalf("URL is not signed: %s", access.URL)
	}
}

func TestPresignPost(t *testing.T) {
	access, err := fixedS3Config().Presign(PresignInput{
		Operation: "post",
		Key:       "blob-id",
		Fields:    map[string]string{"Content-Type": "application/octet-stream"},
	})
	if err != nil {
		t.Fatal(err)
	}
	if access.Operation != "post" {
		t.Fatalf("operation = %q, want post", access.Operation)
	}
	if access.URL != "http://127.0.0.1:9000/test-bucket" {
		t.Fatalf("url = %q", access.URL)
	}
	for _, key := range []string{
		"key",
		"x-amz-algorithm",
		"x-amz-credential",
		"x-amz-date",
		"policy",
		"x-amz-signature",
	} {
		if access.Fields[key] == "" {
			t.Fatalf("missing field %s", key)
		}
	}
	rawPolicy, err := base64.StdEncoding.DecodeString(access.Fields["policy"])
	if err != nil {
		t.Fatal(err)
	}
	var policy map[string]any
	if err := json.Unmarshal(rawPolicy, &policy); err != nil {
		t.Fatal(err)
	}
	if policy["expiration"] != "2026-05-05T12:45:00Z" {
		t.Fatalf("expiration = %v", policy["expiration"])
	}
}

func TestPresignRequiresCredentials(t *testing.T) {
	_, err := S3Config{Bucket: "test-bucket"}.Presign(PresignInput{Operation: "get", Key: "blob-id"})
	if err == nil {
		t.Fatal("expected credential error")
	}
}

func TestS3ConfigFromEnv(t *testing.T) {
	t.Setenv("S3_BUCKET_NAME", "")
	t.Setenv("BLOB_BUCKET_NAME", "env-bucket")
	t.Setenv("S3_ENDPOINT_URL", "")
	t.Setenv("AWS_S3_ENDPOINT_URL", "http://localhost:9000")
	t.Setenv("AWS_REGION", "")
	t.Setenv("AWS_DEFAULT_REGION", "us-west-2")
	t.Setenv("S3_KEY_PREFIX", "models")
	t.Setenv("AWS_ACCESS_KEY_ID", "access")
	t.Setenv("AWS_SECRET_ACCESS_KEY", "secret")
	t.Setenv("AWS_SESSION_TOKEN", "token")
	t.Setenv("S3_PRESIGNED_URL_EXPIRES_IN", "123")

	cfg := S3ConfigFromEnv()

	if cfg.Bucket != "env-bucket" {
		t.Fatalf("bucket = %q", cfg.Bucket)
	}
	if cfg.EndpointURL != "http://localhost:9000" {
		t.Fatalf("endpoint = %q", cfg.EndpointURL)
	}
	if cfg.Region != "us-west-2" {
		t.Fatalf("region = %q", cfg.Region)
	}
	if cfg.KeyPrefix != "models" {
		t.Fatalf("prefix = %q", cfg.KeyPrefix)
	}
	if cfg.AccessKey != "access" || cfg.SecretKey != "secret" || cfg.SessionToken != "token" {
		t.Fatalf("credentials = %#v", cfg)
	}
	if cfg.ExpiresIn != 123 {
		t.Fatalf("expires = %d", cfg.ExpiresIn)
	}
}

func TestS3ConfigFromEnvUsesDefaultsForInvalidExpirationAndRegion(t *testing.T) {
	for _, key := range []string{
		"S3_BUCKET_NAME",
		"BLOB_BUCKET_NAME",
		"S3_ENDPOINT_URL",
		"AWS_S3_ENDPOINT_URL",
		"AWS_REGION",
		"AWS_DEFAULT_REGION",
		"S3_KEY_PREFIX",
		"AWS_ACCESS_KEY_ID",
		"AWS_SECRET_ACCESS_KEY",
		"AWS_SESSION_TOKEN",
	} {
		t.Setenv(key, "")
	}
	t.Setenv("S3_PRESIGNED_URL_EXPIRES_IN", "not-an-int")

	cfg := S3ConfigFromEnv()

	if cfg.Region != defaultS3Region {
		t.Fatalf("region = %q", cfg.Region)
	}
	if cfg.ExpiresIn != defaultPresignedExpires {
		t.Fatalf("expires = %d", cfg.ExpiresIn)
	}
}

func TestPresignUsesBucketOverrideKeyPrefixAndSessionToken(t *testing.T) {
	cfg := fixedS3Config()
	cfg.KeyPrefix = "models"
	cfg.SessionToken = "session-token"

	access, err := cfg.Presign(PresignInput{
		Operation: "get",
		Key:       "/blob-id",
		Bucket:    "override-bucket",
	})
	if err != nil {
		t.Fatal(err)
	}

	parsed, err := url.Parse(access.URL)
	if err != nil {
		t.Fatal(err)
	}
	if access.Bucket != "override-bucket" {
		t.Fatalf("bucket = %q", access.Bucket)
	}
	if access.Key != "models/blob-id" {
		t.Fatalf("key = %q", access.Key)
	}
	if parsed.Query().Get("X-Amz-Security-Token") != "session-token" {
		t.Fatalf("missing session token in %s", access.URL)
	}
}

func TestPresignDoesNotPrefixKeysThatAlreadyContainPathSeparator(t *testing.T) {
	cfg := fixedS3Config()
	cfg.KeyPrefix = "models"

	access, err := cfg.Presign(PresignInput{Operation: "get", Key: "existing/blob-id"})
	if err != nil {
		t.Fatal(err)
	}
	if access.Key != "existing/blob-id" {
		t.Fatalf("key = %q", access.Key)
	}
}

func TestPresignUsesVirtualHostedAWSURLWhenEndpointIsUnset(t *testing.T) {
	cfg := fixedS3Config()
	cfg.EndpointURL = ""

	access, err := cfg.Presign(PresignInput{Operation: "get", Key: "blob-id"})
	if err != nil {
		t.Fatal(err)
	}
	parsed, err := url.Parse(access.URL)
	if err != nil {
		t.Fatal(err)
	}
	if parsed.Host != "test-bucket.s3.us-east-1.amazonaws.com" {
		t.Fatalf("host = %q", parsed.Host)
	}
	if parsed.Path != "/blob-id" {
		t.Fatalf("path = %q", parsed.Path)
	}
}

func TestPresignNormalizesEndpointWithoutScheme(t *testing.T) {
	cfg := fixedS3Config()
	cfg.EndpointURL = "localhost:9000/base"

	access, err := cfg.Presign(PresignInput{Operation: "put", Key: "blob-id"})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(access.URL, "https://localhost:9000/base/test-bucket/blob-id?") {
		t.Fatalf("url = %s", access.URL)
	}
}

func TestPresignValidationErrors(t *testing.T) {
	cfg := fixedS3Config()

	tests := []struct {
		name  string
		cfg   S3Config
		input PresignInput
	}{
		{name: "operation", cfg: cfg, input: PresignInput{Operation: "delete", Key: "blob-id"}},
		{name: "bucket", cfg: S3Config{AccessKey: "access", SecretKey: "secret"}, input: PresignInput{Operation: "get", Key: "blob-id"}},
		{name: "key", cfg: cfg, input: PresignInput{Operation: "get"}},
		{name: "credentials", cfg: S3Config{Bucket: "bucket"}, input: PresignInput{Operation: "get", Key: "blob-id"}},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if _, err := tt.cfg.Presign(tt.input); err == nil {
				t.Fatal("expected error")
			}
		})
	}
}

func TestPresignPostIncludesSessionTokenAndCustomConditions(t *testing.T) {
	cfg := fixedS3Config()
	cfg.SessionToken = "session-token"

	access, err := cfg.Presign(PresignInput{
		Operation:  "post",
		Key:        "blob-id",
		Conditions: []any{[]any{"content-length-range", 1, 100}},
	})
	if err != nil {
		t.Fatal(err)
	}
	if access.Fields["x-amz-security-token"] != "session-token" {
		t.Fatalf("session token field = %q", access.Fields["x-amz-security-token"])
	}
	rawPolicy, err := base64.StdEncoding.DecodeString(access.Fields["policy"])
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(rawPolicy), "content-length-range") {
		t.Fatalf("policy = %s", rawPolicy)
	}
	if !strings.Contains(string(rawPolicy), "x-amz-security-token") {
		t.Fatalf("policy = %s", rawPolicy)
	}
}

func TestNormalizeS3Operation(t *testing.T) {
	tests := map[string]string{
		"post":           "post",
		"upload":         "post",
		"presigned_post": "post",
		"put":            "put",
		"put_object":     "put",
		"get":            "get",
		"download":       "get",
		"get_object":     "get",
		"delete":         "",
	}

	for input, want := range tests {
		if got := normalizeS3Operation(input); got != want {
			t.Fatalf("normalizeS3Operation(%q) = %q, want %q", input, got, want)
		}
	}
}
