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
