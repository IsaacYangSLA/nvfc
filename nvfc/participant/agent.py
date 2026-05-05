import io
import logging
import time
from pprint import pprint
from threading import Event, Lock, Thread
from typing import Any, Dict, Optional

from requests import Request, RequestException, Session, codes
from requests.adapters import HTTPAdapter


class BaseAgent:
    def __init__(self, api_endpoint, name: str, retry_delay=4, max_retries=1000):
        self.api_endpoint = api_endpoint
        self._name = name
        self._retry_delay = retry_delay
        self._logger = logging.getLogger(self.__class__.__name__)
        self._stop_retrying = False
        self._max_retries = max_retries
        self._exit = False

    def set_base_headers(self, headers):
        self._base_headers = headers

    def _send(self, prepared):
        resp = self._session.send(prepared)
        return resp

    def _try_send(
        self, url, headers: Optional[Dict[str, Any]] = None, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        req = Request("POST", url, json=payload, headers=headers)
        prepared = self._session.prepare_request(req)
        try_count = 0
        while not self._stop_retrying:
            try:
                return self._send(prepared)
            except RequestException as e:
                if try_count >= self._max_retries:
                    self._logger.warning(f"Unable to connect to {url} after reaching max tries {self._max_retries}.")
                    break
                try_count += 1
                self._logger.info(f"tried: {try_count} with exception: {e}")
                time.sleep(self._retry_delay)

    def set_secure_context(self, ssl_context):
        self._ssl_context = ssl_context

    def prepare_connection(self):
        self._session = Session()
        adapter = HTTPAdapter(max_retries=1)
        self._session.mount("http://", adapter)
        self._session.mount("https://", adapter)


class VitalSignReporter(BaseAgent, Thread):
    def __init__(self, api_endpoint, name: str, headers, heartbeat_interval=10):
        BaseAgent.__init__(self, api_endpoint=api_endpoint, name=name)
        Thread.__init__(self)
        self.set_base_headers(headers)
        self._heartbeat_interval = heartbeat_interval

    def _get_vital_signs(self):
        import psutil

        mem = psutil.virtual_memory()
        return {"cpu": psutil.cpu_percent(), "used_mem": mem.used, "free_mem": mem.free}

    def run(self):
        self.prepare_connection()
        payload = dict()
        while not self._exit:
            payload["vital_sign"] = self._get_vital_signs()
            self._send_one_heartbeat(payload=payload)
            time.sleep(self._heartbeat_interval)

    def _send_one_heartbeat(self, payload):
        resp = self._try_send(self.api_endpoint, headers=self._base_headers, payload=payload)
        if resp is None:
            return
        if resp.status_code != codes.ok:
            return
        self._tracker_info = resp.json()
        pprint(self._tracker_info)
        plan = self._tracker_info.get("plan")
        if plan:
            action = plan.get("action")
            if action == "go":
                self.go = True
            elif action == "exit":
                self._asked_to_exit = True


class TrackerAgent(BaseAgent):
    def __init__(
        self,
        tracker_endpoint=None,
        blob_end_point=None,
        bucket_name=None,
        name: str = "",
        role=None,
        heartbeat_interval=5,
        **kwargs,
    ):
        tracker_endpoint = tracker_endpoint or kwargs.pop("tracker_end_point", None)
        if tracker_endpoint is None:
            raise ValueError("tracker_endpoint is required.")
        tracker_endpoint = tracker_endpoint.rstrip("/")
        super().__init__(tracker_endpoint, name)
        self._tracker_end_point = tracker_endpoint
        self._project = kwargs.pop("project", None)
        self._study = kwargs.pop("study", None)
        self._experiment = kwargs.pop("experiment", kwargs.pop("exp_name", None))
        self._blob_end_point = blob_end_point
        self._role = role
        self._name = name
        self._bucket_name = bucket_name
        self._session = None
        self._ca_path = None
        self._cert_path = None
        self._prv_key_path = None
        self._asked_to_exit = False
        self._logger = logging.getLogger(self.__class__.__name__)
        self._retry_delay = 4
        self._asked_to_stop_retrying = False
        self._heartbeat_interval = heartbeat_interval
        self.go = False
        self.stop = False
        self._last_submission_id = ""
        self._tracker_info = None

    def set_secure_context(self, ca_path: str, cert_path: str = "", prv_key_path: str = ""):
        self._ca_path = ca_path
        self._cert_path = cert_path
        self._prv_key_path = prv_key_path

    def set_insecure_content(self, project, study, experiment=None):
        self._project = project
        self._study = study
        if experiment is not None:
            self._experiment = experiment

    def prepare_connection(self):
        super().prepare_connection()
        if self._ca_path:
            self._session.verify = self._ca_path
            self._session.cert = (self._cert_path, self._prv_key_path)
        self._base_headers = {"X-Project": self._project, "X-Study": self._study, "X-Pct": self._name}
        self._base_payload = {"experiment": self._experiment}

    def start_reporting_vital_signs(self, update_callback=None, conditional_cb=False):
        self.conditional_cb = conditional_cb
        self._vs_reporter = VitalSignReporter(self.api_endpoint + "/routine/vital_sign", self._name, self._base_headers)
        self._vs_reporter.start()
        if update_callback:
            self._update_callback = update_callback

    def start_study(self):
        if self._role == "aggregator":
            self.submit([], {}, "starting_blob".encode("utf-8"))
            print(f"Initial submssion sent.  Tracker accepted with id={self._last_submission_id}")
        elif self._role == "trainer":
            while True:
                root = self.get_root()
                try:
                    root_sub = root.get("submission")
                    root_sub_id = root_sub.get("id")
                except:
                    print("No root sub found???")
                    time.sleep(4)
                    continue
                if root_sub_id is None:
                    print("No root sub found???")
                    time.sleep(4)
                    continue
                else:
                    break
            print(f"Initial aggregation download id={root_sub_id}, working on it")
            self.submit(parent_id_list=[root_sub_id], meta={}, blob="first_trained_blob".encode("utf-8"))
            print(f"First trained result sent.  Tracker accepted with id={self._last_submission_id}")

    def get_root(self):
        api_end_point = self._tracker_end_point + "/submission/root"
        payload = self._get_base_payload()
        req = Request("GET", api_end_point, json=payload, headers=self._base_headers)
        prepared = self._session.prepare_request(req)
        resp = self._session.send(prepared).json()
        if resp.get("status") == "error":
            return None
        else:
            return resp

    def submit(self, parent_id_list, meta, blob):
        resp = self.submit_meta(parent_id_list, meta)
        self._last_submission = resp.get("submission")
        if not self._last_submission:
            raise RuntimeError(resp.get("message", "Submission registration failed."))
        blob_id = self._last_submission.get("blob_id")
        self._upload_blob(blob_id, blob)
        self._last_submission_id = self._last_submission.get("id")

    def _get_base_payload(self):
        base_payload_copy = self._base_payload.copy()
        return base_payload_copy

    def submit_meta(self, parent_id_list, custom_field, headers=None) -> Dict[str, Any]:
        payload = self._get_base_payload()
        payload.update(dict(parent_id_list=parent_id_list, custom_field=custom_field))
        api_end_point = self._tracker_end_point + "/submission"
        req = Request("POST", api_end_point, json=payload, headers=headers or self._base_headers)
        prepared = self._session.prepare_request(req)
        resp = self._session.send(prepared)
        resp.raise_for_status()
        return resp.json()

    def get_submission(self):
        if self._last_submission_id == "":
            return self.get_root()
        api_end_point = self._tracker_end_point + f"/submission/{self._last_submission_id}/child"
        req = Request("GET", api_end_point, json=self._base_payload, headers=self._base_headers)
        prepared = self._session.prepare_request(req)
        resp = self._session.send(prepared)
        return resp.json()

    def get_blob(self, blob_id):
        presigned_access = self._get_presigned_blob_access("get", blob_id)
        resp = self._session.get(presigned_access["url"])
        resp.raise_for_status()
        return io.BytesIO(resp.content)

    def _get_presigned_blob_access(self, operation, blob_id):
        payload = self._get_base_payload()
        payload.update(
            {
                "operation": operation,
                "blob_id": blob_id,
                "bucket_name": self._bucket_name,
            }
        )
        api_end_point = self._tracker_end_point + "/s3/presigned-url"
        req = Request("POST", api_end_point, json=payload, headers=self._base_headers)
        prepared = self._session.prepare_request(req)
        resp = self._session.send(prepared)
        resp.raise_for_status()
        presigned_access = resp.json()
        if presigned_access.get("status") != "success":
            raise RuntimeError(presigned_access.get("message", "Unable to create pre-signed blob access."))
        return presigned_access

    def _upload_blob(self, blob_id, blob):
        presigned_access = self._get_presigned_blob_access("post", blob_id)
        fields = presigned_access.get("fields") or presigned_access.get("presigned_post", {}).get("fields", {})
        file_obj = self._blob_file_obj(blob)
        resp = self._session.post(presigned_access["url"], data=fields, files={"file": (blob_id, file_obj)})
        resp.raise_for_status()
        self._notify_blob_uploaded(blob_id)

    def _blob_file_obj(self, blob):
        if hasattr(blob, "read"):
            return blob
        if isinstance(blob, str):
            blob = blob.encode("utf-8")
        return io.BytesIO(blob)

    def _notify_blob_uploaded(self, blob_id):
        api_end_point = self._tracker_end_point + "/s3"
        req = Request("POST", api_end_point, json={"blob_id": blob_id, "Key": blob_id}, headers=self._base_headers)
        prepared = self._session.prepare_request(req)
        resp = self._session.send(prepared)
        resp.raise_for_status()
        return resp.json()
