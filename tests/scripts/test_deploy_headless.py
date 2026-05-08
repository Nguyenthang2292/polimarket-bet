from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEPLOY_SCRIPT = ROOT / "src" / "live_trading" / "docs" / "runbook" / "scripts" / "deploy_headless.sh"
PHASE_TODO = ROOT / "docs" / "2026-04-28-headless-browser-web-client-implementation-todo.md"


def test_deploy_headless_mounts_cookie_and_profile_dirs() -> None:
    text = DEPLOY_SCRIPT.read_text(encoding="utf-8")

    assert 'HOST_COOKIES_DIR="${HEADLESS_COOKIES_DIR:-$APP_DIR/.cookies}"' in text
    assert 'HOST_BROWSER_PROFILES_DIR="${HEADLESS_BROWSER_PROFILES_DIR:-$APP_DIR/browser-profiles}"' in text
    assert 'HOST_CONTROL_CONFIG="${HEADLESS_CONTROL_CONFIG:-$APP_DIR/control_config.yaml}"' in text
    assert '--mount "type=bind,source=$HOST_COOKIES_DIR,target=$CONTAINER_COOKIES_DIR"' in text
    assert '--mount "type=bind,source=$HOST_BROWSER_PROFILES_DIR/grok,target=$GROK_PROFILE_DIR"' in text
    assert '--mount "type=bind,source=$HOST_BROWSER_PROFILES_DIR/gemini,target=$GEMINI_PROFILE_DIR"' in text
    assert '--mount "type=bind,source=$HOST_SRC_DIR,target=$CONTAINER_SRC_DIR,readonly"' in text
    assert '--mount "type=bind,source=$HOST_CONTROL_CONFIG,target=$CONTAINER_CONTROL_CONFIG,readonly"' in text
    assert '--env "GROK_PROFILE_DIR=$GROK_PROFILE_DIR"' in text
    assert '--env "GEMINI_PROFILE_DIR=$GEMINI_PROFILE_DIR"' in text


def test_deploy_headless_reuses_run_function_for_rollback() -> None:
    text = DEPLOY_SCRIPT.read_text(encoding="utf-8")

    assert "docker_run_headless()" in text
    assert 'docker_run_headless "$IMAGE_TAG" /tmp/headless-container-id.txt' in text
    assert 'docker_run_headless "$previous_image_id" /dev/null' in text


def test_phase10_arm64_build_verification_remains_unchecked_without_evidence() -> None:
    text = PHASE_TODO.read_text(encoding="utf-8")

    assert "- [ ] Verify image van build duoc tren `linux/arm64`" in text
    assert "local Docker daemon unavailable" in text
