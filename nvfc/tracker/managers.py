import uuid
from datetime import datetime

from sqlalchemy import select

from ..utils.cert_utils import SimpleCert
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
    utcnow,
)


def _pem_str(value):
    return value.decode("utf-8") if isinstance(value, bytes) else value


def _pem_bytes(value):
    return value.encode("utf-8") if isinstance(value, str) else value


def get_custom_field(model, id):
    instance = db.session.get(model, id)
    if instance is None:
        return None
    custom_field = dict()
    for cf in instance.custom_field_list:
        if cf.value_type == "bool":
            custom_field[cf.key_name] = cf.value_string == "True"
        elif cf.value_type == "int":
            custom_field[cf.key_name] = int(cf.value_string)
        elif cf.value_type == "float":
            custom_field[cf.key_name] = float(cf.value_string)
        else:
            custom_field[cf.key_name] = cf.value_string
    return custom_field


def get_exp_by_key_tuple(exp_name, *key_tuple):
    return db.session.scalars(
        select(Experiment)
        .join(Study)
        .join(Project)
        .where(Project.name == key_tuple[0], Study.name == key_tuple[1], Experiment.name == exp_name)
    ).first()


def get_pct_by_key_tuple(*key_tuple):
    return db.session.scalars(
        select(Participant).join(Project).where(Project.name == key_tuple[0], Participant.name == key_tuple[2])
    ).first()


class SubmissionManager:
    @staticmethod
    def insert_entry(exp_name, *key_tuple, **kwargs):
        _exp = get_exp_by_key_tuple(exp_name, *key_tuple)
        if not _exp:
            return None
        _pct = get_pct_by_key_tuple(*key_tuple)
        if not _pct:
            return None
        id = str(uuid.uuid4())
        blob_id = str(uuid.uuid4())
        custom_field = kwargs.pop("custom_field", None) or {}
        parent_id_list = kwargs.pop("parent_id_list", None) or []
        submission = Submission(id=id, blob_id=blob_id, state="registered", pct_id=_pct.id, exp_id=_exp.id)
        for parent_id in parent_id_list:
            parent = db.session.get(Submission, parent_id)
            if parent is None:
                db.session.rollback()
                return None
            submission.parents.append(parent)
        for k, v in custom_field.items():
            sub_cf = SubmissionCustomField(key_name=k, value_type=v.__class__.__name__, value_string=str(v), sub_id=id)
            db.session.add(sub_cf)
        db.session.add(submission)
        db.session.commit()
        return submission

    @staticmethod
    def update_state(blob_id, state):
        _sub = db.session.scalars(select(Submission).filter_by(blob_id=blob_id)).first()
        if not _sub:
            return None
        _sub.state = state
        db.session.commit()
        return _sub

    @staticmethod
    def get_custom_field(sub_id):
        return get_custom_field(Submission, sub_id)

    @staticmethod
    def get_all(exp_name, *key_tuple):
        _exp = get_exp_by_key_tuple(exp_name, *key_tuple)
        if not _exp:
            return []
        return db.session.scalars(
            select(Submission).where(Submission.exp_id == _exp.id).order_by(Submission.created_at)
        ).all()

    @staticmethod
    def get_parents(sub_id):
        _sub = db.session.get(Submission, sub_id)
        return _sub.parents if _sub else []

    @staticmethod
    def get_children(sub_id):
        _sub = db.session.get(Submission, sub_id)
        return _sub.children if _sub else []

    @staticmethod
    def get_root(exp_name, *key_tuple):
        _exp = get_exp_by_key_tuple(exp_name, *key_tuple)
        if not _exp:
            return None
        return db.session.scalars(
            select(Submission).where(Submission.exp_id == _exp.id).order_by(Submission.created_at).limit(1)
        ).first()


class CertAdm:
    @staticmethod
    def store_new_entry(issuer, subject, cert_type=None, **kwargs):
        if not subject:
            return None
        my_cert = SimpleCert(subject)
        if issuer is None:
            cert_type = cert_type or "root"
        else:
            issuer_entry = CertAdm.get_cert(subject=issuer)
            if issuer_entry is None:
                return None
            issuer_cert = SimpleCert(issuer, s_crt=_pem_bytes(issuer_entry.s_crt), s_prv=_pem_bytes(issuer_entry.s_prv))
            my_cert.set_issuer_simple_cert(issuer_cert)
            cert_type = cert_type or "client"
        my_cert.create_cert(cert_type)
        my_cert.serialize()
        cert = Certificate(
            issuer=issuer or subject,
            subject=subject,
            s_crt=_pem_str(my_cert.s_crt),
            s_prv=_pem_str(my_cert.s_prv),
            role=cert_type,
            fingerprint=my_cert.sha1_fingerprint_str,
        )
        db.session.add(cert)
        db.session.commit()
        return cert

    @staticmethod
    def get_cert(subject):
        return db.session.scalars(select(Certificate).filter_by(subject=subject)).first()


class SystemManager:
    @staticmethod
    def init_backend():
        db.drop_all()
        db.create_all()
        return True


class StudyAdm:
    @staticmethod
    def upsert(project_name, study_name, participant_names=None):
        if not project_name or not study_name:
            return None
        _prj = db.session.scalars(select(Project).filter_by(name=project_name)).first()
        if _prj is None:
            _prj = Project(name=project_name)
            db.session.add(_prj)
            db.session.flush()
        _study = db.session.scalars(select(Study).filter_by(name=study_name, project_id=_prj.id)).first()
        if _study is None:
            _study = Study(name=study_name, project_id=_prj.id)
            db.session.add(_study)
            db.session.flush()
        for name in participant_names or []:
            _pct = db.session.scalars(select(Participant).filter_by(name=name, project_id=_prj.id)).first()
            if _pct is None:
                _pct = Participant(name=name, project_id=_prj.id)
                db.session.add(_pct)
                db.session.flush()
            if _pct not in _study.participants:
                _study.participants.append(_pct)
        db.session.commit()
        return _study


class PlanAdm:
    @staticmethod
    def insert_entry(plan_name=None, exp_name=None, study_name=None, project_name=None, **kwargs):
        if not (exp_name and study_name and project_name):
            return None
        _exp = get_exp_by_key_tuple(exp_name, project_name, study_name, "")
        if not _exp:
            return None
        raw_time = kwargs.get("effective_time")
        _eff_time = datetime.fromisoformat(raw_time) if raw_time else utcnow()
        plan = Plan(name=plan_name, effective_time=_eff_time, exp_id=_exp.id, action=kwargs.get("action"))
        db.session.add(plan)
        db.session.commit()
        return plan

    @staticmethod
    def get_current_plan(exp_name, study_name, project_name):
        _exp = get_exp_by_key_tuple(exp_name, project_name, study_name, "")
        if not _exp:
            return None
        return db.session.scalars(select(Plan).where(Plan.exp_id == _exp.id).order_by(Plan.id.desc()).limit(1)).first()


class ExpAdm:
    @staticmethod
    def insert_entry(exp_name, study_name, project_name, participants=None, **kwargs):
        _study = db.session.scalars(
            select(Study).join(Project).where(Study.name == study_name, Project.name == project_name)
        ).first()
        if not _study:
            return None
        _exp = Experiment(name=exp_name, study_id=_study.id, blob_id=str(uuid.uuid4()))
        db.session.add(_exp)
        db.session.flush()
        for pct_name, role in (participants or {}).items():
            _pct = db.session.scalars(
                select(Participant).filter_by(name=pct_name, project_id=_study.project_id)
            ).first()
            if not _pct:
                db.session.rollback()
                return None
            db.session.add(ParticipantRole(name=pct_name, role=role, exp_id=_exp.id, pct_id=_pct.id))
        db.session.commit()
        return _exp

    @staticmethod
    def get_current_exp(study, pct):
        _study = db.session.scalars(
            select(Study).join(Study.participants).where(Study.name == study, Participant.name == pct)
        ).first()
        if not _study:
            return None
        return db.session.scalars(
            select(Experiment).where(Experiment.study_id == _study.id).order_by(Experiment.id.asc()).limit(1)
        ).first()


class VitalSignManager:
    @staticmethod
    def insert_entry(*key_tuple, **kwargs):
        _pct = get_pct_by_key_tuple(*key_tuple)
        if not _pct:
            return None
        _custom_field = kwargs.pop("vital_sign", None) or {}
        _vital_sign = VitalSign(participant_id=_pct.id)
        db.session.add(_vital_sign)
        db.session.flush()
        for k, v in _custom_field.items():
            _cf = VitalSignCustomField(
                key_name=k, value_type=v.__class__.__name__, value_string=str(v), vital_sign_id=_vital_sign.id
            )
            db.session.add(_cf)
        db.session.commit()
        return _vital_sign
