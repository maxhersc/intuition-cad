"""provider_store.py — the model providers a person has added, and their keys.

PROVIDERS.md, stage 3. The Mac app's Settings > Models is a list of providers,
each with a place for its key, and a way to add another; the picker in the
message box then offers the models of every provider that is ready. This module
is what is behind both: the list, the keys, the choice, and the one network
call (a provider's own list of models). No model is asked anything here and no
CAD is involved, like `providers.py`, which owns the `Provider` object this
module builds.

TWO KINDS OF PROVIDER, AND ONLY TWO. `anthropic` is Claude through the native
SDK (its models are `providers.ANTHROPIC_MODELS`, not stored here). `openai` is
anything that speaks the OpenAI chat-completions API at a base URL: OpenAI,
Ollama, LM Studio, OpenRouter, Gemini's compatibility endpoint, a company's own
gateway. "Add a provider" is therefore a name, a base URL and a key, never code
(PROVIDERS.md, "One generic OpenAI-compatible provider").

WHERE THINGS ARE KEPT. `providers.json` and `provider-keys.json` live in
Intuition CAD's support folder (`~/Library/Application Support/Athena`), the person's
and not a project's: a provider is added once, not per folder.
`AI_CAD_PROVIDERS_FILE` moves the first (the tests do), and the keys file sits
beside it. The keys file is written with mode 0600, atomically, and a key is
NEVER sent back to the app, written to a log or put in a ledger row: the app is
told only whether one is `set`, comes from the environment (`env`), is `none`,
or is `not_needed`. It is a file and not the Keychain (a later step); that is
said in the Settings pane, not hidden.

A KEY MOVES TO THE ENVIRONMENT, NOT INTO THE CALL PATH. `apply_keys` puts each
stored key in the variable the provider reads (`Provider.key_env`), so
`llm._get_client` and `anthropic_client.build_client` are unchanged. A stored key
wins over one already in the environment; with none stored, a key in `.env`
still works as it always did (`key_state` says `env`).

WHAT A MODEL LIST IS. A provider's models are the ids it reports at
`GET <base_url>/models` (every host named above answers it), kept in
`providers.json`, refreshed on request, and extendable by typing an id when a
host does not list one. NO MODEL ID IS WRITTEN HERE except Anthropic's, which
come from the one table that already names them: an id remembered from training
is a guess about a service that changes, and a wrong one is a 404 in the middle
of a run.

TWO LISTS, AND THE PERSON CHOOSES BETWEEN THEM. A host reports everything it
serves: a Gemini key lists a hundred ids, embedding, image, speech and video
models among them. `available` is that list reduced to what can drive Intuition CAD's
tool loop (`compatible`: what the host says about a model where it says
anything, else its id), and `models` is the ones the person ticked in Settings.
Only `models` reach the message box's menu. A provider with nothing ticked is
not ready, so adding one never fills the menu on its own. `compatible` is a
filter by what a model is FOR, not a statement that it is good at this.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import providers

ANTHROPIC_ID = "anthropic"

#: Moves the providers file (and the keys file beside it): the tests, and a
#: person who keeps Intuition CAD's settings somewhere else.
FILE_ENV = "AI_CAD_PROVIDERS_FILE"

#: Bounds, so a hostile or mistyped file cannot make the app draw a thousand rows.
MAX_PROVIDERS = 24
MAX_MODELS = 400
MAX_NAME = 40

#: Placeholders `.env.example` ships; a key equal to one is not a key.
PLACEHOLDER_KEYS = {"", "nvapi-your-key-here", "sk-ant-your-key-here"}

#: The providers a new install lists. Anthropic cannot be removed; any other can,
#: and one that is removed can be added again by hand. The base URLs are the
#: hosts' documented OpenAI-compatible endpoints (PROVIDERS.md: each needs a live
#: request before it is trusted).
PRESETS: list[dict] = [
    {"id": ANTHROPIC_ID, "name": "Anthropic", "kind": "anthropic", "base_url": "",
     "key_env": ["ANTHROPIC_API_KEY"], "needs_key": True, "builtin": True, "models": [],
     "available": []},
    {"id": "openai", "name": "OpenAI", "kind": "openai",
     "base_url": "https://api.openai.com/v1",
     "key_env": ["AI_CAD_KEY_OPENAI", "OPENAI_API_KEY"], "needs_key": True,
     "builtin": False, "models": [], "available": []},
    {"id": "ollama", "name": "Ollama", "kind": "openai",
     "base_url": "http://localhost:11434/v1",
     "key_env": ["AI_CAD_KEY_OLLAMA"], "needs_key": False, "builtin": False, "models": [], "available": []},
    {"id": "openrouter", "name": "OpenRouter", "kind": "openai",
     "base_url": "https://openrouter.ai/api/v1",
     "key_env": ["AI_CAD_KEY_OPENROUTER", "OPENROUTER_API_KEY"], "needs_key": True,
     "builtin": False, "models": [], "available": []},
    {"id": "gemini", "name": "Google Gemini", "kind": "openai",
     "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
     "key_env": ["AI_CAD_KEY_GEMINI", "GEMINI_API_KEY"], "needs_key": True,
     "builtin": False, "models": [], "available": []},
]


class ProviderError(ValueError):
    """A refusal with a sentence a person can read: shown as-is by the app."""


# ─── where the files are ────────────────────────────────────────────────────

def support_dir() -> Path:
    import sys
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Athena"
    return Path.home() / ".local" / "share" / "Athena"


def providers_path() -> Path:
    raw = (os.environ.get(FILE_ENV) or "").strip()
    return Path(raw).expanduser() if raw else support_dir() / "providers.json"


def keys_path() -> Path:
    return providers_path().with_name("provider-keys.json")


def _write_json(path: Path, data: dict, mode: int = 0o644) -> None:
    """Atomically: a half-written file must never be what the next launch reads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# ─── the list ───────────────────────────────────────────────────────────────

def _clean_entry(raw: object) -> dict | None:
    """One entry as read from disk, or None. A whitelist: nothing unknown survives."""
    if not isinstance(raw, dict):
        return None
    pid = str(raw.get("id") or "").strip().lower()
    name = " ".join(str(raw.get("name") or "").split())[:MAX_NAME]
    kind = raw.get("kind")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", pid) or not name or kind not in ("anthropic", "openai"):
        return None
    base = str(raw.get("base_url") or "").strip()
    if kind == "openai" and not _valid_url(base):
        return None
    envs = [e for e in (raw.get("key_env") or []) if isinstance(e, str) and re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}", e)]
    models = _unique(m for m in raw.get("models") or [] if isinstance(m, str))
    if isinstance(raw.get("available"), list):
        available = _unique(m for m in raw["available"] if isinstance(m, str))
    elif kind == "openai":
        # Saved before the person chose: every id the host listed was in `models`.
        # Offer the ones that fit and tick none; the choice is theirs to make.
        available, models = _unique(m for m in models if _chat_id(m)), []
    else:
        available = []
    return {"id": pid, "name": name, "kind": kind, "base_url": base.rstrip("/") if kind == "openai" else "",
            "key_env": envs, "needs_key": bool(raw.get("needs_key", kind == "anthropic" or bool(envs))),
            "builtin": pid == ANTHROPIC_ID, "models": models, "available": available}


def _valid_url(url: str) -> bool:
    m = re.fullmatch(r"https?://([^/\s:@]+)(:\d{1,5})?(/\S*)?", url)
    return bool(m)


def defaults() -> dict:
    return {"providers": [dict(p, key_env=list(p["key_env"]), models=list(p["models"]),
                                          available=list(p["available"])) for p in PRESETS],
            "active": {"provider": ANTHROPIC_ID, "model": ""}}


def load() -> dict:
    """The saved state, repaired: Anthropic always present and first, ids unique,
    a bad entry dropped, a bad choice reset. Never raises."""
    data = _read_json(providers_path())
    if not data:
        return defaults()
    entries, seen = [], set()
    for raw in data.get("providers") or []:
        entry = _clean_entry(raw)
        if entry and entry["id"] not in seen:
            entries.append(entry)
            seen.add(entry["id"])
    if ANTHROPIC_ID not in seen:
        entries.insert(0, defaults()["providers"][0])
    else:
        entries.sort(key=lambda e: e["id"] != ANTHROPIC_ID)       # Anthropic first, the rest as saved
    entries = entries[:MAX_PROVIDERS]
    active = data.get("active") if isinstance(data.get("active"), dict) else {}
    state = {"providers": entries,
             "active": {"provider": str(active.get("provider") or ANTHROPIC_ID),
                        "model": str(active.get("model") or "")}}
    if state["active"]["provider"] not in {e["id"] for e in entries}:
        state["active"] = {"provider": ANTHROPIC_ID, "model": ""}
    return state


def save(state: dict) -> None:
    _write_json(providers_path(), state)


def entry(state: dict, pid: str) -> dict:
    for e in state["providers"]:
        if e["id"] == pid:
            return e
    raise ProviderError(f"There is no provider called {pid!r}.")


def _slug(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "provider"
    if base == ANTHROPIC_ID:
        base = "anthropic-2"
    pid, n = base, 2
    while pid in taken:
        pid, n = f"{base}-{n}", n + 1
    return pid


def add_provider(state: dict, name: str, base_url: str, models: list[str] | None = None,
                 needs_key: bool = True) -> dict:
    """A new OpenAI-compatible provider. Returns its entry; raises `ProviderError`."""
    name = " ".join((name or "").split())
    if not name:
        raise ProviderError("Give the provider a name.")
    if len(name) > MAX_NAME:
        raise ProviderError(f"Keep the name under {MAX_NAME} characters.")
    url = (base_url or "").strip().rstrip("/")
    if not _valid_url(url):
        raise ProviderError("The address must start with http:// or https://, like https://api.example.com/v1.")
    if len(state["providers"]) >= MAX_PROVIDERS:
        raise ProviderError("That is as many providers as the list holds. Remove one first.")
    if any(e["name"].lower() == name.lower() for e in state["providers"]):
        raise ProviderError(f"There is already a provider called {name}.")
    pid = _slug(name, {e["id"] for e in state["providers"]})
    new = {"id": pid, "name": name, "kind": "openai", "base_url": url,
           "key_env": [f"AI_CAD_KEY_{pid.upper().replace('-', '_')}"],
           "needs_key": bool(needs_key), "builtin": False,
           "models": _unique(models or []), "available": []}
    state["providers"].append(new)
    return new


def remove_provider(state: dict, pid: str) -> None:
    if pid == ANTHROPIC_ID:
        raise ProviderError("Anthropic stays in the list: it is how Intuition CAD was built and measured.")
    target = entry(state, pid)
    state["providers"] = [e for e in state["providers"] if e["id"] != pid]
    clear_key(target)
    if state["active"]["provider"] == pid:
        state["active"] = {"provider": ANTHROPIC_ID, "model": ""}


def update_provider(state: dict, pid: str, name: str | None = None, base_url: str | None = None) -> dict:
    target = entry(state, pid)
    if target["kind"] != "openai":
        raise ProviderError("Anthropic's name and address are fixed.")
    if name is not None:
        name = " ".join(name.split())
        if not name or len(name) > MAX_NAME:
            raise ProviderError("Give the provider a name of up to 40 characters.")
        target["name"] = name
    if base_url is not None:
        url = base_url.strip().rstrip("/")
        if not _valid_url(url):
            raise ProviderError("The address must start with http:// or https://.")
        target["base_url"] = url
    return target


def _unique(models) -> list[str]:
    """Trimmed, non-empty, each once, in order, bounded. Any iterable of strings."""
    clean: list[str] = []
    for m in models:
        m = str(m).strip()[:200]
        if m and m not in clean:
            clean.append(m)
    return clean[:MAX_MODELS]


def set_models(state: dict, pid: str, models: list[str]) -> list[str]:
    """The models the person chose: what the message box's menu offers."""
    target = entry(state, pid)
    if target["kind"] != "openai":
        raise ProviderError("Anthropic's models are fixed.")
    target["models"] = _unique(models)
    return target["models"]


def set_available(state: dict, pid: str, ids: list[str]) -> list[str]:
    """What the host offers that fits (`fetch_models`). The choice is left as it
    was, except that a chosen model the host used to list and no longer does is
    dropped; one the person typed (never listed) stays."""
    target = entry(state, pid)
    if target["kind"] != "openai":
        raise ProviderError("Anthropic's models are fixed.")
    old, new = set(target["available"]), _unique(ids)
    target["models"] = [m for m in target["models"] if m in new or m not in old]
    target["available"] = new
    return new


# ─── keys ───────────────────────────────────────────────────────────────────

def _env_name(e: dict) -> str | None:
    return e["key_env"][0] if e["key_env"] else None


def _stored_keys() -> dict:
    return {k: v for k, v in _read_json(keys_path()).items() if isinstance(k, str) and isinstance(v, str)}


def set_key(e: dict, key: str) -> None:
    key = (key or "").strip()
    if not key or any(c.isspace() for c in key):
        raise ProviderError("That does not look like a key: it is empty or has a space in it.")
    if not _env_name(e):
        raise ProviderError(f"{e['name']} does not use a key.")
    keys = _stored_keys()
    keys[e["id"]] = key
    _write_json(keys_path(), keys, mode=0o600)
    os.environ[_env_name(e)] = key


def clear_key(e: dict) -> None:
    keys = _stored_keys()
    if e["id"] in keys:
        del keys[e["id"]]
        _write_json(keys_path(), keys, mode=0o600)
    name = _env_name(e)
    if name and name.startswith("AI_CAD_KEY_"):
        os.environ.pop(name, None)


def apply_keys(state: dict) -> None:
    """Put each stored key in the variable its provider reads. Called at launch
    and after a key is saved; a stored key wins over one already in the
    environment, so what the person typed here is what is used."""
    keys = _stored_keys()
    for e in state["providers"]:
        name = _env_name(e)
        if name and keys.get(e["id"]):
            os.environ[name] = keys[e["id"]]


def key_state(e: dict) -> str:
    """`set` (stored here), `env` (in the environment or `.env`), `none` (needed
    and missing) or `not_needed`. Never the key."""
    if e["key_env"]:
        if _stored_keys().get(e["id"]):
            return "set"
        if any((os.environ.get(n) or "").strip() not in PLACEHOLDER_KEYS for n in e["key_env"]):
            return "env"
    return "none" if e["needs_key"] else "not_needed"


def key_value(e: dict) -> str | None:
    for n in e["key_env"]:
        v = (os.environ.get(n) or "").strip()
        if v and v not in PLACEHOLDER_KEYS:
            return v
    return None


# ─── models ─────────────────────────────────────────────────────────────────

def models_of(e: dict) -> list[dict]:
    """What the picker offers for *e*: `{"id", "effort"?}` per model."""
    if e["kind"] == "anthropic":
        return [{"id": providers.ANTHROPIC_MODELS.agent(x), "effort": x} for x in providers.EFFORTS]
    return [{"id": m} for m in e["models"]]


def ready(e: dict) -> bool:
    """Whether a run could use *e* now: a key where one is needed, and a model."""
    return key_state(e) != "none" and bool(models_of(e))


def describe(state: dict) -> list[dict]:
    """The list as the app draws it. No key, ever."""
    return [{"id": e["id"], "name": e["name"], "kind": e["kind"], "base_url": e["base_url"],
             "builtin": e["builtin"], "needs_key": e["needs_key"], "key": key_state(e),
             "ready": ready(e), "models": models_of(e),
             "available": [] if e["kind"] == "anthropic" else list(e["available"])}
            for e in state["providers"]]


#: Words in an id that mean a model is not a chat model: it embeds, draws,
#: speaks, listens, moderates, ranks or streams live audio. An id is all most
#: hosts give (OpenAI, Ollama and Gemini's compatibility endpoint list nothing
#: else), so this is a guess from the name, said so in the pane.
_NOT_CHAT = re.compile(
    r"embed|whisper|tts|speech|transcri|audio|realtime|(?:^|[-_/.])live|dall-?e|imagen|image|veo|sora|video|"
    r"moderat|rerank|aqa|guard|vision-preview|robotics|computer-use", re.I)


def _chat_id(mid: str) -> bool:
    return not _NOT_CHAT.search(mid)


def compatible(row) -> bool:
    """Whether a listed model can take part in Intuition CAD's tool loop: text in and
    out, through chat completions. Reads what the host says about it where it
    says anything (OpenRouter's modalities and supported parameters, Gemini's
    generation methods) and otherwise judges by the id (`_NOT_CHAT`)."""
    mid = row.get("id") if isinstance(row, dict) else row
    if not isinstance(mid, str) or not mid.strip():
        return False
    if not isinstance(row, dict):
        return _chat_id(mid)
    methods = row.get("supportedGenerationMethods")
    if isinstance(methods, list) and "generateContent" not in methods:
        return False
    arch = row.get("architecture")
    if isinstance(arch, dict):
        out = arch.get("output_modalities")
        if isinstance(out, list) and out and set(out) != {"text"}:
            return False
    params = row.get("supported_parameters")
    if isinstance(params, list) and "tools" not in params:
        return False                                 # the one agent is all tool calls
    return _chat_id(mid)


def fetch_models(e: dict, opener=None, timeout: float = 15.0) -> list[str]:
    """The model ids *e* reports at `GET <base_url>/models` that can chat (`compatible`). Raises `ProviderError`
    with a sentence for every way it can go wrong. *opener* is a stand-in for
    `urllib.request.urlopen` (the tests)."""
    if e["kind"] != "openai":
        raise ProviderError("Anthropic's models are fixed.")
    headers = {"Accept": "application/json", "User-Agent": "Intuition CAD"}
    key = key_value(e)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    elif e["needs_key"]:
        raise ProviderError(f"Add {e['name']}'s key first.")
    request = urllib.request.Request(e["base_url"] + "/models", headers=headers)
    try:
        if opener is None:
            import research
            with urllib.request.urlopen(request, timeout=timeout, context=research.tls_context()) as response:
                body = response.read(2_000_000)
        else:
            body = opener(request, timeout)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ProviderError(f"{e['name']} rejected the key (HTTP {exc.code}).") from exc
        if exc.code == 404:
            raise ProviderError(f"{e['name']} has no model list at that address (HTTP 404). Type a model name instead.") from exc
        raise ProviderError(f"{e['name']} answered HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ProviderError(f"Could not reach {e['name']} at {e['base_url']}: {reason}") from exc
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise ProviderError(f"{e['name']} answered, but not with a model list.") from exc
    rows = data.get("data") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ProviderError(f"{e['name']} answered, but not with a model list.")
    ids: list[str] = []
    for row in rows:
        mid = row.get("id") if isinstance(row, dict) else row
        if not isinstance(mid, str) or not mid.strip() or not compatible(row):
            continue
        mid = mid.strip()
        if mid.startswith("models/"):                 # Gemini names them this way; its chat API does not
            mid = mid[len("models/"):]
        if mid not in ids:
            ids.append(mid)
    if not ids:
        raise ProviderError(f"{e['name']} listed no models that can chat.")
    return sorted(ids)[:MAX_MODELS]


# ─── choosing ───────────────────────────────────────────────────────────────

def select(state: dict, pid: str, model: str) -> dict:
    """Make *model* of provider *pid* the one runs use. Returns the entry.

    A provider other than Claude that needs a key and has none, or an Anthropic
    id that is not a level of the table, is refused with a sentence. A typed id a host did not
    list is accepted and remembered: hosts do not always list what they serve."""
    target = entry(state, pid)
    model = (model or "").strip()
    # Claude's level can be chosen before its key is added (the first-launch
    # screen and the model menu both come before it); another provider's cannot,
    # because it would be a menu entry that fails at the first call.
    if target["kind"] != "anthropic" and key_state(target) == "none":
        raise ProviderError(f"Add {target['name']}'s key first.")
    if target["kind"] == "anthropic":
        ids = [m["id"] for m in models_of(target)]
        if model not in ids:
            raise ProviderError(f"{model or 'That'} is not one of Claude's models here.")
    else:
        if not model:
            raise ProviderError(f"Choose one of {target['name']}'s models.")
        if model not in target["models"]:
            target["models"].append(model)
    state["active"] = {"provider": pid, "model": model}
    return target


def build_provider(e: dict, model: str, env=None) -> providers.Provider:
    """The `providers.Provider` for *model* of *e*: Claude's own builder with the
    level picked from *model*, or the generic OpenAI-compatible one."""
    if e["kind"] == "anthropic":
        env = dict(os.environ if env is None else env)
        for level in providers.EFFORTS:
            if providers.ANTHROPIC_MODELS.agent(level) == model:
                env[providers.EFFORT_ENV] = level
        keep = ("AI_CAD_EFFORT", "AI_CAD_MODEL", "AI_CAD_RESEARCH_MODEL", "AI_CAD_VISION_MODEL",
                "AI_CAD_MODEL_RETRIES", "AI_CAD_MODEL_TIMEOUT", "AI_CAD_GATEWAY_RETRY_WAITS")
        return providers.anthropic_provider({k: env.get(k) or "" for k in keep})
    # A host that needs no key and has none given sends none; a key that is
    # there is sent whether or not the host asked for one.
    key_env = tuple(e["key_env"]) if (e["needs_key"] or key_value(e)) else ()
    return providers.openai_compatible_provider(e["id"], e["name"], e["base_url"], model, key_env)
