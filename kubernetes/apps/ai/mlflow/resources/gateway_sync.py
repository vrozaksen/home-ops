"""Idempotently mirror the LiteLLM virtual key into MLflow AI Gateway.

Creates (or refreshes) the LLM connection "litellm" and one endpoint per LiteLLM
model alias, so judges and scorers can use endpoints:/<alias>. Never prints the key.
"""

import os
import sys

import requests

MLFLOW = os.environ["MLFLOW_URL"].rstrip("/") + "/api/3.0/mlflow/gateway"
API_BASE = os.environ["LITELLM_API_BASE"]
API_KEY = os.environ["LITELLM_API_KEY"]
MODELS = os.environ["LITELLM_MODELS"].split(",")
SECRET_NAME = "litellm"
PROVIDER = "openai"


def call(method, path, **kwargs):
    resp = requests.request(method, f"{MLFLOW}/{path}", timeout=30, **kwargs)
    if not resp.ok:
        # Body may echo request fields, never the key value itself.
        sys.exit(f"{method} {path}: HTTP {resp.status_code} {resp.text[:300]}")
    return resp.json()


def main():
    auth_config = {"api_base": API_BASE}
    secrets = call("GET", "secrets/list").get("secrets", [])
    secret = next((s for s in secrets if s.get("secret_name") == SECRET_NAME), None)
    if secret is None:
        secret = call(
            "POST",
            "secrets/create",
            json={
                "secret_name": SECRET_NAME,
                "secret_value": {"api_key": API_KEY},
                "provider": PROVIDER,
                "auth_config": auth_config,
                "created_by": "gateway-sync",
            },
        )["secret"]
        print(f"connection {SECRET_NAME}: created")
    else:
        # Re-sent every run so a rotated LiteLLM key propagates.
        call(
            "POST",
            "secrets/update",
            json={
                "secret_id": secret["secret_id"],
                "secret_value": {"api_key": API_KEY},
                "auth_config": auth_config,
                "updated_by": "gateway-sync",
            },
        )
        print(f"connection {SECRET_NAME}: refreshed")

    defs = call("GET", "model-definitions/list").get("model_definitions", [])
    defs_by_name = {d["name"]: d for d in defs}
    endpoints = {e["name"] for e in call("GET", "endpoints/list").get("endpoints", [])}

    for model in MODELS:
        def_name = f"litellm-{model}"
        model_def = defs_by_name.get(def_name)
        if model_def is None:
            model_def = call(
                "POST",
                "model-definitions/create",
                json={
                    "name": def_name,
                    "secret_id": secret["secret_id"],
                    "provider": PROVIDER,
                    "model_name": model,
                    "created_by": "gateway-sync",
                },
            )["model_definition"]
            print(f"model definition {def_name}: created")
        if model not in endpoints:
            call(
                "POST",
                "endpoints/create",
                json={
                    "name": model,
                    "model_configs": [
                        {
                            "model_definition_id": model_def["model_definition_id"],
                            "linkage_type": "PRIMARY",
                            "weight": 1.0,
                        }
                    ],
                    "usage_tracking": True,
                    "created_by": "gateway-sync",
                },
            )
            print(f"endpoint {model}: created")


if __name__ == "__main__":
    main()
