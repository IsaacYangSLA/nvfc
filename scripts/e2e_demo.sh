#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK_DIR=""
LOG_DIR="${LOG_DIR:-}"

TRACKER_HOST="${TRACKER_HOST:-127.0.0.1}"
if [[ -z "${TRACKER_PORT:-}" ]]; then
  TRACKER_PORT="$(python - <<'PY'
import socket

with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    print(sock.getsockname()[1])
PY
)"
fi
TRACKER_URL="http://${TRACKER_HOST}:${TRACKER_PORT}"

AWS_REGION="${AWS_REGION:-us-east-1}"
S3_BUCKET_NAME="${S3_BUCKET_NAME:-nvfc-e2e-demo}"
if [[ -n "${S3_ENDPOINT_URL:-${CEPH_RGW_ENDPOINT:-}}" ]]; then
  S3_BACKEND="ceph-rgw"
  S3_ENDPOINT_URL="${S3_ENDPOINT_URL:-${CEPH_RGW_ENDPOINT:-}}"
  S3_ENDPOINT_URL="${S3_ENDPOINT_URL%/}"
  S3_CREATE_BUCKET="${S3_CREATE_BUCKET:-0}"
  if [[ -z "${AWS_ACCESS_KEY_ID:-}" || -z "${AWS_SECRET_ACCESS_KEY:-}" ]]; then
    printf 'set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY for Ceph RGW\n' >&2
    exit 2
  fi
else
  S3_BACKEND="minio"
  MINIO_HOST="${MINIO_HOST:-127.0.0.1}"
  MINIO_PORT="${MINIO_PORT:-19000}"
  MINIO_CONSOLE_PORT="${MINIO_CONSOLE_PORT:-19001}"
  MINIO_IMAGE="${MINIO_IMAGE:-quay.io/minio/minio:latest}"
  MINIO_CONTAINER="${MINIO_CONTAINER:-nvfc-e2e-minio}"
  AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID:-nvfcdemo}"
  AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY:-nvfcdemo123}"
  S3_ENDPOINT_URL="http://${MINIO_HOST}:${MINIO_PORT}"
  S3_CREATE_BUCKET="1"
fi

DEMO_PROJECT="${DEMO_PROJECT:-demo-project}"
DEMO_STUDY="${DEMO_STUDY:-demo-study}"
DEMO_EXPERIMENT="${DEMO_EXPERIMENT:-demo-exp}"
MODEL_PAYLOAD="${MODEL_PAYLOAD:-nvfc demo model v1}"

TRACKER_PID=""
TRACKER_LOG_PID=""
MINIO_LOG_PID=""

log() {
  local party="$1"
  shift
  local line
  line="$(printf '[%s] [%-10s] %s' "$(date '+%H:%M:%S')" "$party" "$*")"
  printf '%s\n' "${line}"
  printf '%s\n' "${line}" >>"${LOG_DIR}/all.log"
  printf '%s\n' "${line}" >>"${LOG_DIR}/${party}.log"
}

info() {
  log "demo" "$*"
}

stream_prefixed() {
  local party="$1"
  while IFS= read -r line; do
    log "$party" "$line"
  done
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    printf 'required command not found: %s\n' "$1" >&2
    exit 1
  fi
}

cleanup() {
  local code=$?
  trap - EXIT

  if [[ "$code" -ne 0 ]]; then
    printf '\n[e2e] demo failed; recent tracker log:\n' >&2
    if [[ -n "${WORK_DIR}" && -f "${WORK_DIR}/tracker.log" ]]; then
      tail -n 80 "${WORK_DIR}/tracker.log" >&2 || true
    fi
    if [[ "${S3_BACKEND}" == "minio" ]]; then
      printf '\n[e2e] recent minio log:\n' >&2
      docker logs --tail 80 "${MINIO_CONTAINER}" >&2 || true
    fi
  fi

  if [[ -n "${TRACKER_PID}" ]] && kill -0 "${TRACKER_PID}" >/dev/null 2>&1; then
    kill "${TRACKER_PID}" >/dev/null 2>&1 || true
    wait "${TRACKER_PID}" >/dev/null 2>&1 || true
  fi
  if [[ -n "${TRACKER_LOG_PID}" ]] && kill -0 "${TRACKER_LOG_PID}" >/dev/null 2>&1; then
    kill "${TRACKER_LOG_PID}" >/dev/null 2>&1 || true
  fi
  if [[ -n "${MINIO_LOG_PID}" ]] && kill -0 "${MINIO_LOG_PID}" >/dev/null 2>&1; then
    kill "${MINIO_LOG_PID}" >/dev/null 2>&1 || true
  fi
  if [[ "${S3_BACKEND}" == "minio" ]]; then
    docker rm -f "${MINIO_CONTAINER}" >/dev/null 2>&1 || true
  fi
  if [[ -n "${WORK_DIR}" ]]; then
    rm -rf "${WORK_DIR}"
  fi

  if [[ "$code" -eq 0 ]]; then
    info "demo shutdown complete"
    info "logs saved in ${LOG_DIR}"
  fi
  exit "$code"
}
trap cleanup EXIT INT TERM

for cmd in go python; do
  require_cmd "$cmd"
done
if [[ "${S3_BACKEND}" == "minio" ]]; then
  require_cmd docker
fi

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/nvfc-e2e.XXXXXX")"
LOG_DIR="${LOG_DIR:-${ROOT_DIR}/demo_logs/e2e-$(date '+%Y%m%d-%H%M%S')}"
mkdir -p "${LOG_DIR}"

cat >"${WORK_DIR}/demo_helper.py" <<'PY'
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


TRACKER_URL = os.environ["TRACKER_URL"].rstrip("/")
S3_ENDPOINT_URL = os.environ["S3_ENDPOINT_URL"].rstrip("/")
S3_BUCKET_NAME = os.environ["S3_BUCKET_NAME"]
AWS_ACCESS_KEY_ID = os.environ["AWS_ACCESS_KEY_ID"]
AWS_SECRET_ACCESS_KEY = os.environ["AWS_SECRET_ACCESS_KEY"]
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
PROJECT = os.environ["DEMO_PROJECT"]
STUDY = os.environ["DEMO_STUDY"]
EXPERIMENT = os.environ["DEMO_EXPERIMENT"]
MODEL_PAYLOAD = os.environ["MODEL_PAYLOAD"].encode("utf-8")
LOG_DIR = os.environ["LOG_DIR"]


def log_file_name(party):
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in party)
    return os.path.join(LOG_DIR, f"{safe}.log")


def log(party, message):
    timestamp = time.strftime("%H:%M:%S")
    line = f"[{timestamp}] [{party:<10}] {message}"
    print(line, flush=True)
    with open(os.path.join(LOG_DIR, "all.log"), "a", encoding="utf-8") as all_log:
        all_log.write(line + "\n")
    with open(log_file_name(party), "a", encoding="utf-8") as party_log:
        party_log.write(line + "\n")


def fail(message):
    raise SystemExit(message)


def write_artifact(name, payload):
    path = os.path.join(LOG_DIR, name)
    with open(path, "w", encoding="utf-8") as artifact:
        json.dump(payload, artifact, indent=2, sort_keys=True)
        artifact.write("\n")
    log("demo", f"wrote artifact {path}")


def read_json_response(resp):
    raw = resp.read()
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def http_json(method, url, payload=None, headers=None, timeout=20):
    body = None
    request_headers = dict(headers or {})
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return read_json_response(resp)
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} failed: {exc.code} {error_body}") from exc


def tracker_headers(participant):
    return {
        "X-Project": PROJECT,
        "X-Study": STUDY,
        "X-Pct": participant,
        "X-Experiment": EXPERIMENT,
    }


def tracker_json(method, path, payload=None, participant="demo-admin"):
    return http_json(method, TRACKER_URL + path, payload=payload, headers=tracker_headers(participant))


def wait_http(url, name, timeout=60):
    log(name, f"waiting for {url}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if 200 <= resp.status < 500:
                    log(name, "ready")
                    return
        except Exception:
            time.sleep(1)
    fail(f"timed out waiting for {name}: {url}")


def sign(key, value):
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).digest()


def signing_key(secret_key, date_stamp, region):
    date_key = sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    region_key = sign(date_key, region)
    service_key = sign(region_key, "s3")
    return sign(service_key, "aws4_request")


def aws_quote(value, safe="/"):
    return urllib.parse.quote(value, safe=safe)


def create_bucket():
    now = dt.datetime.now(dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(b"").hexdigest()

    bucket_url = f"{S3_ENDPOINT_URL}/{aws_quote(S3_BUCKET_NAME, safe='')}"
    parsed = urllib.parse.urlparse(bucket_url)
    canonical_uri = parsed.path or "/"
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_headers = (
        f"host:{parsed.netloc}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    canonical_request = "\n".join([
        "PUT",
        canonical_uri,
        "",
        canonical_headers,
        signed_headers,
        payload_hash,
    ])
    scope = f"{date_stamp}/{AWS_REGION}/s3/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])
    signature = hmac.new(
        signing_key(AWS_SECRET_ACCESS_KEY, date_stamp, AWS_REGION),
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    authorization = (
        "AWS4-HMAC-SHA256 "
        f"Credential={AWS_ACCESS_KEY_ID}/{scope}, "
        f"SignedHeaders={signed_headers}, "
        f"Signature={signature}"
    )
    req = urllib.request.Request(
        bucket_url,
        data=b"",
        method="PUT",
        headers={
            "Authorization": authorization,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status not in (200, 204):
                fail(f"bucket create returned HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        if exc.code != 409:
            raise
    log("s3", f"created bucket {S3_BUCKET_NAME}")


def multipart_post(url, fields, file_name, data):
    boundary = "----nvfc-demo-" + uuid.uuid4().hex
    chunks = []
    for key, value in fields.items():
        chunks.extend([
            f"--{boundary}\r\n".encode("utf-8"),
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8"),
            str(value).encode("utf-8"),
            b"\r\n",
        ])
    chunks.extend([
        f"--{boundary}\r\n".encode("utf-8"),
        (
            f'Content-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8"),
        data,
        b"\r\n",
        f"--{boundary}--\r\n".encode("utf-8"),
    ])
    body = b"".join(chunks)
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status not in (200, 201, 204):
            fail(f"pre-signed POST returned HTTP {resp.status}")


def presign(operation, blob_id, participant):
    log(participant, f"requesting pre-signed {operation} URL for blob {blob_id}")
    payload = {"operation": operation, "blob_id": blob_id, "bucket_name": S3_BUCKET_NAME}
    response = tracker_json("POST", "/api/v1/s3/presigned-url", payload, participant=participant)
    if response.get("status") != "success":
        fail(f"pre-sign failed: {response}")
    log("tracker", f"returned pre-signed {response['operation']} URL for {response['key']}")
    return response


def upload_blob(blob_id, content, participant):
    access = presign("post", blob_id, participant)
    log(participant, f"posting object {blob_id} to s3 using pre-signed URL")
    multipart_post(access["url"], access["fields"], blob_id, content)
    log("s3", f"accepted object {blob_id}")
    response = tracker_json("POST", "/api/v1/s3", {"blob_id": blob_id, "Key": blob_id}, participant=participant)
    if response.get("status") != "success":
        fail(f"tracker upload notification failed: {response}")
    log(participant, f"notified tracker that object {blob_id} is uploaded")


def download_blob(blob_id, participant):
    access = presign("get", blob_id, participant)
    log(participant, f"downloading model blob {blob_id} from s3")
    with urllib.request.urlopen(access["url"], timeout=30) as resp:
        data = resp.read()
    log("s3", f"served object {blob_id} to {participant}")
    return data


def register_submission(participant, custom_field, parent_ids=None):
    response = tracker_json(
        "POST",
        "/api/v1/submission",
        {
            "experiment": EXPERIMENT,
            "parent_id_list": parent_ids or [],
            "custom_field": custom_field,
        },
        participant=participant,
    )
    if response.get("status") != "success":
        fail(f"submission registration failed: {response}")
    return response["submission"]


def init_tracker_model():
    log("admin", "resetting tracker state")
    tracker_json("POST", "/api/v1/admin/refresh", {}, participant="demo-admin")
    log("admin", f"seeding project={PROJECT} study={STUDY} participants=client-a,client-b")
    tracker_json(
        "POST",
        "/api/v1/admin/seed",
        {"project": PROJECT, "study": STUDY, "participants": ["client-a", "client-b"]},
        participant="demo-admin",
    )
    log("admin", f"creating experiment={EXPERIMENT}")
    tracker_json(
        "POST",
        "/api/v1/admin/experiment",
        {
            "project": PROJECT,
            "study": STUDY,
            "experiment": EXPERIMENT,
            "participants": {"client-a": "trainer", "client-b": "trainer"},
        },
        participant="demo-admin",
    )
    log("admin", "registering root model metadata with tracker")
    model = register_submission("demo-admin", {"kind": "model", "round": 0}, [])
    upload_blob(model["blob_id"], MODEL_PAYLOAD, "demo-admin")
    log("admin", f"root model submission={model['id']} blob={model['blob_id']} is uploaded")
    write_artifact("root-model.json", model)
    print(json.dumps(model), flush=True)


def run_client(name):
    log(name, "starting client workflow")
    log(name, "asking tracker for current root model")
    root = tracker_json("GET", f"/api/v1/submission/root?experiment={urllib.parse.quote(EXPERIMENT)}", participant=name)
    if root.get("status") != "success":
        fail(f"{name}: tracker did not return a model: {root}")
    model = root["submission"]
    downloaded = download_blob(model["blob_id"], name)
    if downloaded != MODEL_PAYLOAD:
        fail(f"{name}: downloaded model payload did not match")
    log(name, f"received model submission={model['id']} blob={model['blob_id']}")

    log(name, "registering trained result metadata with tracker")
    result = register_submission(
        name,
        {"kind": "client-result", "client": name},
        [model["id"]],
    )
    upload_blob(result["blob_id"], f"{name} result for {model['blob_id']}".encode("utf-8"), name)
    log(name, f"completed result submission={result['id']} blob={result['blob_id']}")
    write_artifact(f"{name}-result.json", result)
    print(json.dumps(result), flush=True)


def verify():
    log("verifier", "asking tracker for all submissions")
    response = tracker_json("GET", f"/api/v1/submission?experiment={urllib.parse.quote(EXPERIMENT)}")
    if response.get("status") != "success":
        fail(f"submission list failed: {response}")
    submissions = response.get("submission_list", [])
    client_results = [
        sub for sub in submissions
        if sub.get("custom_field", {}).get("kind") == "client-result"
    ]
    uploaded_results = [sub for sub in client_results if sub.get("state") == "uploaded"]
    result = {"submissions": submissions}
    write_artifact("final-submissions.json", result)
    print(json.dumps(result, indent=2, sort_keys=True), flush=True)
    if len(uploaded_results) != 2:
        fail(f"expected 2 uploaded client result objects, found {len(uploaded_results)}")
    for sub in uploaded_results:
        data = download_blob(sub["blob_id"], "demo-admin")
        if not data:
            fail(f"uploaded object {sub['blob_id']} was empty")
        log("verifier", f"confirmed s3 object exists for blob {sub['blob_id']}")
    log("verifier", "tracker shows both client result objects are uploaded")


command = sys.argv[1]
if command == "wait-minio":
    wait_http(f"{S3_ENDPOINT_URL}/minio/health/ready", "minio")
elif command == "wait-tracker":
    wait_http(f"{TRACKER_URL}/api/v1/healthz", "tracker")
elif command == "create-bucket":
    create_bucket()
elif command == "init-model":
    init_tracker_model()
elif command == "client":
    run_client(sys.argv[2])
elif command == "verify":
    verify()
else:
    fail(f"unknown command: {command}")
PY

export TRACKER_URL
export S3_ENDPOINT_URL
export S3_BUCKET_NAME
export AWS_ACCESS_KEY_ID
export AWS_SECRET_ACCESS_KEY
export AWS_REGION
export S3_CREATE_BUCKET
export DEMO_PROJECT
export DEMO_STUDY
export DEMO_EXPERIMENT
export MODEL_PAYLOAD
export LOG_DIR

if [[ "${S3_BACKEND}" == "minio" ]]; then
  info "starting MinIO on ${S3_ENDPOINT_URL}"
  docker rm -f "${MINIO_CONTAINER}" >/dev/null 2>&1 || true
  docker run -d \
    --name "${MINIO_CONTAINER}" \
    -p "${MINIO_HOST}:${MINIO_PORT}:9000" \
    -p "${MINIO_HOST}:${MINIO_CONSOLE_PORT}:9001" \
    -e "MINIO_ROOT_USER=${AWS_ACCESS_KEY_ID}" \
    -e "MINIO_ROOT_PASSWORD=${AWS_SECRET_ACCESS_KEY}" \
    "${MINIO_IMAGE}" \
    server /data --console-address ":9001" >/dev/null
  docker logs -f "${MINIO_CONTAINER}" 2>&1 | stream_prefixed "minio" &
  MINIO_LOG_PID=$!
  python "${WORK_DIR}/demo_helper.py" wait-minio
else
  info "using Ceph RGW S3 endpoint ${S3_ENDPOINT_URL}"
fi

if [[ "${S3_CREATE_BUCKET}" == "1" ]]; then
  info "creating S3 bucket ${S3_BUCKET_NAME}"
  python "${WORK_DIR}/demo_helper.py" create-bucket
else
  info "using pre-created Ceph RGW bucket ${S3_BUCKET_NAME}"
fi

info "building Go tracker"
GOCACHE="${GOCACHE:-${WORK_DIR}/go-build-cache}" go build -o "${WORK_DIR}/nvfc-server" "${ROOT_DIR}/cmd/nvfc-server"

info "starting Go tracker on ${TRACKER_URL}"
: >"${WORK_DIR}/tracker.log"
(
  cd "${ROOT_DIR}"
  NVFC_ADDR="${TRACKER_HOST}:${TRACKER_PORT}" \
    S3_ENDPOINT_URL="${S3_ENDPOINT_URL}" \
    S3_BUCKET_NAME="${S3_BUCKET_NAME}" \
    AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID}" \
    AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY}" \
    AWS_REGION="${AWS_REGION}" \
    "${WORK_DIR}/nvfc-server"
) >"${WORK_DIR}/tracker.log" 2>&1 &
TRACKER_PID=$!
tail -n +1 -F "${WORK_DIR}/tracker.log" 2>/dev/null | stream_prefixed "tracker" &
TRACKER_LOG_PID=$!
sleep 0.2
if ! kill -0 "${TRACKER_PID}" >/dev/null 2>&1; then
  printf 'tracker failed to start; see log:\n' >&2
  cat "${WORK_DIR}/tracker.log" >&2 || true
  exit 1
fi

python "${WORK_DIR}/demo_helper.py" wait-tracker
python "${WORK_DIR}/demo_helper.py" init-model

info "starting two demo clients"
python "${WORK_DIR}/demo_helper.py" client client-a &
CLIENT_A_PID=$!
python "${WORK_DIR}/demo_helper.py" client client-b &
CLIENT_B_PID=$!
wait "${CLIENT_A_PID}"
wait "${CLIENT_B_PID}"

info "verifying tracker received both uploaded client objects"
python "${WORK_DIR}/demo_helper.py" verify

info "demo succeeded"
