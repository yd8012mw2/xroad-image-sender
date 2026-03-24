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
from typing import Dict, List

import requests
from dotenv import load_dotenv


SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png"}


@dataclass
class SenderConfig:
    xroad_base_url: str
    xroad_service_path: str
    xroad_client_id: str
    xroad_member_class: str
    xroad_member_code: str
    xroad_subsystem_code: str
    dataset_dir: Path
    send_interval_sec: int
    request_timeout_sec: int
    verify_tls: bool


def load_config() -> SenderConfig:
    load_dotenv()

    xroad_base_url = os.getenv("XROAD_BASE_URL", "").strip()
    if not xroad_base_url:
        raise ValueError("XROAD_BASE_URL is required.")

    dataset_dir = Path(os.getenv("DATASET_DIR", "./dataset")).expanduser()
    send_interval_sec = int(os.getenv("SEND_INTERVAL_SEC", "10"))
    request_timeout_sec = int(os.getenv("REQUEST_TIMEOUT_SEC", "10"))
    verify_tls = os.getenv("VERIFY_TLS", "true").strip().lower() == "true"
    if send_interval_sec < 1:
        raise ValueError("SEND_INTERVAL_SEC must be at least 1.")
    if request_timeout_sec < 1:
        raise ValueError("REQUEST_TIMEOUT_SEC must be at least 1.")

    return SenderConfig(
        xroad_base_url=xroad_base_url.rstrip("/"),
        xroad_service_path=os.getenv("XROAD_SERVICE_PATH", "/api/images").strip() or "/api/images",
        xroad_client_id=os.getenv("XROAD_CLIENT_ID", "").strip(),
        xroad_member_class=os.getenv("XROAD_MEMBER_CLASS", "").strip(),
        xroad_member_code=os.getenv("XROAD_MEMBER_CODE", "").strip(),
        xroad_subsystem_code=os.getenv("XROAD_SUBSYSTEM_CODE", "").strip(),
        dataset_dir=dataset_dir,
        send_interval_sec=send_interval_sec,
        request_timeout_sec=request_timeout_sec,
        verify_tls=verify_tls,
    )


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
    headers = {"Content-Type": "application/json"}

    if config.xroad_client_id:
        headers["X-Road-Client"] = config.xroad_client_id
    if config.xroad_member_class:
        headers["X-Road-Member-Class"] = config.xroad_member_class
    if config.xroad_member_code:
        headers["X-Road-Member-Code"] = config.xroad_member_code
    if config.xroad_subsystem_code:
        headers["X-Road-Subsystem-Code"] = config.xroad_subsystem_code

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


def send_image(
    session: requests.Session, config: SenderConfig, image_path: Path
) -> None:
    payload = build_payload(image_path)
    url = f"{config.xroad_base_url}{config.xroad_service_path}"

    response = session.post(
        url,
        json=payload,
        headers=build_headers(config),
        timeout=config.request_timeout_sec,
        verify=config.verify_tls,
    )
    response.raise_for_status()
    logging.info(
        "Sent image filename=%s status=%s sent_at=%s",
        payload["filename"],
        response.status_code,
        payload["sent_at"],
    )


def run_sender() -> None:
    config = load_config()
    images = collect_images(config.dataset_dir)
    logging.info("Loaded %s images from %s", len(images), config.dataset_dir)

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
