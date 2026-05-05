package tracker

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"sort"
	"strconv"
	"strings"
	"time"
)

const (
	defaultS3Region         = "us-east-1"
	defaultPresignedExpires = 3600
	emptyPayloadHash        = "UNSIGNED-PAYLOAD"
	sigV4Algorithm          = "AWS4-HMAC-SHA256"
)

type S3Config struct {
	Bucket       string
	EndpointURL  string
	Region       string
	KeyPrefix    string
	AccessKey    string
	SecretKey    string
	SessionToken string
	ExpiresIn    int
	Now          func() time.Time
}

type PresignInput struct {
	Operation  string
	Key        string
	Bucket     string
	ExpiresIn  int
	Fields     map[string]string
	Conditions []any
	Params     map[string]string
}

type PresignedAccess struct {
	Operation string            `json:"operation"`
	Bucket    string            `json:"bucket"`
	Key       string            `json:"key"`
	ExpiresIn int               `json:"expires_in"`
	URL       string            `json:"url"`
	Fields    map[string]string `json:"fields,omitempty"`
}

func S3ConfigFromEnv() S3Config {
	expiresIn := defaultPresignedExpires
	if raw := os.Getenv("S3_PRESIGNED_URL_EXPIRES_IN"); raw != "" {
		if parsed, err := strconv.Atoi(raw); err == nil && parsed > 0 {
			expiresIn = parsed
		}
	}
	region := firstNonEmpty(os.Getenv("AWS_REGION"), os.Getenv("AWS_DEFAULT_REGION"), defaultS3Region)
	return S3Config{
		Bucket:       firstNonEmpty(os.Getenv("S3_BUCKET_NAME"), os.Getenv("BLOB_BUCKET_NAME")),
		EndpointURL:  firstNonEmpty(os.Getenv("S3_ENDPOINT_URL"), os.Getenv("AWS_S3_ENDPOINT_URL")),
		Region:       region,
		KeyPrefix:    os.Getenv("S3_KEY_PREFIX"),
		AccessKey:    os.Getenv("AWS_ACCESS_KEY_ID"),
		SecretKey:    os.Getenv("AWS_SECRET_ACCESS_KEY"),
		SessionToken: os.Getenv("AWS_SESSION_TOKEN"),
		ExpiresIn:    expiresIn,
	}
}

func (cfg S3Config) Presign(input PresignInput) (PresignedAccess, error) {
	operation := normalizeS3Operation(input.Operation)
	if operation == "" {
		return PresignedAccess{}, errors.New("S3 operation must be one of: post, put, get")
	}

	bucket := firstNonEmpty(input.Bucket, cfg.Bucket)
	if bucket == "" {
		return PresignedAccess{}, errors.New("S3 bucket name is required to create pre-signed URLs")
	}
	key := strings.TrimPrefix(input.Key, "/")
	if key == "" {
		return PresignedAccess{}, errors.New("S3 object key is required")
	}
	if cfg.KeyPrefix != "" && !strings.Contains(key, "/") {
		key = strings.Trim(cfg.KeyPrefix, "/") + "/" + key
	}
	if cfg.AccessKey == "" || cfg.SecretKey == "" {
		return PresignedAccess{}, errors.New("AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY are required")
	}

	expiresIn := input.ExpiresIn
	if expiresIn <= 0 {
		expiresIn = cfg.ExpiresIn
	}
	if expiresIn <= 0 {
		expiresIn = defaultPresignedExpires
	}

	if operation == "post" {
		return cfg.presignPost(bucket, key, expiresIn, input.Fields, input.Conditions)
	}
	method := "GET"
	if operation == "put" {
		method = "PUT"
	}
	return cfg.presignURL(operation, method, bucket, key, expiresIn, input.Params)
}

func (cfg S3Config) presignURL(
	operation string,
	method string,
	bucket string,
	key string,
	expiresIn int,
	params map[string]string,
) (PresignedAccess, error) {
	now := cfg.now()
	endpoint, err := cfg.objectEndpoint(bucket, key)
	if err != nil {
		return PresignedAccess{}, err
	}

	scopeDate := now.Format("20060102")
	amzDate := now.Format("20060102T150405Z")
	scope := scopeDate + "/" + cfg.region() + "/s3/aws4_request"

	query := endpoint.Query()
	for key, value := range params {
		query.Set(key, value)
	}
	query.Set("X-Amz-Algorithm", sigV4Algorithm)
	query.Set("X-Amz-Credential", cfg.AccessKey+"/"+scope)
	query.Set("X-Amz-Date", amzDate)
	query.Set("X-Amz-Expires", strconv.Itoa(expiresIn))
	query.Set("X-Amz-SignedHeaders", "host")
	if cfg.SessionToken != "" {
		query.Set("X-Amz-Security-Token", cfg.SessionToken)
	}

	canonicalQueryString := canonicalQuery(query)
	canonicalHeaders := "host:" + endpoint.Host + "\n"
	canonicalRequest := strings.Join(
		[]string{
			method,
			canonicalURI(endpoint.Path),
			canonicalQueryString,
			canonicalHeaders,
			"host",
			emptyPayloadHash,
		},
		"\n",
	)
	stringToSign := strings.Join(
		[]string{
			sigV4Algorithm,
			amzDate,
			scope,
			hexSHA256(canonicalRequest),
		},
		"\n",
	)
	signature := hex.EncodeToString(hmacSHA256(signingKey(cfg.SecretKey, scopeDate, cfg.region()), stringToSign))
	query.Set("X-Amz-Signature", signature)
	endpoint.RawQuery = canonicalQuery(query)

	return PresignedAccess{
		Operation: operation,
		Bucket:    bucket,
		Key:       key,
		ExpiresIn: expiresIn,
		URL:       endpoint.String(),
	}, nil
}

func (cfg S3Config) presignPost(
	bucket string,
	key string,
	expiresIn int,
	fields map[string]string,
	conditions []any,
) (PresignedAccess, error) {
	now := cfg.now()
	endpoint, err := cfg.bucketEndpoint(bucket)
	if err != nil {
		return PresignedAccess{}, err
	}

	scopeDate := now.Format("20060102")
	amzDate := now.Format("20060102T150405Z")
	scope := scopeDate + "/" + cfg.region() + "/s3/aws4_request"

	resolvedFields := make(map[string]string, len(fields)+7)
	for key, value := range fields {
		resolvedFields[key] = value
	}
	resolvedFields["key"] = key
	resolvedFields["x-amz-algorithm"] = sigV4Algorithm
	resolvedFields["x-amz-credential"] = cfg.AccessKey + "/" + scope
	resolvedFields["x-amz-date"] = amzDate
	if cfg.SessionToken != "" {
		resolvedFields["x-amz-security-token"] = cfg.SessionToken
	}

	resolvedConditions := append([]any(nil), conditions...)
	resolvedConditions = append(
		resolvedConditions,
		map[string]string{"bucket": bucket},
		map[string]string{"key": key},
		map[string]string{"x-amz-algorithm": sigV4Algorithm},
		map[string]string{"x-amz-credential": cfg.AccessKey + "/" + scope},
		map[string]string{"x-amz-date": amzDate},
	)
	if cfg.SessionToken != "" {
		resolvedConditions = append(resolvedConditions, map[string]string{"x-amz-security-token": cfg.SessionToken})
	}

	policy := map[string]any{
		"expiration": now.Add(time.Duration(expiresIn) * time.Second).Format("2006-01-02T15:04:05Z"),
		"conditions": resolvedConditions,
	}
	policyJSON, err := json.Marshal(policy)
	if err != nil {
		return PresignedAccess{}, err
	}
	encodedPolicy := base64.StdEncoding.EncodeToString(policyJSON)
	signature := hex.EncodeToString(hmacSHA256(signingKey(cfg.SecretKey, scopeDate, cfg.region()), encodedPolicy))
	resolvedFields["policy"] = encodedPolicy
	resolvedFields["x-amz-signature"] = signature

	return PresignedAccess{
		Operation: "post",
		Bucket:    bucket,
		Key:       key,
		ExpiresIn: expiresIn,
		URL:       endpoint.String(),
		Fields:    resolvedFields,
	}, nil
}

func (cfg S3Config) objectEndpoint(bucket, key string) (*url.URL, error) {
	base, pathStyle, err := cfg.baseEndpoint(bucket)
	if err != nil {
		return nil, err
	}
	pathParts := []string{base.Path}
	if pathStyle {
		pathParts = append(pathParts, bucket)
	}
	pathParts = append(pathParts, key)
	base.Path = joinURLPath(pathParts...)
	base.RawPath = ""
	return base, nil
}

func (cfg S3Config) bucketEndpoint(bucket string) (*url.URL, error) {
	base, pathStyle, err := cfg.baseEndpoint(bucket)
	if err != nil {
		return nil, err
	}
	pathParts := []string{base.Path}
	if pathStyle {
		pathParts = append(pathParts, bucket)
	}
	base.Path = joinURLPath(pathParts...)
	base.RawPath = ""
	return base, nil
}

func (cfg S3Config) baseEndpoint(bucket string) (*url.URL, bool, error) {
	if cfg.EndpointURL != "" {
		parsed, err := url.Parse(cfg.EndpointURL)
		if err != nil {
			return nil, false, err
		}
		if parsed.Host == "" {
			parsed, err = url.Parse("https://" + strings.TrimPrefix(cfg.EndpointURL, "//"))
			if err != nil {
				return nil, false, err
			}
		}
		if parsed.Scheme == "" {
			parsed.Scheme = "https"
		}
		return parsed, true, nil
	}

	host := fmt.Sprintf("%s.s3.%s.amazonaws.com", bucket, cfg.region())
	return &url.URL{Scheme: "https", Host: host}, false, nil
}

func (cfg S3Config) now() time.Time {
	if cfg.Now != nil {
		return cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (cfg S3Config) region() string {
	return firstNonEmpty(cfg.Region, defaultS3Region)
}

func normalizeS3Operation(operation string) string {
	switch strings.ToLower(operation) {
	case "post", "upload", "presigned_post":
		return "post"
	case "put", "put_object":
		return "put"
	case "get", "download", "get_object":
		return "get"
	default:
		return ""
	}
}

func signingKey(secret, date, region string) []byte {
	dateKey := hmacSHA256([]byte("AWS4"+secret), date)
	regionKey := hmacSHA256(dateKey, region)
	serviceKey := hmacSHA256(regionKey, "s3")
	return hmacSHA256(serviceKey, "aws4_request")
}

func hmacSHA256(key []byte, value string) []byte {
	mac := hmac.New(sha256.New, key)
	_, _ = mac.Write([]byte(value))
	return mac.Sum(nil)
}

func hexSHA256(value string) string {
	hash := sha256.Sum256([]byte(value))
	return hex.EncodeToString(hash[:])
}

func canonicalQuery(values url.Values) string {
	parts := make([]string, 0)
	for key, list := range values {
		encodedKey := awsQueryEscape(key)
		for _, value := range list {
			parts = append(parts, encodedKey+"="+awsQueryEscape(value))
		}
	}
	sort.Strings(parts)
	return strings.Join(parts, "&")
}

func canonicalURI(path string) string {
	if path == "" {
		return "/"
	}
	if !strings.HasPrefix(path, "/") {
		path = "/" + path
	}
	segments := strings.Split(path, "/")
	for i, segment := range segments {
		segments[i] = awsPathEscape(segment)
	}
	return strings.Join(segments, "/")
}

func awsQueryEscape(value string) string {
	escaped := url.QueryEscape(value)
	escaped = strings.ReplaceAll(escaped, "+", "%20")
	escaped = strings.ReplaceAll(escaped, "%7E", "~")
	return escaped
}

func awsPathEscape(value string) string {
	escaped := url.PathEscape(value)
	escaped = strings.ReplaceAll(escaped, "%7E", "~")
	return escaped
}

func joinURLPath(parts ...string) string {
	cleaned := make([]string, 0, len(parts))
	for _, part := range parts {
		part = strings.Trim(part, "/")
		if part != "" {
			cleaned = append(cleaned, part)
		}
	}
	if len(cleaned) == 0 {
		return "/"
	}
	return "/" + strings.Join(cleaned, "/")
}

func firstNonEmpty(values ...string) string {
	for _, value := range values {
		if value != "" {
			return value
		}
	}
	return ""
}
