import unittest
from datetime import datetime

from nvfc.tracker import CustomJSONProvider, create_app
from nvfc.tracker.models import Submission


class TestTrackerApp(unittest.TestCase):
    def test_create_app_registers_tracker_blueprints(self):
        app = create_app("testing")

        self.assertTrue(app.testing)
        self.assertEqual(set(app.blueprints), {"admin", "routine", "s3", "submission", "system", "web"})
        self.assertIsInstance(app.json, CustomJSONProvider)

    def test_custom_json_provider_serializes_dates_models_and_iterables(self):
        submission = Submission(id="sub-1", blob_id="blob-1", state="registered", pct_id=1, exp_id=2)

        self.assertEqual(CustomJSONProvider.default(datetime(2026, 5, 5, 12, 30)), "2026-05-05T12:30:00")
        self.assertEqual(
            CustomJSONProvider.default(submission),
            {
                "id": "sub-1",
                "pct_id": 1,
                "exp_id": 2,
                "state": "registered",
                "blob_id": "blob-1",
                "created_at": None,
                "updated_at": None,
            },
        )
        self.assertEqual(CustomJSONProvider.default(iter(["a", "b"])), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
