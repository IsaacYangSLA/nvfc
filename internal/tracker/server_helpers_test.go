package tracker

import (
	"encoding/json"
	"testing"
	"time"
)

func TestParseOptionalTime(t *testing.T) {
	rfc3339, err := parseOptionalTime("2026-05-05T12:30:00Z")
	if err != nil {
		t.Fatal(err)
	}
	if !rfc3339.Equal(time.Date(2026, 5, 5, 12, 30, 0, 0, time.UTC)) {
		t.Fatalf("rfc3339 = %s", rfc3339)
	}

	dateTime, err := parseOptionalTime("2026-05-05T12:30:00")
	if err != nil {
		t.Fatal(err)
	}
	if !dateTime.Equal(time.Date(2026, 5, 5, 12, 30, 0, 0, time.UTC)) {
		t.Fatalf("dateTime = %s", dateTime)
	}

	date, err := parseOptionalTime("2026-05-05")
	if err != nil {
		t.Fatal(err)
	}
	if !date.Equal(time.Date(2026, 5, 5, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("date = %s", date)
	}

	zero, err := parseOptionalTime("")
	if err != nil {
		t.Fatal(err)
	}
	if !zero.IsZero() {
		t.Fatalf("zero = %s", zero)
	}

	if _, err := parseOptionalTime("05/05/2026"); err == nil {
		t.Fatal("expected parse error")
	}
}

func TestValueConversionHelpers(t *testing.T) {
	if got := stringFromAny(12.5); got != "12.5" {
		t.Fatalf("stringFromAny = %q", got)
	}
	if got := intFromAny("90"); got != 90 {
		t.Fatalf("intFromAny string = %d", got)
	}
	if got := intFromAny(json.Number("42")); got != 42 {
		t.Fatalf("intFromAny json.Number = %d", got)
	}

	stringSlice := stringSliceFromAny([]any{"a", 2, "", nil})
	if len(stringSlice) != 2 || stringSlice[0] != "a" || stringSlice[1] != "2" {
		t.Fatalf("stringSlice = %#v", stringSlice)
	}

	anySlice := []any{"a"}
	copiedAnySlice := anySliceFromAny(anySlice)
	anySlice[0] = "b"
	if copiedAnySlice[0] != "a" {
		t.Fatalf("anySlice clone = %#v", copiedAnySlice)
	}

	stringMap := stringMapFromAny(map[string]any{"a": 1, "b": true})
	if stringMap["a"] != "1" || stringMap["b"] != "true" {
		t.Fatalf("stringMap = %#v", stringMap)
	}

	anyMap := anyMapFromAny(map[string]any{"a": 1})
	anyMap["a"] = 2
	again := anyMapFromAny(map[string]any{"a": 1})
	if again["a"] != 1 {
		t.Fatalf("anyMap = %#v", again)
	}
}

func TestKeyAndBlobIDHelpers(t *testing.T) {
	key := keyFromRecords([]any{
		map[string]any{
			"s3": map[string]any{
				"object": map[string]any{"key": "prefix/blob%201"},
			},
		},
	})
	if key != "prefix/blob%201" {
		t.Fatalf("key = %q", key)
	}

	for _, value := range []any{nil, []any{}, []any{"bad"}, []any{map[string]any{"s3": "bad"}}} {
		if got := keyFromRecords(value); got != "" {
			t.Fatalf("keyFromRecords(%#v) = %q", value, got)
		}
	}

	if got := blobIDFromKey("/prefix/blob%201/"); got != "blob 1" {
		t.Fatalf("blobIDFromKey = %q", got)
	}
	if got := blobIDFromKey("/"); got != "" {
		t.Fatalf("blobIDFromKey empty = %q", got)
	}
}
