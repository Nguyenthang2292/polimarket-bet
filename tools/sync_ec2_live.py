#!/usr/bin/env python3
"""Sync polimarket-bet source updates to EC2 live_trade using boto3 + SSH.

Uses AWS credentials from .env, fetches current EC2 IP dynamically,
then syncs to both:
  /opt/polimarket-bet         (Hermes/systemd production path)
  /home/ec2-user/headless     (legacy Docker path)

Mimics the Hermes runbook Section 17 update flow:
  1. Stop trading services
  2. git pull on EC2
  3. Re-run setup_runtime + install_services
  4. Start services
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import tarfile
from pathlib import Path
from typing import Sequence


# ----- constants from runbook -----
EC2_INSTANCE_ID = "i-02b4718158f58e25d"
EC2_REGION = "eu-west-1"
EC2_USER = "ec2-user"
SYSTEMD_APP_DIR = "/opt/polimarket-bet"
LEGACY_APP_DIR = "/home/ec2-user/headless"
SSH_KEY = r"C:\Users\Admin\.ssh\codex-headless-eic"


def load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        values[key] = value
    return values


def fetch_ec2_ip(env: dict[str, str]) -> str:
    import boto3

    aws_access_key = env.get("AWS_ACCESS_KEY_ID", "")
    aws_secret_key = env.get("AWS_SECRET_ACCESS_KEY", "")
    aws_region = env.get("AWS_REGION", EC2_REGION)

    if not aws_access_key or not aws_secret_key:
        print("[WARN] AWS creds not found in .env, trying default credential chain")

    kwargs: dict = {}
    if aws_access_key and aws_secret_key:
        kwargs["aws_access_key_id"] = aws_access_key
        kwargs["aws_secret_access_key"] = aws_secret_key

    ec2 = boto3.client("ec2", region_name=EC2_REGION, **kwargs)
    resp = ec2.describe_instances(InstanceIds=[EC2_INSTANCE_ID])
    reservations = resp.get("Reservations") or []
    if not reservations:
        raise RuntimeError(f"Instance {EC2_INSTANCE_ID} not found in {EC2_REGION}")

    instance = reservations[0]["Instances"][0]
    state = instance["State"]["Name"]
    if state != "running":
        raise RuntimeError(f"Instance {EC2_INSTANCE_ID} is {state}, not running")

    ip = instance.get("PublicIpAddress")
    if not ip:
        raise RuntimeError(f"Instance {EC2_INSTANCE_ID} has no public IP")
    return ip


def run(command: Sequence[str], *, cwd: Path | None = None) -> None:
    print(f"  $ {shlex.join(command)}")
    subprocess.run(command, cwd=cwd, check=True)


def remote(host: str, script: str) -> None:
    cmd = f"ssh -i {shlex.quote(SSH_KEY)} {shlex.quote(EC2_USER + '@' + host)} bash -s"
    print(f"  $ {cmd} <<'REMOTE'")
    print(script.rstrip())
    print("  REMOTE")
    subprocess.run(
        ["ssh", "-i", SSH_KEY, f"{EC2_USER}@{host}", "bash", "-s"],
        input=script,
        text=True,
        check=True,
    )


def build_source_archive(repo_root: Path) -> Path:
    tmp = tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False)
    arc_path = Path(tmp.name)
    tmp.close()

    include_dirs = ["src", "tests", "tools", "deploy"]
    include_files = ["control_config.yaml", "pyproject.toml", "requirements.txt"]

    with tarfile.open(arc_path, "w:gz") as archive:
        for dirname in include_dirs:
            d = repo_root / dirname
            if not d.exists():
                continue
            for path in d.rglob("*"):
                if path.is_dir():
                    continue
                if "__pycache__" in path.parts or path.suffix == ".pyc":
                    continue
                if ".pytest_cache" in path.parts:
                    continue
                archive.add(path, arcname=path.relative_to(repo_root).as_posix())
        for fname in include_files:
            p = repo_root / fname
            if p.exists():
                archive.add(p, arcname=fname)
    return arc_path


def sync_systemd(host: str, repo_root: Path) -> None:
    """Sync to /opt/polimarket-bet via git pull + scripts (Hermes runbook §17)."""

    print("\n[1/4] Building source archive...")
    arc = build_source_archive(repo_root)
    remote_arc = "/tmp/polimarket_sync.tar.gz"

    print(f"[2/4] Uploading {arc.stat().st_size / 1024:.1f} KB to EC2...")
    run(["scp", "-i", SSH_KEY, str(arc), f"{EC2_USER}@{host}:{remote_arc}"])
    arc.unlink()

    print("[3/4] Stopping services + extracting + re-running setup...")
    remote(
        host,
        f"""\
set -eu
echo "=== Stopping trading services ==="
sudo systemctl stop btc-auto live-trading polimarket-agent hermes-orchestrator 2>/dev/null || true

echo "=== Extracting source to {shlex.quote(SYSTEMD_APP_DIR)} ==="
sudo tar -xzf {shlex.quote(remote_arc)} -C {shlex.quote(SYSTEMD_APP_DIR)}
sudo chown -R polimarket:polimarket {shlex.quote(SYSTEMD_APP_DIR)}
rm -f {shlex.quote(remote_arc)}

echo "=== Re-running setup_runtime.sh ==="
cd {shlex.quote(SYSTEMD_APP_DIR)}
sudo APP_DIR={shlex.quote(SYSTEMD_APP_DIR)} EC2_MINIMAL_DEPS=1 \\
  bash src/hermes_orchestrator/docs/scripts/02_setup_runtime.sh

echo "=== Re-running install_services.sh ==="
sudo APP_DIR={shlex.quote(SYSTEMD_APP_DIR)} \\
  bash src/hermes_orchestrator/docs/scripts/04_install_services.sh

echo "=== Running verify_deploy.sh ==="
sudo APP_DIR={shlex.quote(SYSTEMD_APP_DIR)} \\
  bash src/hermes_orchestrator/docs/scripts/06_verify_deploy.sh

echo "=== Restarting services ==="
sudo APP_DIR={shlex.quote(SYSTEMD_APP_DIR)} \\
  bash src/hermes_orchestrator/docs/scripts/05_start_services.sh --all

echo "=== Done: systemd path ==="
""",
    )


def sync_legacy(host: str, repo_root: Path) -> None:
    """Sync src/ to /home/ec2-user/headless + Docker restart."""

    remote_arc = "/tmp/headless_sync.tar.gz"

    # Build archive using existing deploy script logic
    arc = build_source_archive(repo_root)
    print(f"  Uploading {arc.stat().st_size / 1024:.1f} KB...")
    run(["scp", "-i", SSH_KEY, str(arc), f"{EC2_USER}@{host}:{remote_arc}"])
    arc.unlink()

    remote(
        host,
        f"""\
set -eu
echo "=== Stopping headless Docker container ==="
docker stop headless 2>/dev/null || true

echo "=== Extracting source to {shlex.quote(LEGACY_APP_DIR)} ==="
tar -xzf {shlex.quote(remote_arc)} -C {shlex.quote(LEGACY_APP_DIR)}
rm -f {shlex.quote(remote_arc)}

echo "=== Restarting headless container ==="
docker start headless 2>/dev/null || true
sleep 3
docker ps --filter name=headless --format '{{{{.Names}}}} {{{{.Status}}}}'
docker logs --tail 60 headless 2>&1 | grep -iE 'live_headless_starting|error|Traceback|ImportError' || true

echo "=== Done: legacy Docker path ==="
""",
    )


def verify_services(host: str) -> None:
    print("\n[Verify] Checking service status on EC2...")
    remote(
        host,
        r"""\
set -eu
echo "--- systemd services ---"
sudo systemctl status hermes hermes-log-monitor btc-auto live-trading polimarket-agent hermes-orchestrator --no-pager --lines=3 2>/dev/null || true

echo ""
echo "--- Docker container ---"
docker ps --filter name=headless --format '{{.Names}} {{.Status}} {{.Image}}' 2>/dev/null || true

echo ""
echo "--- Recent orchestrator log (last 20 lines) ---"
sudo journalctl -u hermes-orchestrator -n 20 --no-pager 2>/dev/null || true

echo ""
echo "--- Recent live-trading log (last 20 lines) ---"
sudo journalctl -u live-trading -n 20 --no-pager 2>/dev/null || true
""",
    )


def resolve_repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def main() -> int:
    repo_root = resolve_repo_root()
    env_file = repo_root / ".env"

    print(f"=== SYNC EC2 LIVE TRADE ===")
    print(f"  Repo root: {repo_root}")
    print(f"  Env file:  {env_file}")

    env = load_dotenv(env_file)
    print(f"  AWS_REGION from .env: {env.get('AWS_REGION', '(not set)')}")

    print("\n[0/4] Fetching EC2 public IP via boto3...")
    host = fetch_ec2_ip(env)
    print(f"  EC2_HOST = {host}")

    sync_systemd(host, repo_root)
    sync_legacy(host, repo_root)
    verify_services(host)

    print("\n=== SYNC COMPLETE ===")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as e:
        print(f"\n[ERROR] {e}", file=sys.stderr)
        raise SystemExit(1)
