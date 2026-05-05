from urllib.parse import unquote_plus

from flask import Blueprint, current_app, jsonify, request

from ..utils.blob_store import BlobStoreConfigurationError, BlobStoreManager
from .managers import (
    CertAdm,
    PlanAdm,
    StudyAdm,
    ExpAdm,
    SubmissionManager,
    SystemManager,
    VitalSignManager,
)

submission = Blueprint("submission", __name__, url_prefix="/api/v1/submission")
s3 = Blueprint("s3", __name__, url_prefix="/api/v1/s3")
admin = Blueprint("admin", __name__, url_prefix="/api/v1/admin")
routine = Blueprint("routine", __name__, url_prefix="/api/v1/routine")


def get_mandatory_headers(headers):
    project = headers.get("X-Project")
    if not project:
        return None
    study = headers.get("X-Study")
    if not study:
        return None
    pct = headers.get("X-Pct")
    if not pct:
        return None
    return (project, study, pct)


def get_experiment_name(payload=None):
    payload = payload or {}
    return (
        request.headers.get("X-Experiment")
        or request.args.get("experiment")
        or payload.get("experiment")
        or payload.get("exp_name")
    )


def get_blob_key(payload):
    key = payload.get("key") or payload.get("Key")
    if key:
        return str(key)
    blob_id = payload.get("blob_id") or payload.get("BlobId")
    if not blob_id:
        raise ValueError("Either key or blob_id is required.")
    key_prefix = (current_app.config.get("S3_KEY_PREFIX") or "").strip("/")
    if key_prefix:
        return f"{key_prefix}/{blob_id}"
    return str(blob_id)


def get_bucket_name(payload):
    return (
        current_app.config.get("S3_BUCKET_NAME")
        or current_app.config.get("BLOB_BUCKET_NAME")
        or payload.get("bucket_name")
        or payload.get("bucket")
        or payload.get("Bucket")
    )


def get_event_key(payload):
    key = payload.get("Key") or payload.get("key")
    if key:
        return unquote_plus(key)
    records = payload.get("Records") or []
    if not records:
        return None
    object_info = records[0].get("s3", {}).get("object", {})
    key = object_info.get("key")
    if not key:
        return None
    return unquote_plus(key)


def blob_id_from_key(key):
    return key.rstrip("/").split("/")[-1]


def error_response(message, status_code=400):
    return jsonify({"status": "error", "message": message}), status_code


@submission.route("", methods=["GET", "POST"])
def submit():
    key_tuple = get_mandatory_headers(request.headers)
    if not key_tuple:
        return error_response("X-Project, X-Study, and X-Pct headers are required.")
    req = request.get_json(silent=True) or {}
    exp_name = get_experiment_name(req)
    if not exp_name:
        return error_response("Experiment name is required.")
    if request.method == "GET":
        return jsonify({"status": "success", "submission_list": SubmissionManager.get_all(exp_name, *key_tuple)})
    req.pop("experiment", None)
    req.pop("exp_name", None)
    result = SubmissionManager.insert_entry(exp_name, *key_tuple, **req)
    if result is None:
        return jsonify({"status": "error"})
    return jsonify({"status": "success", "submission": result})


@submission.route("/<sub_id>/custom_field")
def get_custom_field(sub_id):
    custom_field = SubmissionManager.get_custom_field(sub_id)
    return jsonify({"status": "success", "custom_field": custom_field})


@submission.route("/<sub_id>/parent")
def parents(sub_id):
    parent_list = SubmissionManager.get_parents(sub_id)
    return jsonify({"status": "success", "parent_list": parent_list})


@submission.route("/<sub_id>/child")
def children(sub_id):
    child_list = SubmissionManager.get_children(sub_id)
    return jsonify({"status": "success", "child_list": child_list})


@submission.route("/root")
def get_root():
    key_tuple = get_mandatory_headers(request.headers)
    if not key_tuple:
        return error_response("X-Project, X-Study, and X-Pct headers are required.")
    req = request.get_json(silent=True) or {}
    exp_name = get_experiment_name(req)
    if not exp_name:
        return error_response("Experiment name is required.")
    result = SubmissionManager.get_root(exp_name, *key_tuple)
    if result is None:
        return jsonify({"status": "error"})
    return jsonify({"status": "success", "submission": result})


@admin.route("/provision", methods=["POST"])
def provision():
    req = request.json
    issuer = req.pop("issuer", None)
    subject = req.pop("subject", "")
    result = CertManager.store_new_entry(issuer, subject, **req)
    if result is None:
        return jsonify({"status": "error"})
    return jsonify(
        {
            "status": "success",
            "certificate": {"cert": result.s_crt.decode("utf-8"), "key": result.s_prv.decode("utf-8")},
        }
    )


@admin.route("/refresh")
def refresh():
    SystemManager.init_backend()
    return jsonify({"status": "success"})


@admin.route("/plan", methods=["POST"])
def add_plan():
    req = request.json
    result = PlanManager.store_new_entry(**req)
    if result is None:
        return jsonify({"status": "error"})
    return jsonify({"status": "success", "plan": result})


@admin.route("/seed", methods=["POST"])
def seed():
    req = request.json
    project = req.get("project")
    study = req.get("study")
    participants = req.get("participants")
    result = SeedManager.store_new_entry(project=project, study=study, participants=participants)
    if result is None:
        return jsonify({"status": "error"})
    return jsonify({"status": "success", "project": result})


@admin.route("/study", methods=["POST"])
def add_study():
    headers = request.headers
    project = headers.get("X-Project")
    if not project:
        return jsonify({"status": "error"})
    req = request.json
    result = StudyManager.new_entry(project=project, **req)
    if result is None:
        return jsonify({"status": "error"})
    return jsonify({"status": "success", "study": result})


@routine.route("/vital_sign", methods=["POST"])
def vital_sign():
    headers = request.headers
    project = headers.get("X-Project")
    if not project:
        return jsonify({"status": "error"})
    study = headers.get("X-Study")
    if not study:
        return jsonify({"status": "error"})
    pct = headers.get("X-Pct")
    if not pct:
        return jsonify({"status": "error"})
    req = request.json
    key_tuple = (
        project,
        study,
        pct,
    )
    result = VitalSignManager.insert_entry(*key_tuple, **req)
    if result is None:
        return jsonify({"status": "error"})
    exp = ExpAdm.get_current_exp(study, pct)
    result = PlanAdm.get_current_plan(exp.name, study_name=study, project_name=project)
    if result is None:
        return jsonify({"status": "error", "plan": None})
    return jsonify({"status": "success", "plan": result})


@s3.route("", methods=["POST"])
def s3_done():
    req = request.get_json(silent=True) or {}
    key = get_event_key(req)
    blob_id = req.get("blob_id") or req.get("BlobId") or (blob_id_from_key(key) if key else None)
    if not blob_id:
        return error_response("Unable to determine uploaded blob id.")
    result = SubmissionManager.update_state(blob_id, "uploaded")
    if result is None:
        return error_response("Submission blob was not found.", status_code=404)
    return jsonify({"status": "success"})


@s3.route("/presigned-url", methods=["POST"])
@s3.route("/presigned_url", methods=["POST"])
@s3.route("/presigned", methods=["POST"])
def s3_presigned_url():
    req = request.get_json(silent=True) or {}
    try:
        blob_store = BlobStoreManager.from_config(current_app.config, bucket_name=get_bucket_name(req))
        presigned_access = blob_store.create_presigned_access(
            req.get("operation"),
            get_blob_key(req),
            expires_in=req.get("expires_in"),
            fields=req.get("fields"),
            conditions=req.get("conditions"),
            params=req.get("params"),
        )
    except (BlobStoreConfigurationError, ValueError) as exc:
        return error_response(str(exc))
    except Exception as exc:
        return error_response(str(exc), status_code=500)

    response = {"status": "success"}
    response.update(presigned_access)
    if presigned_access["operation"] == "post":
        response["presigned_post"] = {
            "url": presigned_access["url"],
            "fields": presigned_access["fields"],
        }
    return jsonify(response)
