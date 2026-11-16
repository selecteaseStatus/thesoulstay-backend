#!/usr/bin/env python
import os
import sys


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

    if not os.environ.get("SSL_CERT_FILE"):
        try:
            import certifi

            os.environ["SSL_CERT_FILE"] = certifi.where()
        except Exception:
            for candidate in (
                "/opt/homebrew/etc/openssl@3/cert.pem",
                "/opt/homebrew/etc/ca-certificates/cert.pem",
                "/etc/ssl/cert.pem",
                "/usr/local/etc/openssl/cert.pem",
                "/etc/ssl/certs/ca-certificates.crt",
                "/etc/pki/tls/certs/ca-bundle.crt",
            ):
                if os.path.exists(candidate):
                    os.environ["SSL_CERT_FILE"] = candidate
                    break

    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Django is not installed. Install the dependencies in requirements.txt first."
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
