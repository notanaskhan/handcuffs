"""The `models` table of a profile (F108): per job, null (routing.toml decides) or a ModelRef naming a
provider, a model and at most one key NAME (`key_env` or `key_keychain`). There is no host field: a profile
can never send prompts or keys somewhere new.

- planner / decisions: `provider` from `core.redact.KEY_PROVIDERS` (the routing providers, tested equal);
  `model` by telemetry.timing's model rule, plus no `..`, no leading or trailing `/` and no `:` before a
  `/` (no path or host:port/path shapes); for gemini one URL path segment, as providers.gemini.model_ok;
  `key_env` = `HC_<PROVIDER>_` + `[A-Z0-9_]{1,32}` (routing.toml's per-provider rule);
  `key_keychain` = `[a-z0-9][a-z0-9.-]{0,63}`, the name of a Keychain item (F107).
- stt: exactly `{"provider": "on_device"}`.

Secrets in any of these strings are checked by `agents.secrets` once the profile has parsed.
"""

from typing import Any

from hc.agents import errors as e
from hc.agents import limits as lim
from hc.agents.profile import ModelRef, Models
from hc.core.redact import KEY_PROVIDERS

JOBS = ("planner", "decisions", "stt")
REF_FIELDS = frozenset({"provider", "model", "key_env", "key_keychain"})


def parse_models(value: object) -> Models:
    if type(value) is not dict:
        raise e.fail("models", e.TYPE)
    if not set(value) <= set(JOBS):
        raise e.fail("models", e.UNKNOWN)
    return Models(
        planner=_ref(value.get("planner"), "models.planner"),
        decisions=_ref(value.get("decisions"), "models.decisions"),
        stt=_stt(value.get("stt")),
    )


def _string(ref: dict[str, Any], key: str, path: str) -> str | None:
    if key not in ref:
        return None
    value = ref[key]
    if type(value) is not str:
        raise e.fail(f"{path}.{key}", e.TYPE)
    return value


def _ref(value: object, path: str) -> ModelRef | None:
    if value is None:
        return None
    if type(value) is not dict:
        raise e.fail(path, e.TYPE)
    if not set(value) <= REF_FIELDS:
        raise e.fail(path, e.UNKNOWN)
    provider, model = _string(value, "provider", path), _string(value, "model", path)
    if provider is None:
        raise e.fail(f"{path}.provider", e.MISSING)
    if provider not in KEY_PROVIDERS:
        raise e.fail(f"{path}.provider", e.FORMAT)
    if model is None:
        raise e.fail(f"{path}.model", e.MISSING)
    if (
        not lim.MODEL.fullmatch(model)
        or "//" in model
        or lim.MODEL_KEY_LIKE.search(model)
        or lim.MODEL_PATH_LIKE.search(model)
        or (provider == "gemini" and (not lim.GEMINI_MODEL.fullmatch(model) or model in (".", "..")))
    ):
        raise e.fail(f"{path}.model", e.FORMAT)
    key_env = _string(value, "key_env", path)
    if key_env is not None:
        prefix = f"HC_{provider.upper()}_"
        if not key_env.startswith(prefix) or not lim.KEY_ENV_TAIL.fullmatch(key_env[len(prefix) :]):
            raise e.fail(f"{path}.key_env", e.FORMAT)
    keychain = _string(value, "key_keychain", path)
    if keychain is not None and not lim.KEYCHAIN.fullmatch(keychain):
        raise e.fail(f"{path}.key_keychain", e.FORMAT)
    if key_env is not None and keychain is not None:
        raise e.fail(path, e.BOTH_KEYS)
    return ModelRef(provider=provider, model=model, key_env=key_env, key_keychain=keychain)


def _stt(value: object) -> ModelRef | None:
    path = "models.stt"
    if value is None:
        return None
    if type(value) is not dict:
        raise e.fail(path, e.TYPE)
    if not set(value) <= {"provider"}:
        raise e.fail(path, e.UNKNOWN)
    provider = _string(value, "provider", path)
    if provider is None:
        raise e.fail(f"{path}.provider", e.MISSING)
    if provider != lim.ON_DEVICE:
        raise e.fail(f"{path}.provider", e.FORMAT)
    return ModelRef(provider=provider)


def models_to_dict(models: Models) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for job in JOBS:
        ref: ModelRef | None = getattr(models, job)
        out[job] = None if ref is None else {
            k: v for k, v in (("provider", ref.provider), ("model", ref.model), ("key_env", ref.key_env),
                              ("key_keychain", ref.key_keychain)) if v is not None
        }  # fmt: skip
    return out
