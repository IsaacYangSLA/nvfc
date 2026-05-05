import io
import unittest
from unittest.mock import patch

from requests import RequestException, codes

from nvfc.participant.agent import BaseAgent, TrackerAgent, VitalSignReporter


class FakeResponse:
    def __init__(self, payload=None, status_code=codes.ok, content=b"", raise_error=None):
        self._payload = payload or {}
        self.status_code = status_code
        self.content = content
        self._raise_error = raise_error

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self._raise_error:
            raise self._raise_error


class FakeSession:
    def __init__(self, responses=None, post_responses=None, get_responses=None):
        self.responses = list(responses or [])
        self.post_responses = list(post_responses or [])
        self.get_responses = list(get_responses or [])
        self.sent = []
        self.posts = []
        self.gets = []

    def prepare_request(self, request):
        return request

    def send(self, prepared):
        self.sent.append(prepared)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def post(self, url, data=None, files=None):
        self.posts.append({"url": url, "data": data, "files": files})
        return self.post_responses.pop(0)

    def get(self, url):
        self.gets.append(url)
        return self.get_responses.pop(0)


class TestBaseAgent(unittest.TestCase):
    def test_try_send_retries_then_returns_response(self):
        agent = BaseAgent("http://tracker/api/v1", "site-a", retry_delay=0, max_retries=1)
        response = FakeResponse({"status": "success"})
        agent._session = FakeSession([RequestException("temporary"), response])

        with patch("nvfc.participant.agent.time.sleep") as sleep:
            result = agent._try_send("http://tracker/api/v1/routine/vital_sign", payload={"ok": True})

        self.assertIs(result, response)
        self.assertEqual(len(agent._session.sent), 2)
        sleep.assert_called_once_with(0)

    def test_try_send_stops_after_max_retries(self):
        agent = BaseAgent("http://tracker/api/v1", "site-a", retry_delay=0, max_retries=0)
        agent._session = FakeSession([RequestException("down")])

        with patch("nvfc.participant.agent.time.sleep") as sleep, patch.object(agent._logger, "warning") as warning:
            result = agent._try_send("http://tracker/api/v1/routine/vital_sign")

        self.assertIsNone(result)
        sleep.assert_not_called()
        warning.assert_called_once()


class TestVitalSignReporter(unittest.TestCase):
    def test_heartbeat_sets_go_flag_from_plan(self):
        reporter = VitalSignReporter("http://tracker/api/v1/routine/vital_sign", "site-a", {"X-Pct": "site-a"})
        reporter._try_send = lambda *args, **kwargs: FakeResponse({"plan": {"action": "go"}})

        with patch("nvfc.participant.agent.pprint"):
            reporter._send_one_heartbeat({"vital_sign": {}})

        self.assertTrue(reporter.go)

    def test_heartbeat_sets_exit_flag_from_plan(self):
        reporter = VitalSignReporter("http://tracker/api/v1/routine/vital_sign", "site-a", {"X-Pct": "site-a"})
        reporter._try_send = lambda *args, **kwargs: FakeResponse({"plan": {"action": "exit"}})

        with patch("nvfc.participant.agent.pprint"):
            reporter._send_one_heartbeat({"vital_sign": {}})

        self.assertTrue(reporter._asked_to_exit)

    def test_heartbeat_ignores_missing_or_non_ok_response(self):
        reporter = VitalSignReporter("http://tracker/api/v1/routine/vital_sign", "site-a", {"X-Pct": "site-a"})

        reporter._try_send = lambda *args, **kwargs: None
        reporter._send_one_heartbeat({"vital_sign": {}})

        reporter._try_send = lambda *args, **kwargs: FakeResponse(status_code=500)
        reporter._send_one_heartbeat({"vital_sign": {}})

        self.assertFalse(hasattr(reporter, "_tracker_info"))


class TestTrackerAgent(unittest.TestCase):
    def make_agent(self):
        agent = TrackerAgent(
            tracker_endpoint="http://tracker/api/v1/",
            bucket_name="bucket-a",
            name="site-a",
            project="project-a",
            study="study-a",
            experiment="exp-a",
        )
        agent.prepare_connection()
        return agent


    def test_requires_tracker_endpoint(self):
        with self.assertRaisesRegex(ValueError, "tracker_endpoint is required"):
            TrackerAgent()

    def test_accepts_legacy_endpoint_and_experiment_kwargs(self):
        agent = TrackerAgent(tracker_end_point="http://tracker/api/v1/", exp_name="exp-a")

        self.assertEqual(agent._tracker_end_point, "http://tracker/api/v1")
        self.assertEqual(agent._experiment, "exp-a")

    def test_prepare_connection_sets_headers_payload_and_tls_context(self):
        agent = TrackerAgent("https://tracker/api/v1", name="site-a")
        agent.set_secure_context("/ca.pem", "/client.pem", "/client.key")
        agent.set_insecure_content("project-a", "study-a", "exp-a")

        agent.prepare_connection()

        self.assertEqual(agent._session.verify, "/ca.pem")
        self.assertEqual(agent._session.cert, ("/client.pem", "/client.key"))
        self.assertEqual(agent._base_headers, {"X-Project": "project-a", "X-Study": "study-a", "X-Pct": "site-a"})
        self.assertEqual(agent._base_payload, {"experiment": "exp-a"})

    def test_submit_meta_posts_parent_ids_and_custom_fields(self):
        agent = self.make_agent()
        agent._session = FakeSession([FakeResponse({"status": "success", "submission": {"id": "sub-1"}})])

        result = agent.submit_meta(["parent-1"], {"accuracy": 0.9})

        self.assertEqual(result["submission"]["id"], "sub-1")
        sent = agent._session.sent[0]
        self.assertEqual(sent.method, "POST")
        self.assertEqual(sent.url, "http://tracker/api/v1/submission")
        self.assertEqual(
            sent.json,
            {"experiment": "exp-a", "parent_id_list": ["parent-1"], "custom_field": {"accuracy": 0.9}},
        )
        self.assertEqual(sent.headers["X-Pct"], "site-a")

    def test_get_root_returns_none_for_error_status(self):
        agent = self.make_agent()
        agent._session = FakeSession([FakeResponse({"status": "error"})])

        self.assertIsNone(agent.get_root())

    def test_get_root_returns_tracker_payload(self):
        agent = self.make_agent()
        payload = {"status": "success", "submission": {"id": "root-1"}}
        agent._session = FakeSession([FakeResponse(payload)])

        self.assertEqual(agent.get_root(), payload)
        sent = agent._session.sent[0]
        self.assertEqual(sent.method, "GET")
        self.assertEqual(sent.url, "http://tracker/api/v1/submission/root")
        self.assertEqual(sent.json, {"experiment": "exp-a"})

    def test_get_submission_uses_root_before_any_submission(self):
        agent = self.make_agent()
        payload = {"status": "success", "submission": {"id": "root-1"}}
        agent._session = FakeSession([FakeResponse(payload)])

        self.assertEqual(agent.get_submission(), payload)

    def test_get_submission_fetches_children_for_last_submission(self):
        agent = self.make_agent()
        agent._last_submission_id = "sub-1"
        payload = {"status": "success", "child_list": []}
        agent._session = FakeSession([FakeResponse(payload)])

        self.assertEqual(agent.get_submission(), payload)
        sent = agent._session.sent[0]
        self.assertEqual(sent.method, "GET")
        self.assertEqual(sent.url, "http://tracker/api/v1/submission/sub-1/child")

    def test_get_presigned_blob_access_raises_tracker_errors(self):
        agent = self.make_agent()
        agent._session = FakeSession([FakeResponse({"status": "error", "message": "bad operation"})])

        with self.assertRaisesRegex(RuntimeError, "bad operation"):
            agent._get_presigned_blob_access("get", "blob-1")

    def test_get_blob_downloads_presigned_url_to_bytesio(self):
        agent = self.make_agent()
        agent._session = FakeSession(
            [FakeResponse({"status": "success", "url": "https://s3.example/blob-1"})],
            get_responses=[FakeResponse(content=b"blob bytes")],
        )

        result = agent.get_blob("blob-1")

        self.assertEqual(result.read(), b"blob bytes")
        self.assertEqual(agent._session.gets, ["https://s3.example/blob-1"])

    def test_upload_blob_uses_fields_from_compatibility_payload_and_notifies_tracker(self):
        agent = self.make_agent()
        agent._session = FakeSession(
            [
                FakeResponse(
                    {
                        "status": "success",
                        "url": "https://s3.example/post",
                        "presigned_post": {"fields": {"policy": "abc"}},
                    }
                ),
                FakeResponse({"status": "success"}),
            ],
            post_responses=[FakeResponse()],
        )

        agent._upload_blob("blob-1", "payload")

        post = agent._session.posts[0]
        self.assertEqual(post["url"], "https://s3.example/post")
        self.assertEqual(post["data"], {"policy": "abc"})
        filename, file_obj = post["files"]["file"]
        self.assertEqual(filename, "blob-1")
        self.assertEqual(file_obj.read(), b"payload")
        notify = agent._session.sent[1]
        self.assertEqual(notify.url, "http://tracker/api/v1/s3")
        self.assertEqual(notify.json, {"blob_id": "blob-1", "Key": "blob-1"})

    def test_submit_registers_meta_uploads_blob_and_tracks_last_submission(self):
        agent = self.make_agent()
        agent._session = FakeSession(
            [
                FakeResponse({"status": "success", "submission": {"id": "sub-1", "blob_id": "blob-1"}}),
                FakeResponse({"status": "success", "url": "https://s3.example/post", "fields": {"key": "blob-1"}}),
                FakeResponse({"status": "success"}),
            ],
            post_responses=[FakeResponse()],
        )

        agent.submit(["parent-1"], {"loss": 1.2}, b"weights")

        self.assertEqual(agent._last_submission_id, "sub-1")
        self.assertEqual(agent._last_submission, {"id": "sub-1", "blob_id": "blob-1"})

    def test_submit_raises_when_tracker_does_not_return_submission(self):
        agent = self.make_agent()
        agent._session = FakeSession([FakeResponse({"status": "error", "message": "missing metadata"})])

        with self.assertRaisesRegex(RuntimeError, "missing metadata"):
            agent.submit([], {}, b"payload")

    def test_blob_file_obj_preserves_file_like_values(self):
        agent = self.make_agent()
        file_obj = io.BytesIO(b"payload")

        self.assertIs(agent._blob_file_obj(file_obj), file_obj)
        self.assertEqual(agent._blob_file_obj("payload").read(), b"payload")
        self.assertEqual(agent._blob_file_obj(b"payload").read(), b"payload")


if __name__ == "__main__":
    unittest.main()
