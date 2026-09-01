import unittest

from nvfc.tracker import create_app, db
from nvfc.tracker.models import Certificate, Experiment, Participant, Project, Study, Submission
from nvfc.tracker.web import RESOURCES


class TestTrackerWeb(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def post(self, resource, data, record_id=None):
        path = f"/admin/{resource}/new" if record_id is None else f"/admin/{resource}/{record_id}/edit"
        return self.client.post(path, data=data, follow_redirects=True)

    def test_root_and_dashboard_show_schema_resources(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, "/admin/")

        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Schema overview", response.data)
        self.assertIn(b"Projects", response.data)
        self.assertIn(b"Certificates", response.data)

        response = self.client.get("/static/admin.css")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"--green", response.data)

    def test_every_resource_list_and_create_form_renders(self):
        for resource_key in RESOURCES:
            with self.subTest(resource=resource_key):
                self.assertEqual(self.client.get(f"/admin/{resource_key}/").status_code, 200)
                self.assertEqual(self.client.get(f"/admin/{resource_key}/new").status_code, 200)

    def test_create_update_and_delete_project(self):
        response = self.post("projects", {"name": "alpha", "description": "First project", "cert_id": ""})
        self.assertEqual(response.status_code, 200)
        project = db.session.scalar(db.select(Project))
        self.assertEqual(project.name, "alpha")

        response = self.post(
            "projects",
            {"name": "renamed", "description": "Updated", "cert_id": ""},
            record_id=project.id,
        )
        self.assertIn(b"Updated project", response.data)
        self.assertEqual(db.session.get(Project, project.id).name, "renamed")

        response = self.client.post(f"/admin/projects/{project.id}/delete", follow_redirects=True)
        self.assertIn(b"Deleted project", response.data)
        self.assertIsNone(db.session.get(Project, project.id))

    def test_relationship_crud_and_foreign_key_delete_protection(self):
        project = Project(name="alpha")
        participant = Participant(name="client-a", project=project)
        db.session.add_all([project, participant])
        db.session.commit()

        response = self.post(
            "studies",
            {
                "name": "study-a",
                "description": "",
                "project_id": str(project.id),
                "blob_id": "",
                "participants": [str(participant.id)],
            },
        )
        self.assertIn(b"Created study", response.data)
        study = db.session.scalar(db.select(Study))
        self.assertEqual([item.id for item in study.participants], [participant.id])

        response = self.client.post(f"/admin/projects/{project.id}/delete", follow_redirects=True)
        self.assertIn(b"Could not delete project", response.data)
        self.assertIsNotNone(db.session.get(Project, project.id))

    def test_submission_defaults_and_parent_relationship(self):
        project = Project(name="alpha")
        study = Study(name="study-a", project=project)
        experiment = Experiment(name="exp-a", study=study)
        participant = Participant(name="client-a", project=project)
        db.session.add_all([project, study, experiment, participant])
        db.session.commit()

        form = {
            "id": "",
            "pct_id": str(participant.id),
            "exp_id": str(experiment.id),
            "state": "",
            "blob_id": "",
        }
        response = self.post("submissions", form)
        self.assertIn(b"Created submission", response.data)
        parent = db.session.scalar(db.select(Submission))
        self.assertEqual(parent.state, "registered")
        self.assertTrue(parent.id)
        self.assertTrue(parent.blob_id)

        child_form = dict(form, id="child-1", state="registered", parents=[parent.id])
        response = self.post("submissions", child_form)
        self.assertIn(b"Created submission", response.data)
        child = db.session.get(Submission, "child-1")
        self.assertEqual([item.id for item in child.parents], [parent.id])
        self.assertEqual([item.id for item in parent.children], [child.id])

    def test_required_and_unknown_foreign_key_validation(self):
        response = self.client.post(
            "/admin/studies/new",
            data={"name": "orphan", "description": "", "project_id": "9999", "blob_id": ""},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"selected record does not exist", response.data)
        self.assertEqual(db.session.scalar(db.select(db.func.count()).select_from(Study)), 0)

    def test_private_key_is_not_rendered_and_blank_edit_preserves_it(self):
        certificate = Certificate(subject="client-a", s_prv="secret-private-key")
        db.session.add(certificate)
        db.session.commit()

        response = self.client.get(f"/admin/certificates/{certificate.id}/edit")
        self.assertNotIn(b"secret-private-key", response.data)

        response = self.post(
            "certificates",
            {
                "name": "",
                "description": "",
                "fingerprint": "abc",
                "issuer": "root",
                "subject": "client-a",
                "role": "client",
                "s_crt": "cert",
                "s_prv": "",
            },
            record_id=certificate.id,
        )
        self.assertIn(b"Updated certificate", response.data)
        self.assertEqual(db.session.get(Certificate, certificate.id).s_prv, "secret-private-key")

    def test_api_records_are_visible_in_console(self):
        response = self.client.post(
            "/api/v1/admin/seed",
            json={"project": "api-project", "study": "api-study", "participants": ["api-client"]},
        )
        self.assertEqual(response.status_code, 200)

        response = self.client.get("/admin/projects/")
        self.assertIn(b"api-project", response.data)
        response = self.client.get("/admin/participants/")
        self.assertIn(b"api-client", response.data)


if __name__ == "__main__":
    unittest.main()
