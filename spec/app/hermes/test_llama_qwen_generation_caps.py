#!/usr/bin/env python3
"""Static checks for local Qwen runaway-generation caps."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
LLAMA_APP = REPO_ROOT / "data/kubernetes/app/llm.yaml"
LLAMA_SERVICE = REPO_ROOT / "data/kubernetes/service/llm.yaml"
OWL_DATA = REPO_ROOT / "data/host/owl.yaml"
HERMES_LIB = REPO_ROOT / "manifests/lib/hermes.pp"
HERMES_CONFIG = REPO_ROOT / "manifests/app/hermes/config.pp"

EXPECTED_BERYL_MODEL_MAX_TOKENS = 4096
EXPECTED_REASONING_BUDGET = "2048"


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_llama_qwen_server_args_include_bounded_reasoning_budget() -> None:
    app_text = LLAMA_APP.read_text(encoding="utf-8")
    service_config = load_yaml(LLAMA_SERVICE)

    assert service_config["reasoning_budget"] == EXPECTED_REASONING_BUDGET
    assert int(service_config["reasoning_budget"]) < 10537
    assert "--reasoning-budget" in app_text
    assert '"%{lookup(\'reasoning_budget\')}"' in app_text


def test_gufo_uses_split_q8_with_native_mtp_and_vision() -> None:
    service = load_yaml(LLAMA_SERVICE)
    pod = load_yaml(LLAMA_APP)["resources"]["deployment"]["spec"]["template"]["spec"]
    server = pod["containers"][0]
    fetch = pod["initContainers"][0]["command"][-1]
    args = server["args"]
    assert server["command"] == ["gufo", "serve", "llm"]
    repository, digest = service["image"].split("@sha256:")
    assert repository == "registry.gitlab.joyfullee.me/nest/tools/gufo"
    assert len(digest) == 64 and set(digest) <= set("0123456789abcdef")
    assert service["model_repo"] == "unsloth/Qwen4-35B-A3B-GGUF"
    for i, key in enumerate(("model", "second"), 1):
        assert service[key + "_file"] == f"UD-Q8_K_XL/Qwen4-35B-A3B-UD-Q8_K_XL-{i:05d}-of-00002.gguf"
    assert service["mmproj_file"] == "mmproj-BF16.gguf"
    for key in ("model", "second", "mmproj"):
        assert len(service[key + "_sha256"]) == 64
        assert f"lookup('{key}_sha256')" in fetch
    assert args[args.index("--speculative") + 1] == "mtp"
    assert args[args.index("--mmproj") + 1] == "/cache/%{lookup('mmproj_file')}"
    assert "--sessions" in args and service["parallel_requests"] == "2"
    assert "--context" in args and service["ctx_size"] == "262144"
    assert [args[i + 1] for i, arg in enumerate(args) if arg == "--served-model-name"] == ["Qwen4-35B-A3B"]


def test_beryl_local_qwen_model_has_output_cap() -> None:
    host_config = load_yaml(OWL_DATA)
    beryl = host_config["nest::app::hermes::instances"]["beryl"]

    assert beryl["model_provider"] == "custom:llm"
    assert beryl["model_name"] == "Qwen4-35B-A3B"
    assert beryl["model_max_tokens"] == EXPECTED_BERYL_MODEL_MAX_TOKENS


def test_puppet_renders_model_max_tokens_into_managed_config() -> None:
    lib_text = HERMES_LIB.read_text(encoding="utf-8")
    config_text = HERMES_CONFIG.read_text(encoding="utf-8")

    assert "Optional[Integer[1]] $model_max_tokens" in lib_text
    assert "'max_tokens' => $model_max_tokens" in lib_text
    assert "} + $model_api_mode_config + $model_max_tokens_config" in lib_text
    assert "$instance_model_max_tokens  = $config['model_max_tokens']" in config_text
    assert "model_max_tokens           => $instance_model_max_tokens" in config_text


if __name__ == "__main__":
    test_llama_qwen_server_args_include_bounded_reasoning_budget()
    test_gufo_uses_split_q8_with_native_mtp_and_vision()
    test_beryl_local_qwen_model_has_output_cap()
    test_puppet_renders_model_max_tokens_into_managed_config()
