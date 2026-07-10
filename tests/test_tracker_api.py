import unittest

from nvfc.tracker import create_app, db

HEADERS = {"X-Project": "prj-a", "X-Study": "study-a", "X-Pct": "client-a", "X-Experiment": "exp-a"}


class TestTrackerAPI(unittest.TestCase):
    def setUp(self):
        self.app = create_app("testing")
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def seed(self, participants=("client-a", "client-b")):
        response = self.client.post(
            "/api/v1/admin/seed",
            json={"project": "prj-a", "study": "study-a", "participants": list(participants)},
        )
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def add_experiment(self, participants=None):
        response = self.client.post(
            "/api/v1/admin/experiment",
            json={
                "project": "prj-a",
                "study": "study-a",
                "experiment": "exp-a",
                "participants": participants or {},
            },
        )
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def test_healthz(self):
        response = self.client.get("/api/v1/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "success"})

    def test_refresh_resets_backend(self):
        for method in (self.client.get, self.client.post):
            response = method("/api/v1/admin/refresh")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["status"], "success")

    def test_seed_creates_project_study_and_participants(self):
        payload = self.seed()

        self.assertEqual(payload["status"], "success")
        self.assertEqual(payload["project"], "prj-a")
        participant_names = {p["name"] for p in payload["study"]["participants"]}
        self.assertEqual(participant_names, {"client-a", "client-b"})

    def test_seed_is_idempotent(self):
        self.seed()
        payload = self.seed()

        participant_names = [p["name"] for p in payload["study"]["participants"]]
        self.assertEqual(sorted(participant_names), ["client-a", "client-b"])

    def test_seed_requires_project_and_study(self):
        response = self.client.post("/api/v1/admin/seed", json={"project": "prj-a"})
        self.assertEqual(response.status_code, 400)

    def test_experiment_with_participant_roles(self):
        self.seed()
        payload = self.add_experiment(participants={"client-a": "aggregator", "client-b": "trainer"})

        self.assertEqual(payload["status"], "success")
        self.assertEqual(payload["experiment"]["name"], "exp-a")

    def test_experiment_rejects_unknown_participant(self):
        self.seed()
        response = self.client.post(
            "/api/v1/admin/experiment",
            json={
                "project": "prj-a",
                "study": "study-a",
                "experiment": "exp-a",
                "participants": {"stranger": "trainer"},
            },
        )
        self.assertEqual(response.status_code, 400)

    def test_submission_lifecycle(self):
        self.seed()
        self.add_experiment()

        # register root submission with custom fields
        response = self.client.post(
            "/api/v1/submission",
            json={"parent_id_list": [], "custom_field": {"round": 1, "lr": 0.1, "resume": False}},
            headers=HEADERS,
        )
        self.assertEqual(response.status_code, 200)
        root = response.get_json()["submission"]
        self.assertEqual(root["state"], "registered")

        # child submission from another participant
        child_headers = dict(HEADERS, **{"X-Pct": "client-b"})
        response = self.client.post(
            "/api/v1/submission",
            json={"parent_id_list": [root["id"]], "custom_field": {}},
            headers=child_headers,
        )
        self.assertEqual(response.status_code, 200)
        child = response.get_json()["submission"]

        # root query returns the earliest submission
        response = self.client.get("/api/v1/submission/root?experiment=exp-a", headers=HEADERS)
        self.assertEqual(response.get_json()["submission"]["id"], root["id"])

        # relations
        response = self.client.get(f"/api/v1/submission/{root['id']}/child")
        self.assertEqual([s["id"] for s in response.get_json()["child_list"]], [child["id"]])
        response = self.client.get(f"/api/v1/submission/{child['id']}/parent")
        self.assertEqual([s["id"] for s in response.get_json()["parent_list"]], [root["id"]])

        # custom fields round-trip with types
        response = self.client.get(f"/api/v1/submission/{root['id']}/custom_field")
        self.assertEqual(response.get_json()["custom_field"], {"round": 1, "lr": 0.1, "resume": False})

        # listing
        response = self.client.get("/api/v1/submission", headers=HEADERS)
        self.assertEqual(len(response.get_json()["submission_list"]), 2)

        # s3 upload notification flips state
        response = self.client.post("/api/v1/s3", json={"blob_id": root["blob_id"]})
        self.assertEqual(response.status_code, 200)
        response = self.client.get("/api/v1/submission", headers=HEADERS)
        states = {s["id"]: s["state"] for s in response.get_json()["submission_list"]}
        self.assertEqual(states[root["id"]], "uploaded")
        self.assertEqual(states[child["id"]], "registered")

    def test_submission_rejects_unknown_experiment_or_participant(self):
        self.seed()
        response = self.client.post("/api/v1/submission", json={"custom_field": {}}, headers=HEADERS)
        self.assertEqual(response.status_code, 400)

    def test_submission_relations_of_unknown_submission_are_empty(self):
        response = self.client.get("/api/v1/submission/missing/child")
        self.assertEqual(response.get_json()["child_list"], [])
        response = self.client.get("/api/v1/submission/missing/custom_field")
        self.assertEqual(response.status_code, 404)

    def test_vital_sign_returns_current_plan(self):
        self.seed()
        self.add_experiment()

        # no plan yet
        response = self.client.post("/api/v1/routine/vital_sign", json={"vital_sign": {"cpu": 12.5}}, headers=HEADERS)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()["plan"])

        response = self.client.post(
            "/api/v1/admin/plan",
            json={
                "plan_name": "go-plan",
                "exp_name": "exp-a",
                "study_name": "study-a",
                "project_name": "prj-a",
                "action": "go",
            },
        )
        self.assertEqual(response.status_code, 200)

        response = self.client.post("/api/v1/routine/vital_sign", json={"vital_sign": {"cpu": 50}}, headers=HEADERS)
        self.assertEqual(response.get_json()["plan"]["action"], "go")

    def test_vital_sign_rejects_unknown_participant(self):
        self.seed()
        headers = dict(HEADERS, **{"X-Pct": "stranger"})
        response = self.client.post("/api/v1/routine/vital_sign", json={"vital_sign": {}}, headers=headers)
        self.assertEqual(response.status_code, 400)

    def test_provision_root_and_client_certificates(self):
        response = self.client.post("/api/v1/admin/provision", json={"subject": "root-ca"})
        self.assertEqual(response.status_code, 200)
        root = response.get_json()["certificate"]
        self.assertIn("BEGIN CERTIFICATE", root["cert"])
        self.assertIn("PRIVATE KEY", root["key"])

        response = self.client.post(
            "/api/v1/admin/provision", json={"subject": "client-a", "issuer": "root-ca", "cert_type": "client"}
        )
        self.assertEqual(response.status_code, 200)
        client_cert = response.get_json()["certificate"]
        self.assertIn("BEGIN CERTIFICATE", client_cert["cert"])

    def test_provision_rejects_unknown_issuer(self):
        response = self.client.post("/api/v1/admin/provision", json={"subject": "client-a", "issuer": "ghost"})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
