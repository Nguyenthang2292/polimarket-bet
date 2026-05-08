#!/usr/bin/env python3
"""Automation helpers for agent-runbook-deploy.md.

The script keeps the manual runbook steps available as small actions:

    python agent_runbook_deploy.py config
    python agent_runbook_deploy.py build-vnc
    python agent_runbook_deploy.py start-vnc
    python agent_runbook_deploy.py open-vnc-tunnel
    python agent_runbook_deploy.py stop-vnc
    python agent_runbook_deploy.py fast-deploy
    python agent_runbook_deploy.py full-rebuild
    python agent_runbook_deploy.py verify
    python agent_runbook_deploy.py smoke-all

It fetches the EC2 public IP through boto3 by default, matching the runbook.
Set --skip-ec2-lookup to use EC2_HOST from .env or the environment.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


DEFAULT_INSTANCE_ID = "i-02b4718158f58e25d"
DEFAULT_REGION = "eu-west-1"
DEFAULT_EC2_USER = "ec2-user"
DEFAULT_APP_DIR = "/home/ec2-user/headless"
DEFAULT_SSH_KEY = r"C:\Users\Admin\.ssh\wcopy_eic"
DEFAULT_CONTAINER_NAME = "headless"
DEFAULT_IMAGE_TAG = "headless:latest"


class DeployError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeployConfig:
    repo_root: Path
    env_file: Path
    instance_id: str
    region: str
    host: str
    user: str
    target: str
    ssh_key: str
    app_dir: str
    container_name: str
    image_tag: str


def repo_root_from_script() -> Path:
    # scripts/ -> runbook/ -> docs/ -> live_trading/ -> src/ -> repo root
    return Path(__file__).resolve().parents[5]


def load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        values[key.strip()] = value
    return values


def first_value(*values: str | None, default: str) -> str:
    for value in values:
        if value:
            return value
    return default


def fetch_ec2_public_ip(instance_id: str, region: str) -> str:
    try:
        import boto3  # type: ignore[import-not-found]
    except ImportError as exc:
        raise DeployError(
            "boto3 is required to fetch EC2_HOST. Install it or pass --skip-ec2-lookup."
        ) from exc

    ec2 = boto3.client("ec2", region_name=region)
    response = ec2.describe_instances(InstanceIds=[instance_id])
    reservations = response.get("Reservations") or []
    if not reservations:
        raise DeployError(f"instance {instance_id} not found in {region}")

    instance = reservations[0]["Instances"][0]
    state = instance["State"]["Name"]
    if state != "running":
        raise DeployError(f"instance {instance_id} is {state}, not running")

    public_ip = instance.get("PublicIpAddress")
    if not public_ip:
        raise DeployError(f"instance {instance_id} has no public IP")
    return public_ip


def resolve_config(args: argparse.Namespace) -> DeployConfig:
    repo_root = repo_root_from_script()
    env_file = (repo_root / args.env_file).resolve() if args.env_file else repo_root / ".env"
    env_values = load_dotenv(env_file)

    instance_id = first_value(
        args.instance_id,
        os.environ.get("EC2_INSTANCE_ID"),
        env_values.get("EC2_INSTANCE_ID"),
        default=DEFAULT_INSTANCE_ID,
    )
    region = first_value(
        args.region,
        os.environ.get("EC2_REGION"),
        env_values.get("EC2_REGION"),
        default=DEFAULT_REGION,
    )
    host = first_value(
        args.host,
        os.environ.get("EC2_HOST"),
        env_values.get("EC2_HOST"),
        default="",
    )
    if not args.skip_ec2_lookup:
        host = fetch_ec2_public_ip(instance_id, region)
    if not host:
        raise DeployError("EC2_HOST is empty; fetch it with boto3 or set --host/EC2_HOST")

    user = first_value(args.user, os.environ.get("EC2_USER"), env_values.get("EC2_USER"), default=DEFAULT_EC2_USER)
    ssh_key = first_value(
        args.ssh_key,
        os.environ.get("EC2_SSH_KEY"),
        env_values.get("EC2_SSH_KEY"),
        default=DEFAULT_SSH_KEY,
    )
    app_dir = first_value(
        args.app_dir,
        os.environ.get("HEADLESS_APP_DIR"),
        env_values.get("HEADLESS_APP_DIR"),
        default=DEFAULT_APP_DIR,
    )
    container_name = first_value(
        args.container_name,
        os.environ.get("HEADLESS_CONTAINER_NAME"),
        env_values.get("HEADLESS_CONTAINER_NAME"),
        default=DEFAULT_CONTAINER_NAME,
    )
    image_tag = first_value(
        args.image_tag,
        os.environ.get("HEADLESS_IMAGE_TAG"),
        env_values.get("HEADLESS_IMAGE_TAG"),
        default=DEFAULT_IMAGE_TAG,
    )

    return DeployConfig(
        repo_root=repo_root,
        env_file=env_file,
        instance_id=instance_id,
        region=region,
        host=host,
        user=user,
        target=f"{user}@{host}",
        ssh_key=ssh_key,
        app_dir=app_dir,
        container_name=container_name,
        image_tag=image_tag,
    )


def command_text(command: Sequence[str]) -> str:
    return " ".join(shlex.quote(part) for part in command)


def run(command: Sequence[str], *, cwd: Path | None = None, dry_run: bool = False) -> None:
    print(f"[runbook-deploy] $ {command_text(command)}")
    if dry_run:
        return
    subprocess.run(command, cwd=cwd, check=True)


def capture(command: Sequence[str], *, cwd: Path | None = None, dry_run: bool = False) -> str:
    print(f"[runbook-deploy] $ {command_text(command)}")
    if dry_run:
        return ""
    result = subprocess.run(command, cwd=cwd, check=True, text=True, stdout=subprocess.PIPE)
    return result.stdout.strip()


def shell_quote(value: str) -> str:
    return shlex.quote(value)


def ssh_base(config: DeployConfig) -> list[str]:
    return ["ssh", "-i", config.ssh_key, config.target]


def scp_base(config: DeployConfig) -> list[str]:
    return ["scp", "-i", config.ssh_key]


def run_remote_bash(
    config: DeployConfig,
    script: str,
    *,
    cd_app_dir: bool = True,
    dry_run: bool = False,
) -> None:
    remote_command = "bash -s"
    if cd_app_dir:
        remote_command = f"cd {shell_quote(config.app_dir)} && bash -s"
    command = [*ssh_base(config), remote_command]
    print(f"[runbook-deploy] $ {command_text(command)} <<'REMOTE'")
    if dry_run:
        print(script.rstrip())
        print("REMOTE")
        return
    subprocess.run(command, input=script, text=True, check=True)


def print_config(config: DeployConfig) -> None:
    payload = {
        "EC2_INSTANCE_ID": config.instance_id,
        "EC2_REGION": config.region,
        "EC2_HOST": config.host,
        "EC2_TARGET": config.target,
        "APP_DIR": config.app_dir,
        "EC2_SSH_KEY": config.ssh_key,
        "HEADLESS_CONTAINER_NAME": config.container_name,
        "HEADLESS_IMAGE_TAG": config.image_tag,
        "ENV_FILE": str(config.env_file),
    }
    print(json.dumps(payload, indent=2))


def build_vnc(config: DeployConfig, *, dry_run: bool = False) -> None:
    run_remote_bash(
        config,
        r"""
set -eu
cat > Dockerfile.grok-vnc <<'EOF'
FROM headless:latest
USER root
RUN apt-get update && apt-get install -y --no-install-recommends \
    fluxbox novnc websockify x11vnc \
  && rm -rf /var/lib/apt/lists/*
RUN printf '%s\n' \
  '#!/bin/bash' \
  'set -e' \
  'export DISPLAY="${DISPLAY:-:99}"' \
  'display_num="${DISPLAY#:}"' \
  'rm -f "/tmp/.X${display_num}-lock" "/tmp/.X11-unix/X${display_num}"' \
  'Xvfb "$DISPLAY" -screen 0 1280x800x24 -nolisten tcp -ac >/tmp/xvfb.log 2>&1 &' \
  'xvfb_pid="$!"' \
  'for _ in $(seq 1 50); do' \
  '  if [ -S "/tmp/.X11-unix/X${display_num}" ]; then break; fi' \
  '  if ! kill -0 "$xvfb_pid" 2>/dev/null; then cat /tmp/xvfb.log >&2; exit 1; fi' \
  '  sleep 0.1' \
  'done' \
  'fluxbox >/tmp/fluxbox.log 2>&1 &' \
  'python - <<PY >/tmp/open-grok.log 2>&1 &' \
  'import os, time' \
  'from playwright.sync_api import sync_playwright' \
  'profile = "/app/browser-profiles/grok"' \
  'os.makedirs(profile, exist_ok=True)' \
  'time.sleep(2)' \
  'args = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled"]' \
  'with sync_playwright() as p:' \
  '    context = p.chromium.launch_persistent_context(profile, headless=False, args=args, viewport={"width": 1280, "height": 800})' \
  '    page = context.pages[0] if context.pages else context.new_page()' \
  '    try:' \
  '        page.goto("https://grok.com/", wait_until="domcontentloaded", timeout=60000)' \
  '    except Exception as exc:' \
  '        print(f"initial navigation failed: {exc}", flush=True)' \
  '    while True:' \
  '        time.sleep(3600)' \
  'PY' \
  'x11vnc -display "$DISPLAY" -forever -shared -nopw -listen 127.0.0.1 >/tmp/x11vnc.log 2>&1 &' \
  'websockify --web=/usr/share/novnc/ 6080 127.0.0.1:5900' \
  > /app/vnc-entrypoint.sh
RUN chmod +x /app/vnc-entrypoint.sh
ENTRYPOINT ["/app/vnc-entrypoint.sh"]
EOF
docker build -f Dockerfile.grok-vnc -t headless-vnc:latest .
""",
        dry_run=dry_run,
    )


def start_vnc(config: DeployConfig, *, dry_run: bool = False) -> None:
    run_remote_bash(
        config,
        r"""
set -eu
docker rm -f headless-vnc >/dev/null 2>&1 || true
docker stop headless >/dev/null 2>&1 || true
mkdir -p .cookies browser-profiles/grok
find browser-profiles/grok \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete
docker run -d --name headless-vnc --restart no \
  --mount type=bind,source="$PWD/.cookies",target=/app/.cookies \
  --mount type=bind,source="$PWD/browser-profiles/grok",target=/app/browser-profiles/grok \
  -p 127.0.0.1:6080:6080 \
  headless-vnc:latest
""",
        dry_run=dry_run,
    )
    print("[runbook-deploy] noVNC URL: http://127.0.0.1:6080/vnc.html?host=127.0.0.1&port=6080&autoconnect=1&resize=scale")


def open_vnc_tunnel(config: DeployConfig, *, dry_run: bool = False) -> None:
    command = [
        "ssh",
        "-N",
        "-L",
        "127.0.0.1:6080:127.0.0.1:6080",
        "-i",
        config.ssh_key,
        config.target,
    ]
    print(f"[runbook-deploy] $ {command_text(command)}")
    if dry_run:
        return

    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        process = subprocess.Popen(command, creationflags=flags)
        print(f"[runbook-deploy] tunnel process started: pid={process.pid}")
    else:
        run(["ssh", "-f", *command[1:]], dry_run=False)
    print("[runbook-deploy] open: http://127.0.0.1:6080/vnc.html?host=127.0.0.1&port=6080&autoconnect=1&resize=scale")


def stop_vnc(config: DeployConfig, *, dry_run: bool = False) -> None:
    run_remote_bash(
        config,
        r"""
set -eu
docker rm -f headless-vnc >/dev/null 2>&1 || true
find browser-profiles/grok \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete
chmod -R go-rwx .cookies browser-profiles/grok
""",
        dry_run=dry_run,
    )


def iter_source_files(root: Path) -> Iterable[Path]:
    include_roots = [root / "src", root / "tools"]
    include_files = [root / "control_config.yaml"]
    for include_root in include_roots:
        if not include_root.exists():
            continue
        for path in include_root.rglob("*"):
            if path.is_dir():
                continue
            parts = set(path.parts)
            if "__pycache__" in parts or path.suffix == ".pyc":
                continue
            yield path
    for path in include_files:
        if path.exists():
            yield path


def make_source_archive(config: DeployConfig, output_path: Path) -> None:
    with tarfile.open(output_path, "w:gz") as archive:
        for path in iter_source_files(config.repo_root):
            archive.add(path, arcname=path.relative_to(config.repo_root).as_posix())
        deploy_script = Path(__file__).resolve().with_name("deploy_headless.sh")
        archive.add(deploy_script, arcname="deploy_headless.sh")


def sync_source(config: DeployConfig, *, dry_run: bool = False) -> None:
    with tempfile.TemporaryDirectory(prefix="headless-source-sync-") as tmpdir:
        archive_path = Path(tmpdir) / "headless_source_sync.tar.gz"
        make_source_archive(config, archive_path)
        remote_archive = f"/tmp/{archive_path.name}"

        run([*scp_base(config), str(archive_path), f"{config.target}:{remote_archive}"], dry_run=dry_run)
        run_remote_bash(
            config,
            f"""
set -eu
mkdir -p {shell_quote(config.app_dir)}
tar -xzf {shell_quote(remote_archive)} -C {shell_quote(config.app_dir)}
chmod +x {shell_quote(config.app_dir)}/deploy_headless.sh 2>/dev/null || true
find {shell_quote(config.app_dir)}/src -name '*.pyc' -delete 2>/dev/null || true
find {shell_quote(config.app_dir)}/src -name '__pycache__' -type d -exec rm -rf {{}} + 2>/dev/null || true
rm -f {shell_quote(remote_archive)}
""",
            cd_app_dir=False,
            dry_run=dry_run,
        )


def fast_deploy(config: DeployConfig, *, dry_run: bool = False) -> None:
    sync_source(config, dry_run=dry_run)
    run_remote_bash(
        config,
        rf"""
set -eu
docker restart {shell_quote(config.container_name)}
docker ps --filter name={shell_quote(config.container_name)} --format '{{{{.Names}}}} {{{{.Status}}}} {{{{.Image}}}}'
docker logs --tail 80 {shell_quote(config.container_name)} 2>&1 | grep -iE 'live_headless_starting|tp_config_load_failed|No module named PIL|Traceback|ModuleNotFoundError|error' || true
""",
        cd_app_dir=False,
        dry_run=dry_run,
    )


def full_rebuild(config: DeployConfig, *, no_sync_source: bool, dry_run: bool = False) -> None:
    if not no_sync_source:
        sync_source(config, dry_run=dry_run)

    run(["docker", "build", "-f", "Dockerfile.headless", "-t", config.image_tag, "."], cwd=config.repo_root, dry_run=dry_run)
    with tempfile.TemporaryDirectory(prefix="headless-image-") as tmpdir:
        local_archive = Path(tmpdir) / "headless.tar"
        remote_archive = f"{config.app_dir}/headless.tar"
        run(["docker", "save", "-o", str(local_archive), config.image_tag], cwd=config.repo_root, dry_run=dry_run)
        run([*scp_base(config), str(local_archive), f"{config.target}:{remote_archive}"], dry_run=dry_run)
        run_remote_bash(
            config,
            f"set -eu\nbash {shell_quote(config.app_dir)}/deploy_headless.sh {shell_quote(remote_archive)}\n",
            cd_app_dir=False,
            dry_run=dry_run,
        )


def verify(config: DeployConfig, *, dry_run: bool = False) -> None:
    run_remote_bash(
        config,
        rf"""
set -eu
docker ps --filter name={shell_quote(config.container_name)} --format '{{{{.Names}}}} {{{{.Status}}}} {{{{.Image}}}}'
docker inspect -f 'restart={{{{.HostConfig.RestartPolicy.Name}}}} image={{{{.Image}}}} started={{{{.State.StartedAt}}}}' {shell_quote(config.container_name)}
docker logs --tail 120 {shell_quote(config.container_name)} 2>&1 | grep -iE 'live_headless_starting|captcha|cloudflare|auth_failed|API_KEY_INVALID|ImportError|ModuleNotFoundError|Traceback|error' || true
""",
        cd_app_dir=False,
        dry_run=dry_run,
    )


def smoke_grok(config: DeployConfig, *, delete_new_conversation: bool, dry_run: bool = False) -> None:
    delete_flag = " \\\n  --delete-new-conversation" if delete_new_conversation else ""
    run_remote_bash(
        config,
        f"""
set -eu
APP_DIR="${{APP_DIR:-$PWD}}"
source .env
export DISPLAY=:99
was_running="$(docker inspect -f '{{{{.State.Running}}}}' {shell_quote(config.container_name)} 2>/dev/null || echo false)"
if [ "$was_running" = "true" ]; then
  docker stop {shell_quote(config.container_name)} >/dev/null
fi
trap 'find browser-profiles/grok \\( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \\) -delete 2>/dev/null || true; if [ "$was_running" = "true" ]; then docker start {shell_quote(config.container_name)} >/dev/null || true; fi' EXIT
find browser-profiles/grok \
  \\( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \\) -delete 2>/dev/null || true
python tools/headless_web_smoke.py \
  --provider grok \
  --profile-dir "$APP_DIR/browser-profiles/grok" \
  --headed \
  --timeout-sec 180 \
  --cleanup-every 1 \
  --keep-last 1{delete_flag}
""",
        dry_run=dry_run,
    )


def smoke_gemini(config: DeployConfig, *, dry_run: bool = False) -> None:
    run_remote_bash(
        config,
        rf"""
set -eu
docker exec -i -w /app {shell_quote(config.container_name)} python - <<'PY'
import asyncio
import os

from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.rotating_gemini_client import RotatingGeminiClient

raw = (
    os.getenv('GEMINI_API_KEYS')
    or os.getenv('GEMINI_TEXT_API_KEYS')
    or os.getenv('GEMINI_TEXT_API_KEY')
    or ''
)
keys = [key.strip() for key in raw.split(',') if key.strip()]
if not keys:
    raise SystemExit('Gemini API key env var is empty')

client = (
    RotatingGeminiClient.from_key_string(raw, model=os.getenv('GEMINI_TEXT_MODEL', 'auto'))
    if len(keys) > 1
    else GeminiTextClient(api_key=keys[0], model=os.getenv('GEMINI_TEXT_MODEL', 'auto'))
)

async def main() -> None:
    text = await client.complete_with_search('Return exactly: GEMINI_API_OK')
    print(f'gemini_key_count={{len(keys)}}')
    print(f'gemini_response_chars={{len(text)}}')
    print('gemini_response_preview=' + ' '.join(text.strip().split())[:100])

asyncio.run(main())
PY
""",
        cd_app_dir=False,
        dry_run=dry_run,
    )


def prod_log_check(config: DeployConfig, *, dry_run: bool = False) -> None:
    run_remote_bash(
        config,
        rf"""
set -eu
docker logs --tail 500 {shell_quote(config.container_name)} 2>&1 | grep -iE 'invalid signal|extraction failed|grok_invalid_signal|Gemini extraction returned invalid|Grok extraction returned invalid|provider_circuit.opened_source|status.: .error|captcha|cloudflare|auth_failed|API_KEY_INVALID|ModuleNotFoundError|ImportError|Traceback' || true
""",
        cd_app_dir=False,
        dry_run=dry_run,
    )


def smoke_all(config: DeployConfig, *, dry_run: bool = False) -> None:
    smoke_grok(config, delete_new_conversation=False, dry_run=dry_run)
    smoke_gemini(config, dry_run=dry_run)
    smoke_grok(config, delete_new_conversation=True, dry_run=dry_run)
    prod_log_check(config, dry_run=dry_run)


def install_shell_completion_hint() -> None:
    pass


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Automate repeated agent deploy runbook steps.")
    parser.add_argument(
        "action",
        choices=[
            "config",
            "sync-source",
            "build-vnc",
            "start-vnc",
            "open-vnc-tunnel",
            "stop-vnc",
            "fast-deploy",
            "full-rebuild",
            "verify",
            "smoke-grok",
            "smoke-gemini",
            "smoke-cleanup",
            "prod-log-check",
            "smoke-all",
            "post-deploy-check",
        ],
    )
    parser.add_argument("--env-file", default=".env", help="Path to .env relative to repo root, or absolute path.")
    parser.add_argument("--instance-id", default=None)
    parser.add_argument("--region", default=None)
    parser.add_argument("--host", default=None, help="Override EC2 host IP.")
    parser.add_argument("--user", default=None)
    parser.add_argument("--ssh-key", default=None)
    parser.add_argument("--app-dir", default=None)
    parser.add_argument("--container-name", default=None)
    parser.add_argument("--image-tag", default=None)
    parser.add_argument("--skip-ec2-lookup", action="store_true", help="Use EC2_HOST instead of boto3 lookup.")
    parser.add_argument("--no-sync-source", action="store_true", help="Do not sync src/tools/control_config/deploy script before full rebuild.")
    parser.add_argument("--dry-run", action="store_true", help="Print commands without executing them.")
    return parser.parse_args(argv)


def main(argv: Sequence[str]) -> int:
    args = parse_args(argv)
    env_file_arg = Path(args.env_file)
    if env_file_arg.is_absolute():
        args.env_file = str(env_file_arg)
    config = resolve_config(args)

    actions = {
        "config": lambda: print_config(config),
        "sync-source": lambda: sync_source(config, dry_run=args.dry_run),
        "build-vnc": lambda: build_vnc(config, dry_run=args.dry_run),
        "start-vnc": lambda: start_vnc(config, dry_run=args.dry_run),
        "open-vnc-tunnel": lambda: open_vnc_tunnel(config, dry_run=args.dry_run),
        "stop-vnc": lambda: stop_vnc(config, dry_run=args.dry_run),
        "fast-deploy": lambda: fast_deploy(config, dry_run=args.dry_run),
        "full-rebuild": lambda: full_rebuild(config, no_sync_source=args.no_sync_source, dry_run=args.dry_run),
        "verify": lambda: verify(config, dry_run=args.dry_run),
        "smoke-grok": lambda: smoke_grok(config, delete_new_conversation=False, dry_run=args.dry_run),
        "smoke-gemini": lambda: smoke_gemini(config, dry_run=args.dry_run),
        "smoke-cleanup": lambda: smoke_grok(config, delete_new_conversation=True, dry_run=args.dry_run),
        "prod-log-check": lambda: prod_log_check(config, dry_run=args.dry_run),
        "smoke-all": lambda: smoke_all(config, dry_run=args.dry_run),
        "post-deploy-check": lambda: (verify(config, dry_run=args.dry_run), smoke_all(config, dry_run=args.dry_run)),
    }
    actions[args.action]()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (DeployError, subprocess.CalledProcessError) as exc:
        print(f"[runbook-deploy] error: {exc}", file=sys.stderr)
        raise SystemExit(1)
