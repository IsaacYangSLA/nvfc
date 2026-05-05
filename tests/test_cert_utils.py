import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import ExtendedKeyUsageOID

from nvfc.utils.cert_utils import SimpleCert


class TestSimpleCert(unittest.TestCase):
    def test_creates_and_serializes_root_certificate(self):
        cert = SimpleCert("root.test")

        cert.create_cert("root")
        cert.serialize()

        self.assertIn(b"BEGIN CERTIFICATE", cert.s_crt)
        self.assertIn(b"BEGIN RSA PRIVATE KEY", cert.s_prv)
        self.assertEqual(cert.subject, "root.test")
        self.assertEqual(cert.issuer, cert)
        self.assertEqual(cert.sha1_fingerprint_str, cert.crt.fingerprint(hashes.SHA1()).hex())
        basic_constraints = cert.crt.extensions.get_extension_for_class(x509.BasicConstraints).value
        self.assertTrue(basic_constraints.ca)

    def test_loads_existing_certificate_and_private_key(self):
        original = SimpleCert("root.test")
        original.create_cert("root")
        original.serialize()

        loaded = SimpleCert("root.test", s_crt=original.s_crt, s_prv=original.s_prv)
        loaded.create_cert("root")

        self.assertEqual(loaded.s_crt, original.s_crt)
        self.assertIsNotNone(loaded.crt)
        self.assertIsNotNone(loaded.prv)
        self.assertIsNotNone(loaded.pub)

    def test_creates_subca_signed_by_root(self):
        root = SimpleCert("root.test")
        root.create_cert("root")

        subca = SimpleCert("subca.test")
        subca.set_issuer_simple_cert(root)
        subca.create_cert("subca")

        self.assertEqual(subca.crt.issuer, root.crt.subject)
        basic_constraints = subca.crt.extensions.get_extension_for_class(x509.BasicConstraints).value
        self.assertTrue(basic_constraints.ca)
        self.assertEqual(basic_constraints.path_length, 1)

    def test_creates_server_certificate_with_server_auth_usage(self):
        root = SimpleCert("root.test")
        root.create_cert("root")

        server = SimpleCert("tracker.test")
        server.set_issuer_simple_cert(root)
        server.create_cert("server")

        basic_constraints = server.crt.extensions.get_extension_for_class(x509.BasicConstraints).value
        eku = server.crt.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        self.assertFalse(basic_constraints.ca)
        self.assertIn(ExtendedKeyUsageOID.SERVER_AUTH, eku)

    def test_creates_client_certificate_with_client_auth_usage(self):
        root = SimpleCert("root.test")
        root.create_cert("root")

        client = SimpleCert("client.test")
        client.set_issuer_simple_cert(root)
        client.create_cert("client")

        basic_constraints = client.crt.extensions.get_extension_for_class(x509.BasicConstraints).value
        eku = client.crt.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        self.assertFalse(basic_constraints.ca)
        self.assertIn(ExtendedKeyUsageOID.CLIENT_AUTH, eku)
        self.assertIn(ExtendedKeyUsageOID.EMAIL_PROTECTION, eku)

    def test_requires_issuer_for_non_root_certificate(self):
        cert = SimpleCert("client.test")

        with self.assertRaisesRegex(RuntimeError, "No issuer cert found"):
            cert.create_cert("client")

    def test_rejects_unknown_certificate_type(self):
        root = SimpleCert("root.test")
        root.create_cert("root")
        cert = SimpleCert("client.test")
        cert.set_issuer_simple_cert(root)

        with self.assertRaisesRegex(ValueError, "Unable to handle"):
            cert.create_cert("unknown")


if __name__ == "__main__":
    unittest.main()
