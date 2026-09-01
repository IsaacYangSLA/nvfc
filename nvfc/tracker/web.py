from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import db
from .models import (
    Certificate,
    Experiment,
    Participant,
    ParticipantRole,
    Plan,
    Project,
    Study,
    Submission,
    SubmissionCustomField,
    VitalSign,
    VitalSignCustomField,
)

web = Blueprint("web", __name__, url_prefix="/admin")


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str = "text"
    required: bool = False
    option_model: type[db.Model] | None = None
    placeholder: str = ""
    help_text: str = ""
    preserve_blank: bool = False


@dataclass(frozen=True)
class RelationshipField:
    name: str
    label: str
    option_model: type[db.Model]
    help_text: str = ""
    exclude_self: bool = False


@dataclass(frozen=True)
class Resource:
    key: str
    title: str
    singular: str
    model: type[db.Model]
    fields: tuple[Field, ...]
    list_fields: tuple[str, ...]
    relationships: tuple[RelationshipField, ...] = field(default_factory=tuple)
    defaults: dict[str, Callable[[], Any]] = field(default_factory=dict)
    description: str = ""


COMMON_FIELDS = (
    Field("name", "Name"),
    Field("description", "Description", kind="textarea"),
)


RESOURCES = {
    resource.key: resource
    for resource in (
        Resource(
            "projects",
            "Projects",
            "project",
            Project,
            COMMON_FIELDS + (Field("cert_id", "Certificate", kind="select", option_model=Certificate),),
            ("id", "name", "cert_id", "description", "created_at"),
            description="Top-level federated computing projects.",
        ),
        Resource(
            "studies",
            "Studies",
            "study",
            Study,
            COMMON_FIELDS
            + (
                Field("project_id", "Project", kind="select", required=True, option_model=Project),
                Field("blob_id", "Blob ID"),
            ),
            ("id", "name", "project_id", "blob_id", "created_at"),
            relationships=(
                RelationshipField(
                    "participants",
                    "Participants",
                    Participant,
                    "Select every participant enrolled in this study.",
                ),
            ),
            description="A project-specific study and its enrolled participants.",
        ),
        Resource(
            "experiments",
            "Experiments",
            "experiment",
            Experiment,
            COMMON_FIELDS
            + (
                Field("study_id", "Study", kind="select", required=True, option_model=Study),
                Field("blob_id", "Blob ID"),
            ),
            ("id", "name", "study_id", "blob_id", "created_at"),
            description="A concrete run within a study.",
        ),
        Resource(
            "participants",
            "Participants",
            "participant",
            Participant,
            COMMON_FIELDS
            + (
                Field("project_id", "Project", kind="select", required=True, option_model=Project),
                Field("cert_id", "Certificate", kind="select", option_model=Certificate),
            ),
            ("id", "name", "project_id", "cert_id", "created_at"),
            description="Clients registered under a project.",
        ),
        Resource(
            "participant-roles",
            "Participant roles",
            "participant role",
            ParticipantRole,
            COMMON_FIELDS
            + (
                Field("pct_id", "Participant", kind="select", required=True, option_model=Participant),
                Field("exp_id", "Experiment", kind="select", required=True, option_model=Experiment),
                Field("role", "Role", placeholder="trainer, aggregator, …"),
            ),
            ("id", "name", "pct_id", "exp_id", "role", "created_at"),
            description="The role assigned to a participant for an experiment.",
        ),
        Resource(
            "plans",
            "Plans",
            "plan",
            Plan,
            COMMON_FIELDS
            + (
                Field("exp_id", "Experiment", kind="select", required=True, option_model=Experiment),
                Field("action", "Action", placeholder="wait, go, pause, resume, end"),
                Field("effective_time", "Effective time", kind="datetime", required=True),
            ),
            ("id", "name", "exp_id", "action", "effective_time", "created_at"),
            defaults={"effective_time": lambda: datetime.now().astimezone()},
            description="Scheduled actions for experiments.",
        ),
        Resource(
            "submissions",
            "Submissions",
            "submission",
            Submission,
            (
                Field("id", "ID", placeholder="Generated when left blank"),
                Field("pct_id", "Participant", kind="select", required=True, option_model=Participant),
                Field("exp_id", "Experiment", kind="select", required=True, option_model=Experiment),
                Field("state", "State", required=True, placeholder="registered"),
                Field("blob_id", "Blob ID", placeholder="Generated when left blank"),
            ),
            ("id", "pct_id", "exp_id", "state", "blob_id", "created_at"),
            relationships=(
                RelationshipField(
                    "parents",
                    "Parent submissions",
                    Submission,
                    "Select the submissions that this result derives from.",
                    exclude_self=True,
                ),
            ),
            defaults={
                "id": lambda: str(uuid.uuid4()),
                "blob_id": lambda: str(uuid.uuid4()),
                "state": lambda: "registered",
            },
            description="Participant results and their lineage.",
        ),
        Resource(
            "submission-fields",
            "Submission fields",
            "submission field",
            SubmissionCustomField,
            (
                Field("sub_id", "Submission", kind="select", required=True, option_model=Submission),
                Field("key_name", "Key"),
                Field("value_type", "Value type", placeholder="str, int, float, bool"),
                Field("value_string", "Value", kind="textarea"),
            ),
            ("id", "sub_id", "key_name", "value_type", "value_string"),
            description="Typed metadata attached to submissions.",
        ),
        Resource(
            "vital-signs",
            "Vital signs",
            "vital sign",
            VitalSign,
            (Field("participant_id", "Participant", kind="select", required=True, option_model=Participant),),
            ("id", "participant_id", "created_at"),
            description="Monitoring samples reported by participants.",
        ),
        Resource(
            "vital-sign-fields",
            "Vital sign fields",
            "vital sign field",
            VitalSignCustomField,
            (
                Field("vital_sign_id", "Vital sign", kind="select", required=True, option_model=VitalSign),
                Field("key_name", "Key"),
                Field("value_type", "Value type", placeholder="str, int, float, bool"),
                Field("value_string", "Value", kind="textarea"),
            ),
            ("id", "vital_sign_id", "key_name", "value_type", "value_string"),
            description="Typed values within a vital-sign sample.",
        ),
        Resource(
            "certificates",
            "Certificates",
            "certificate",
            Certificate,
            COMMON_FIELDS
            + (
                Field("fingerprint", "Fingerprint"),
                Field("issuer", "Issuer"),
                Field("subject", "Subject"),
                Field("role", "Role", placeholder="root, subca, client, server"),
                Field("s_crt", "Certificate PEM", kind="textarea"),
                Field(
                    "s_prv",
                    "Private key PEM",
                    kind="secret",
                    preserve_blank=True,
                    help_text="Leave blank while editing to retain the stored private key.",
                ),
            ),
            ("id", "name", "subject", "issuer", "role", "fingerprint", "created_at"),
            description="Certificate material associated with projects and participants.",
        ),
    )
}


def get_resource(resource_key: str) -> Resource:
    resource = RESOURCES.get(resource_key)
    if resource is None:
        abort(404)
    return resource


def get_record(resource: Resource, record_id: str):
    identity: str | int = record_id
    if resource.model is not Submission:
        try:
            identity = int(record_id)
        except ValueError:
            abort(404)
    record = db.session.get(resource.model, identity)
    if record is None:
        abort(404)
    return record


def option_label(record) -> str:
    name = getattr(record, "name", None)
    subject = getattr(record, "subject", None)
    state = getattr(record, "state", None)
    descriptor = name or subject or state
    return f"{record.id} — {descriptor}" if descriptor else str(record.id)


def format_value(record, field_name: str) -> str:
    value = getattr(record, field_name)
    if value is None or value == "":
        return "—"
    if isinstance(value, datetime):
        if value.tzinfo:
            return value.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value)


def field_value(record, form_field: Field) -> str:
    value = getattr(record, form_field.name, None) if record is not None else None
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M")
    return str(value)


def field_options(form_field: Field):
    if form_field.option_model is None:
        return []
    return db.session.scalars(select(form_field.option_model).order_by(form_field.option_model.id)).all()


def relationship_options(relationship: RelationshipField, record=None):
    records = db.session.scalars(select(relationship.option_model).order_by(relationship.option_model.id)).all()
    if relationship.exclude_self and record is not None:
        records = [candidate for candidate in records if candidate.id != record.id]
    return records


def apply_form(resource: Resource, record, *, creating: bool) -> list[str]:
    errors = []
    for form_field in resource.fields:
        raw_value = request.form.get(form_field.name, "")
        value = raw_value.strip() if form_field.kind != "textarea" else raw_value
        if not value:
            default_factory = resource.defaults.get(form_field.name) if creating else None
            if default_factory:
                setattr(record, form_field.name, default_factory())
                continue
            if form_field.required:
                errors.append(f"{form_field.label} is required.")
                continue
            if not creating and form_field.preserve_blank:
                continue
            setattr(record, form_field.name, None)
            continue
        try:
            if form_field.kind == "select":
                value = int(value) if form_field.option_model is not Submission else value
                if db.session.get(form_field.option_model, value) is None:
                    raise ValueError("selected record does not exist")
            elif form_field.kind == "datetime":
                value = datetime.fromisoformat(value)
            setattr(record, form_field.name, value)
        except (TypeError, ValueError) as exc:
            errors.append(f"{form_field.label}: {exc}.")

    for relationship in resource.relationships:
        selected = []
        for raw_identity in request.form.getlist(relationship.name):
            identity: str | int = raw_identity
            if relationship.option_model is not Submission:
                try:
                    identity = int(raw_identity)
                except ValueError:
                    errors.append(f"{relationship.label}: invalid selection.")
                    continue
            related_record = db.session.get(relationship.option_model, identity)
            if related_record is None:
                errors.append(f"{relationship.label}: selected record does not exist.")
            elif relationship.exclude_self and related_record is record:
                errors.append(f"{relationship.label}: a record cannot reference itself.")
            else:
                selected.append(related_record)
        setattr(record, relationship.name, selected)
    return errors


def render_form(resource: Resource, record=None, status=200):
    selected_relationships = {
        relationship.name: {str(item.id) for item in getattr(record, relationship.name, [])}
        for relationship in resource.relationships
    }
    return (
        render_template(
            "admin/form.html",
            resource=resource,
            resources=RESOURCES.values(),
            record=record,
            field_options=field_options,
            relationship_options=relationship_options,
            option_label=option_label,
            field_value=field_value,
            selected_relationships=selected_relationships,
        ),
        status,
    )


@web.route("/")
def dashboard():
    counts = {
        key: db.session.scalar(select(func.count()).select_from(resource.model))
        for key, resource in RESOURCES.items()
    }
    return render_template("admin/dashboard.html", resources=RESOURCES.values(), counts=counts)


@web.route("/<resource_key>/")
def list_records(resource_key):
    resource = get_resource(resource_key)
    records = db.session.scalars(select(resource.model).order_by(resource.model.id.desc())).all()
    return render_template(
        "admin/list.html",
        resource=resource,
        resources=RESOURCES.values(),
        records=records,
        format_value=format_value,
    )


@web.route("/<resource_key>/new", methods=["GET", "POST"])
def create_record(resource_key):
    resource = get_resource(resource_key)
    record = resource.model()
    if request.method == "GET":
        for name, default_factory in resource.defaults.items():
            setattr(record, name, default_factory())
        return render_form(resource, record)

    errors = apply_form(resource, record, creating=True)
    if errors:
        for error in errors:
            flash(error, "error")
        return render_form(resource, record, 400)
    try:
        db.session.add(record)
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        flash(f"Could not create {resource.singular}: {constraint_message(exc)}", "error")
        return render_form(resource, record, 400)
    flash(f"Created {resource.singular} {record.id}.", "success")
    return redirect(url_for("web.list_records", resource_key=resource.key))


@web.route("/<resource_key>/<record_id>/edit", methods=["GET", "POST"])
def edit_record(resource_key, record_id):
    resource = get_resource(resource_key)
    record = get_record(resource, record_id)
    if request.method == "GET":
        return render_form(resource, record)

    errors = apply_form(resource, record, creating=False)
    if errors:
        for error in errors:
            flash(error, "error")
        return render_form(resource, record, 400)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        flash(f"Could not update {resource.singular}: {constraint_message(exc)}", "error")
        return render_form(resource, record, 400)
    flash(f"Updated {resource.singular} {record.id}.", "success")
    return redirect(url_for("web.list_records", resource_key=resource.key))


@web.post("/<resource_key>/<record_id>/delete")
def delete_record(resource_key, record_id):
    resource = get_resource(resource_key)
    record = get_record(resource, record_id)
    try:
        db.session.delete(record)
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        flash(f"Could not delete {resource.singular}: {constraint_message(exc)}", "error")
    else:
        flash(f"Deleted {resource.singular} {record_id}.", "success")
    return redirect(url_for("web.list_records", resource_key=resource.key))


def constraint_message(exc: IntegrityError) -> str:
    message = str(exc.orig).strip()
    return message or "a related record still references it"
