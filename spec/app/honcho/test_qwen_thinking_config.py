"""Honcho local inference policy, without pinning upstream generation defaults."""

import json
from pathlib import Path

import yaml


APP = Path(__file__).resolve().parents[3] / "data/kubernetes/app/honcho.yaml"


def test_local_inference_policy():
    app = yaml.safe_load(APP.read_text())
    env = {row["name"]: row.get("value") for row in app[".honcho_env"]}
    assert app["honcho_llm_max_concurrent"] == "1"
    assert env["ORGANIZER_MODEL_ENABLED"] == "false"
    assert env["LLM_REJECT_PARTIAL_MEMORY"] == "true"
    assert env["EMBEDDING_MODEL_CONFIG__MODEL"] == "bge-m3"
    assert env["EMBEDDING_VECTOR_DIMENSIONS"] == "1024"
    hot = ["DERIVER", "SUMMARY"] + [
        f"DIALECTIC_LEVELS__{level}_" for level in ("minimal", "low", "medium", "high", "max")
    ]
    for path in hot + ["DREAM_DEDUCTION", "DREAM_INDUCTION"]:
        prefix = path + "_MODEL_CONFIG__"
        assert env[prefix + "MODEL"] == "Qwen4-35B-A3B"
        assert env[prefix + "OVERRIDES__BASE_URL"] == "%{lookup('honcho_llm_base_url')}"
        params = prefix + "OVERRIDES__PROVIDER_PARAMS"
        if path in hot:
            body = json.loads(env[params])["extra_body"]
            assert body["chat_template_kwargs"]["enable_thinking"] is False
        else:
            assert params not in env
            assert env[path + "_MAX_TOOL_ITERATIONS"] == "2"
    assert env["DERIVER_REPRESENTATION_BATCH_MAX_AGE_SECONDS"] == "3600"
    assert env["DERIVER_FLUSH_ENABLED"] == "false"
    assert "representation-subthreshold-expiry" not in app["resources"]


if __name__ == "__main__":
    test_local_inference_policy()
