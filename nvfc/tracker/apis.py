from urllib.parse import unquote_plus

from flask import Blueprint, current_app, jsonify, request

from ..utils.blob_store import BlobStoreConfigurationError, BlobStoreManager
from .managers import (
    CertAdm,
    ExpAdm,
    PlanAdm,
    StudyAdm,
    SubmissionManager,
    SystemManager,
    VitalSignManager,
)

system = Blueprint("system", __name__, url_prefix="/api/v1")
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


@system.route("/healthz")
def healthz():
    return jsonify({"status": "success"})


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
        return error_response("Unable to register submission.")
    return jsonify({"status": "success", "submission": result})


@submission.route("/<sub_id>/custom_field")
def get_custom_field(sub_id):
    custom_field = SubmissionManager.get_custom_field(sub_id)
    if custom_field is None:
        return error_response("Submission was not found.", status_code=404)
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
    req = request.get_json(silent=True) or {}
    issuer = req.pop("issuer", None)
    subject = req.pop("subject", "")
    try:
        result = CertAdm.store_new_entry(issuer, subject, **req)
    except (RuntimeError, ValueError) as exc:
        return error_response(str(exc))
    if result is None:
        return error_response("Unable to provision certificate.")
    return jsonify(
        {
            "status": "success",
            "certificate": {"cert": result.s_crt, "key": result.s_prv},
        }
    )


@admin.route("/refresh", methods=["GET", "POST"])
def refresh():
    SystemManager.init_backend()
    return jsonify({"status": "success"})


@admin.route("/plan", methods=["POST"])
def add_plan():
    req = request.get_json(silent=True) or {}
    result = PlanAdm.insert_entry(**req)
    if result is None:
        return error_response("Unable to add plan.")
    return jsonify({"status": "success", "plan": result})


@admin.route("/seed", methods=["POST"])
def seed():
    req = request.get_json(silent=True) or {}
    project = req.get("project")
    study = req.get("study") or req.get("study_name")
    result = StudyAdm.upsert(project, study, req.get("participants"))
    if result is None:
        return error_response("project and study are required.")
    return jsonify({"status": "success", "project": project, "study": result})


@admin.route("/study", methods=["POST"])
def add_study():
    req = request.get_json(silent=True) or {}
    project = request.headers.get("X-Project") or req.get("project")
    study = req.get("study") or req.get("study_name") or req.get("name")
    result = StudyAdm.upsert(project, study, req.get("participants"))
    if result is None:
        return error_response("project and study are required.")
    return jsonify({"status": "success", "study": result})


@admin.route("/experiment", methods=["POST"])
def add_experiment():
    req = request.get_json(silent=True) or {}
    project = request.headers.get("X-Project") or req.get("project") or req.get("project_name")
    study = request.headers.get("X-Study") or req.get("study") or req.get("study_name")
    experiment = req.get("experiment") or req.get("exp_name") or req.get("name")
    if not (project and study and experiment):
        return error_response("project, study, and experiment are required.")
    result = ExpAdm.insert_entry(experiment, study, project, participants=req.get("participants"))
    if result is None:
        return error_response("Unable to add experiment.")
    return jsonify({"status": "success", "experiment": result})


@routine.route("/vital_sign", methods=["POST"])
def vital_sign():
    key_tuple = get_mandatory_headers(request.headers)
    if not key_tuple:
        return error_response("X-Project, X-Study, and X-Pct headers are required.")
    req = request.get_json(silent=True) or {}
    result = VitalSignManager.insert_entry(*key_tuple, **req)
    if result is None:
        return error_response("Unknown participant.")
    project, study, pct = key_tuple
    exp_name = get_experiment_name(req)
    if not exp_name:
        exp = ExpAdm.get_current_exp(study, pct)
        if exp is None:
            return jsonify({"status": "success", "plan": None})
        exp_name = exp.name
    plan = PlanAdm.get_current_plan(exp_name, study_name=study, project_name=project)
    return jsonify({"status": "success", "plan": plan})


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
