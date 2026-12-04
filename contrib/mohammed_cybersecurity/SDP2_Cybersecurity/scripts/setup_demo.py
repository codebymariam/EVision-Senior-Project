"""Generate fresh, private local demo credentials and a localhost TLS certificate."""
import argparse
import ipaddress
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def setup(runtime):
    runtime = Path(runtime).resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    config_path = runtime / "config.json"
    if any((runtime / name).exists() for name in ("config.json", "localhost.key", "localhost.crt")):
        raise FileExistsError("Runtime already provisioned; use another runtime directory to preserve replay state")
    try:
        os.chmod(runtime, 0o700)
    except OSError:
        pass
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EVGuard localhost development")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([
                x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                key_encipherment=True, data_encipherment=False, key_agreement=False,
                key_cert_sign=False, crl_sign=False, encipher_only=None, decipher_only=None), critical=True)
            .sign(key, hashes.SHA256()))
    config = {"admin_token": secrets.token_urlsafe(32), "db_path": "security.sqlite3",
              "certificate": "localhost.crt", "private_key": "localhost.key",
              "devices": {"demo-logger": {"secret": secrets.token_urlsafe(48),
                  "api_token": secrets.token_urlsafe(32), "site_id": "acn-caltech",
                  "source_dataset": "ACN", "stream_id": "acn-demo-v1",
                  "data_origin": "external_replay", "max_energy_kwh": 500.0}}}
    files = {"localhost.key": key.private_bytes(serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
             "localhost.crt": cert.public_bytes(serialization.Encoding.PEM),
             "config.json": (json.dumps(config, indent=2) + "\n").encode()}
    for name, content in files.items():
        descriptor = os.open(runtime / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
    return config_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=Path(__file__).resolve().parents[1] / "runtime")
    args = parser.parse_args()
    result = setup(args.runtime)
    print(f"Created local credentials and verified-HTTPS certificate in {result.parent}")
    print("Keep this runtime directory private. Windows uses your directory's existing access controls.")
