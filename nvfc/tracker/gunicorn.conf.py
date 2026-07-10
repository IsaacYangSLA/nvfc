import os

bind = os.environ.get("NVFC_BIND", "0.0.0.0:8000")
# ca_certs="rootCA.pem"
# cert_reqs=2
# certfile="overseer.crt"
# do_handshake_on_connect=True
# keyfile="overseer.key"
timeout = int(os.environ.get("NVFC_TIMEOUT", "30"))
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
wsgi_app = "nvfc.tracker.app:app"
