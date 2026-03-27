import base64
import logging
import mimetypes
import os
import random
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union
from urllib.parse import quote

import requests
from dotenv import load_dotenv


SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png"}


@dataclass
class SenderConfig:
    security_server_url: str
    xroad_client_id: str
    xroad_service_id: str
    xroad_rest_path: str
    xroad_issue: str
    xroad_user_id: str
    xroad_security_server: str
    xroad_represented_party: str
    dataset_dir: Path
    send_interval_sec: int
    request_timeout_sec: int
    verify_tls: Union[bool, str]
    client_cert: Optional[Union[str, Tuple[str, str]]]


def load_config() -> SenderConfig:
    load_dotenv()

    security_server_url = (
        os.getenv("XROAD_SECURITY_SERVER_URL")
        or os.getenv("XROAD_BASE_URL")
        or ""
    ).strip()
    if not security_server_url:
        raise ValueError("XROAD_SECURITY_SERVER_URL is required.")

    xroad_client_id = os.getenv("XROAD_CLIENT_ID", "").strip()
    if not xroad_client_id:
        raise ValueError("XROAD_CLIENT_ID is required.")

    xroad_service_id = os.getenv("XROAD_SERVICE_ID", "").strip()
    if not xroad_service_id:
        raise ValueError("XROAD_SERVICE_ID is required.")

    dataset_dir = Path(os.getenv("DATASET_DIR", "./dataset")).expanduser()
    send_interval_sec = int(os.getenv("SEND_INTERVAL_SEC", "10"))
    request_timeout_sec = int(os.getenv("REQUEST_TIMEOUT_SEC", "10"))
    verify_tls = parse_verify_tls(
        os.getenv("VERIFY_TLS", "true"),
        os.getenv("XROAD_CA_BUNDLE_PATH", "").strip(),
    )
    client_cert = parse_client_cert(
        os.getenv("XROAD_CERT_PATH", "").strip(),
        os.getenv("XROAD_KEY_PATH", "").strip(),
    )

    if send_interval_sec < 1:
        raise ValueError("SEND_INTERVAL_SEC must be at least 1.")
    if request_timeout_sec < 1:
        raise ValueError("REQUEST_TIMEOUT_SEC must be at least 1.")

    return SenderConfig(
        security_server_url=security_server_url.rstrip("/"),
        xroad_client_id=xroad_client_id,
        xroad_service_id=xroad_service_id,
        xroad_rest_path=normalize_rest_path(
            os.getenv("XROAD_REST_PATH")
            or os.getenv("XROAD_SERVICE_PATH")
            or "/api/images"
        ),
        xroad_issue=os.getenv("XROAD_ISSUE", "").strip(),
        xroad_user_id=os.getenv("XROAD_USER_ID", "").strip(),
        xroad_security_server=os.getenv("XROAD_SECURITY_SERVER", "").strip(),
        xroad_represented_party=os.getenv("XROAD_REPRESENTED_PARTY", "").strip(),
        dataset_dir=dataset_dir,
        send_interval_sec=send_interval_sec,
        request_timeout_sec=request_timeout_sec,
        verify_tls=verify_tls,
        client_cert=client_cert,
    )


def parse_verify_tls(raw_verify_tls: str, ca_bundle_path: str) -> Union[bool, str]:
    normalized = raw_verify_tls.strip().lower()
    verify_tls = normalized == "true"
    if ca_bundle_path:
        bundle_path = Path(ca_bundle_path).expanduser()
        if not bundle_path.is_file():
            raise FileNotFoundError(f"CA bundle file does not exist: {bundle_path}")
        return str(bundle_path)
    return verify_tls


def parse_client_cert(
    cert_path_raw: str,
    key_path_raw: str,
) -> Optional[Union[str, Tuple[str, str]]]:
    if not cert_path_raw and not key_path_raw:
        return None
    if not cert_path_raw:
        raise ValueError("XROAD_CERT_PATH is required when XROAD_KEY_PATH is set.")

    cert_path = Path(cert_path_raw).expanduser()
    if not cert_path.is_file():
        raise FileNotFoundError(f"Client certificate file does not exist: {cert_path}")

    if not key_path_raw:
        return str(cert_path)

    key_path = Path(key_path_raw).expanduser()
    if not key_path.is_file():
        raise FileNotFoundError(f"Client key file does not exist: {key_path}")
    return str(cert_path), str(key_path)


def normalize_rest_path(raw_path: str) -> str:
    path = (raw_path or "").strip()
    if not path or path == "/":
        return ""
    if not path.startswith("/"):
        return f"/{path}"
    return path


def validate_xroad_identifier(identifier: str, min_parts: int, max_parts: int, name: str) -> None:
    parts = [part for part in identifier.strip("/").split("/") if part]
    if len(parts) < min_parts or len(parts) > max_parts:
        raise ValueError(
            f"{name} must contain between {min_parts} and {max_parts} slash-separated parts."
        )


def encode_xroad_identifier(identifier: str) -> str:
    return "/".join(quote(part, safe="") for part in identifier.strip("/").split("/") if part)


def build_request_url(config: SenderConfig) -> str:
    validate_xroad_identifier(config.xroad_client_id, 3, 4, "XROAD_CLIENT_ID")
    validate_xroad_identifier(config.xroad_service_id, 4, 5, "XROAD_SERVICE_ID")
    encoded_service_id = encode_xroad_identifier(config.xroad_service_id)
    return f"{config.security_server_url}/r1/{encoded_service_id}{config.xroad_rest_path}"


def collect_images(dataset_dir: Path) -> List[Path]:
    if not dataset_dir.exists():
        raise FileNotFoundError(f"Dataset directory does not exist: {dataset_dir}")

    images = [
        path
        for path in dataset_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    if not images:
        raise FileNotFoundError(
            f"No supported images found in dataset directory: {dataset_dir}"
        )
    return images


def build_headers(config: SenderConfig) -> Dict[str, str]:
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-Road-Client": config.xroad_client_id,
        "X-Road-Id": str(uuid.uuid4()),
    }

    optional_headers = {
        "X-Road-Issue": config.xroad_issue,
        "X-Road-UserId": config.xroad_user_id,
        "X-Road-Security-Server": config.xroad_security_server,
        "X-Road-Represented-Party": config.xroad_represented_party,
    }
    for header_name, header_value in optional_headers.items():
        if header_value:
            headers[header_name] = header_value

    return headers


def build_payload(image_path: Path) -> Dict[str, str]:
    mime_type, _ = mimetypes.guess_type(image_path.name)
    content_type = mime_type or "application/octet-stream"
    encoded_image = base64.b64encode(image_path.read_bytes()).decode("ascii")

    return {
        "image_id": str(uuid.uuid4()),
        "filename": image_path.name,
        "content_type": content_type,
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "image_base64": encoded_image,
    }


def raise_for_xroad_error(response: requests.Response) -> None:
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        body_excerpt = response.text[:500].strip()
        xroad_error = response.headers.get("X-Road-Error", "")
        detail = (
            f"status={response.status_code} "
            f"xroad_error={xroad_error or '-'} "
            f"body={body_excerpt or '-'}"
        )
        raise requests.HTTPError(detail, response=response) from exc


def send_image(
    session: requests.Session, config: SenderConfig, image_path: Path
) -> None:
    payload = build_payload(image_path)
    response = session.post(
        build_request_url(config),
        json=payload,
        headers=build_headers(config),
        timeout=config.request_timeout_sec,
        verify=config.verify_tls,
        cert=config.client_cert,
        allow_redirects=False,
    )
    raise_for_xroad_error(response)
    logging.info(
        "Sent image filename=%s status=%s client=%s service=%s request_id=%s",
        payload["filename"],
        response.status_code,
        response.headers.get("X-Road-Client", config.xroad_client_id),
        response.headers.get("X-Road-Service", config.xroad_service_id),
        response.headers.get("X-Road-Request-Id", "-"),
    )


def run_sender() -> None:
    config = load_config()
    images = collect_images(config.dataset_dir)
    logging.info("Loaded %s images from %s", len(images), config.dataset_dir)
    logging.info(
        "X-Road target security_server=%s service_id=%s rest_path=%s",
        config.security_server_url,
        config.xroad_service_id,
        config.xroad_rest_path or "/",
    )

    with requests.Session() as session:
        while True:
            image_path = random.choice(images)
            try:
                send_image(session, config, image_path)
            except requests.RequestException as exc:
                logging.error("Failed to send image filename=%s error=%s", image_path.name, exc)
            time.sleep(config.send_interval_sec)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    try:
        run_sender()
    except KeyboardInterrupt:
        logging.info("Sender stopped by user.")
    except Exception as exc:
        logging.error("Sender failed to start: %s", exc)
        raise SystemExit(1) from exc
