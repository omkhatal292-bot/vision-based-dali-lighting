"""
make_cert.py — generate a self-signed cert for LAN HTTPS (no openssl needed).

Needed so phones can use the camera: getUserMedia() only works on
https:// or localhost. Plain http://192.168.x.x is blocked.

Usage:
    pip install cryptography
    python make_cert.py

Writes cert.pem and key.pem into the current folder.
Edit HOST_IP below if your PC's LAN address changes.
"""

import os
import datetime
import ipaddress
import socket

from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

# ── set this to your PC's LAN IP (the one the phone connects to) ─────────────
HOST_IP = os.environ.get("CERT_HOST", "127.0.0.1")
DAYS = 825


def local_ips():
    """Collect every IPv4 this machine answers on, so the cert covers them."""
    ips = {"127.0.0.1", HOST_IP}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except Exception:
        pass
    return sorted(ips)


def main():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    name = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "IN"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Local Development"),
        x509.NameAttribute(NameOID.COMMON_NAME, HOST_IP),
    ])

    sans = [x509.DNSName("localhost")]
    for ip in local_ips():
        sans.append(x509.IPAddress(ipaddress.ip_address(ip)))

    now = datetime.datetime.now(datetime.timezone.utc)

    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=DAYS))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    with open("key.pem", "wb") as f:
        f.write(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))

    with open("cert.pem", "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))

    print("Created cert.pem and key.pem")
    print("Valid for:", ", ".join(local_ips()), "+ localhost")
    print("\nNow run:")
    print("  uvicorn app:app --host 0.0.0.0 --port 8000 "
          "--ssl-keyfile key.pem --ssl-certfile cert.pem")
    print(f"\nOn the phone open:  https://{HOST_IP}:8000")


if __name__ == "__main__":
    main()
