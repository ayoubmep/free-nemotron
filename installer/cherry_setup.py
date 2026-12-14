"""cherry-architect setup helper (Python standard library only).

Called by install.ps1. Every command can be run on its own:

    python cherry_setup.py skills      [--data DIR] [--home DIR] [--dry-run]
    python cherry_setup.py links       [--omnibridge EXE] [--dry-run]      (key from NVIDIA_API_KEY)
    python cherry_setup.py direct      [--data DIR] [--omnibridge EXE] [--fresh] [--dry-run]
    python cherry_setup.py wait-ready  [--data DIR] [--timeout S]     (after Cherry's first start)
    python cherry_setup.py open-chat   [--data DIR] [--dry-run]       (opens the Architect chat)
    python cherry_setup.py verify      [--data DIR]
    python cherry_setup.py check-key                                       (key from NVIDIA_API_KEY)
    python cherry_setup.py export-preset [--out FILE]
    python cherry_setup.py remove-skills [--data DIR] [--dry-run]

The NVIDIA key is only ever read from the NVIDIA_API_KEY environment variable
(or the user's saved environment in the registry). It is never taken on the
command line, never printed and never written anywhere except Cherry Studio's
own provider settings (`links` or `direct`).
"""
import argparse
import base64
import datetime
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS_SRC = os.path.join(REPO, "skills")
PROMPT_FILE = os.path.join(REPO, "presets", "architect-prompt.md")
PRESET_FILE = os.path.join(REPO, "presets", "architect-assistant.json")

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
PROVIDER_ID = "nvidia"
BUILDER_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
# (model id at NVIDIA, preset id in Cherry Studio's model registry)
CHERRY_MODELS = [
    (BUILDER_MODEL, "nemotron-3-ultra-550b-a55b"),
    ("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning", "nemotron-3-nano-omni-30b-a3b"),
]
ASSISTANT_NAME = "Architect"
ASSISTANT_EMOJI = "\U0001F4D0"  # triangular ruler
ASSISTANT_DESCRIPTION = ("Builds in Revit and Blender through OmniBridge, uses the CAD skills, "
                         "checks its work with vision-check and reports real counts only.")
MCP_NAME = "omnibridge"
MCP_DESCRIPTION = "OmniBridge: run scripts in Revit, Blender, AutoCAD, Archicad and other CAD apps."
KEY_LABEL = "cherry-architect"

ASSISTANT_SETTINGS = {
    "temperature": 0.4, "enableTemperature": False, "topP": 1, "enableTopP": False,
    "maxTokens": 4096, "enableMaxTokens": False, "streamOutput": True,
    "reasoning_effort": "default", "mcpMode": "manual", "maxToolCalls": 100,
    "enableMaxToolCalls": True, "enableWebSearch": False, "enableGenerateImage": False,
}

# Tables and columns `direct` writes to. Checked before anything is touched, so a
# future Cherry Studio with another schema makes `direct` stop instead of guessing.
REQUIRED_COLUMNS = {
    "user_provider": {"provider_id", "api_keys", "is_enabled", "endpoint_configs", "updated_at"},
    "user_model": {"id", "provider_id", "model_id", "preset_model_id", "group", "is_enabled",
                   "is_hidden", "is_deprecated", "order_key", "created_at", "updated_at"},
    "preference": {"scope", "key", "value", "created_at", "updated_at"},
    "mcp_server": {"id", "name", "type", "description", "command", "args", "env", "is_active",
                   "install_source", "is_trusted", "trusted_at", "installed_at", "sort_order",
                   "created_at", "updated_at"},
    "assistant": {"id", "name", "prompt", "emoji", "description", "model_id", "settings",
                  "order_key", "created_at", "updated_at", "deleted_at"},
    "assistant_mcp_server": {"assistant_id", "mcp_server_id", "created_at", "updated_at"},
    "topic": {"id", "name", "assistant_id", "active_node_id", "order_key", "last_activity_at", "created_at",
              "updated_at", "deleted_at"},
    "message": {"id", "parent_id", "topic_id", "role", "data", "status", "siblings_group_id", "created_at",
                "updated_at", "deleted_at"},
}
EXIT_BAD_KEY = 2         # install.ps1 asks for the key again on this code
EXIT_NOT_COMPATIBLE = 3  # install.ps1 falls back to Cherry's own import links on this code


class NotCompatible(Exception):
    """This Cherry Studio cannot be set up directly (other schema, not initialised)."""


# ----------------------------------------------------------------- helpers

def out(msg=""):
    print(msg, flush=True)


def now_ms():
    return int(time.time() * 1000)


def uuid7():
    """Time-ordered UUID (version 7), the id format Cherry Studio uses for topics and messages."""
    b = bytearray(now_ms().to_bytes(6, "big") + os.urandom(10))
    b[6] = (b[6] & 0x0F) | 0x70
    b[8] = (b[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(b)))


def default_data_dir():
    return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "CherryStudio", "Data")


def default_install_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Cherry Studio")


def backup_root():
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "cherry-architect", "backups",
                        datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))


def get_key(required=True):
    key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not key and sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = str(winreg.QueryValueEx(k, "NVIDIA_API_KEY")[0]).strip()
        except OSError:
            key = ""
    if not key and required:
        sys.exit("NVIDIA_API_KEY is not set. Run install.ps1 and paste your key when it asks.")
    return key


def redact(text, key):
    return text.replace(key, "<your key>") if key else text


def load_manifest():
    with open(os.path.join(SKILLS_SRC, "skills.json"), encoding="utf-8") as f:
        return json.load(f)


def read_prompt():
    with open(PROMPT_FILE, encoding="utf-8") as f:
        return f.read().strip() + "\n"


def cherry_running():
    if sys.platform != "win32":
        return False
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Cherry Studio.exe", "/NH"],
                       capture_output=True, text=True)
    return "Cherry Studio.exe" in r.stdout


# ------------------------------------------------- fractional order keys
# Cherry Studio sorts lists with fractional-indexing keys ("a0", "a1", "Zz"...).
# Only the integer part is needed here: a key before the first one, or after the last.
DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def _int_len(head):
    if "a" <= head <= "z":
        return ord(head) - ord("a") + 2
    if "A" <= head <= "Z":
        return ord("Z") - ord(head) + 2
    raise ValueError("bad order key " + head)


def _int_part(key):
    return key[:_int_len(key[0])]


def key_after(key):
    if not key:
        return "a0"
    head, digs = key[0], list(_int_part(key)[1:])
    for i in reversed(range(len(digs))):
        d = DIGITS.index(digs[i]) + 1
        if d < len(DIGITS):
            digs[i] = DIGITS[d]
            return head + "".join(digs)
        digs[i] = DIGITS[0]
    if head == "Z":
        return "a" + DIGITS[0]
    if head == "z":
        raise ValueError("order key space exhausted")
    h = chr(ord(head) + 1)
    if h > "a":
        digs.append(DIGITS[0])
    else:
        digs.pop()
    return h + "".join(digs)


def key_before(key):
    if not key:
        return "a0"
    ip = _int_part(key)
    if ip < key:  # key has a fraction: its integer part sorts before it
        return ip
    head, digs = key[0], list(ip[1:])
    for i in reversed(range(len(digs))):
        d = DIGITS.index(digs[i]) - 1
        if d >= 0:
            digs[i] = DIGITS[d]
            return head + "".join(digs)
        digs[i] = DIGITS[-1]
    if head == "a":
        return "Z" + DIGITS[-1]
    if head == "A":
        raise ValueError("order key space exhausted")
    h = chr(ord(head) - 1)
    if h < "Z":
        digs.append(DIGITS[-1])
    else:
        digs.pop()
    return h + "".join(digs)


# ------------------------------------------------------------------ skills

def skill_targets(data_dir):
    return [os.path.join(data_dir, "Skills"),
            os.path.join(data_dir, "Agents", ".claude", "skills")]


def cmd_skills(a):
    man = load_manifest()
    shared = man.get("shared", {})
    targets = skill_targets(a.data)
    bk = backup_root()
    tag = "[dry-run] " if a.dry_run else ""
    if not os.path.isdir(a.data):
        msg = "Cherry Studio data folder not found: %s. Open Cherry Studio once, then run this again." % a.data
        if a.dry_run:
            out(tag + msg)
        else:
            sys.exit(msg)
    for name in man["skills"]:
        src = os.path.join(SKILLS_SRC, name)
        if not os.path.isfile(os.path.join(src, "SKILL.md")):
            sys.exit("Skill %s has no SKILL.md in %s" % (name, src))
        for t in targets:
            dst = os.path.join(t, name)
            if os.path.exists(dst):
                keep = os.path.join(bk, os.path.basename(os.path.dirname(t)) + "-" + os.path.basename(t), name)
                out("%sback up old %s -> %s" % (tag, dst, keep))
                if not a.dry_run:
                    os.makedirs(os.path.dirname(keep), exist_ok=True)
                    shutil.move(dst, keep)
            out("%scopy skill %s -> %s" % (tag, name, dst))
            if not a.dry_run:
                os.makedirs(t, exist_ok=True)
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "captures"))
                for lib, spec in shared.items():
                    if name in spec["skills"]:
                        shutil.copytree(os.path.join(SKILLS_SRC, "_shared", lib),
                                        os.path.join(dst, *spec["into"].split("/")),
                                        ignore=shutil.ignore_patterns("__pycache__"))
    # CityKit skills import the library from %USERPROFILE%\CityKit\citykit. Never overwrite one that exists.
    if "citykit" in shared:
        ck = os.path.join(a.home, "CityKit", "citykit")
        if os.path.isfile(os.path.join(ck, "__init__.py")):
            out("CityKit already installed at %s (left as it is)" % ck)
        else:
            out("%sinstall CityKit library -> %s" % (tag, ck))
            if not a.dry_run:
                shutil.copytree(os.path.join(SKILLS_SRC, "_shared", "citykit"), ck,
                                ignore=shutil.ignore_patterns("__pycache__"))
    out("%sskills done (%d skills x %d folders)" % (tag, len(man["skills"]), len(targets)))


def cmd_remove_skills(a):
    man = load_manifest()
    tag = "[dry-run] " if a.dry_run else ""
    for t in skill_targets(a.data):
        for name in man["skills"]:
            dst = os.path.join(t, name)
            if os.path.isdir(dst):
                out("%sremove %s" % (tag, dst))
                if not a.dry_run:
                    shutil.rmtree(dst)
    out("CityKit in %USERPROFILE%\\CityKit and the NVIDIA_API_KEY variable were left in place.")


# ---------------------------------------------------- deep links (official)

def b64url(obj):
    raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def provider_link(key):
    # Handled by Cherry Studio's providers/api-keys deep link. No "v" parameter on purpose:
    # with v=1 Cherry writes the decoded payload (with the key) to its debug log.
    data = {"id": PROVIDER_ID, "name": "NVIDIA", "baseUrl": NVIDIA_BASE_URL, "apiKey": key}
    return "cherrystudio://providers/api-keys?data=" + b64url(data)


def mcp_link(omnibridge_exe):
    servers = {"mcpServers": {MCP_NAME: {"command": omnibridge_exe, "args": ["serve"],
                                         "description": MCP_DESCRIPTION}}}
    return "cherrystudio://mcp/install?servers=" + b64url(servers)


def open_url(url, dry_run):
    if dry_run or sys.platform != "win32":
        return
    os.startfile(url)  # noqa: hands the URL to Cherry Studio through the Windows protocol handler


def default_omnibridge():
    return os.path.join(os.path.expanduser("~"), ".local", "bin", "omnibridge.exe")


def cmd_links(a):
    key = get_key(required=not a.dry_run) or "nvapi-DRYRUN-PLACEHOLDER"
    exe = a.omnibridge or default_omnibridge()
    tag = "[dry-run] " if a.dry_run else ""
    if a.which in ("provider", "both"):
        url = provider_link(key)
        # The link carries the key (base64), so none of it is printed.
        out("%sopen provider link: cherrystudio://providers/api-keys?data=<NVIDIA + your key, not shown>" % tag)
        open_url(url, a.dry_run)
    if a.which in ("mcp", "both"):
        url = mcp_link(exe)
        out("%sopen MCP link for %s" % (tag, exe))
        open_url(url, a.dry_run)


# ------------------------------------------------- direct database (opt-in)

def check_schema(con):
    missing = []
    for table, cols in REQUIRED_COLUMNS.items():
        have = {r[1] for r in con.execute('PRAGMA table_info("%s")' % table)}
        if not have:
            missing.append(table + " (table)")
        else:
            missing += ["%s.%s" % (table, c) for c in sorted(cols - have)]
    return missing


def registry_preset_ids(install_dir):
    path = os.path.join(install_dir, "resources", "provider-registry", "models.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    models = data.get("models", data) if isinstance(data, dict) else data
    return {m.get("id") for m in models if isinstance(m, dict)}


def apply_direct(con, key, omnibridge_exe, prompt, preset_ids, log, fresh=False):
    """All changes in one transaction. Returns the Architect chat's topic id; raises on any problem."""
    t = now_ms()
    # 1. NVIDIA provider: add the key, enable it, set the base URL.
    row = con.execute("SELECT api_keys, endpoint_configs FROM user_provider WHERE provider_id=?",
                      (PROVIDER_ID,)).fetchone()
    if not row:
        raise NotCompatible("Cherry Studio has no 'nvidia' provider yet (it was never started, or this version "
                            "names it differently)")
    keys = json.loads(row[0] or "[]")
    if any(isinstance(k, dict) and k.get("key") == key for k in keys):
        for k in keys:
            if isinstance(k, dict) and k.get("key") == key:
                k["isEnabled"] = True
        log("nvidia provider: key already there, made sure it is enabled")
    else:
        keys.append({"id": str(uuid.uuid4()), "key": key, "label": KEY_LABEL, "isEnabled": True})
        log("nvidia provider: added your key (%d keys now)" % len(keys))
    # No custom endpoint stored = Cherry's built-in NVIDIA preset (https://integrate.api.nvidia.com,
    # Cherry adds /v1). Only a custom endpoint is corrected, keeping its other settings.
    endpoints = json.loads(row[1]) if row[1] else None
    if endpoints and isinstance(endpoints.get("openai-chat-completions"), dict):
        endpoints["openai-chat-completions"]["baseUrl"] = NVIDIA_BASE_URL
        log("nvidia provider: custom endpoint set back to %s" % NVIDIA_BASE_URL)
    con.execute("UPDATE user_provider SET api_keys=?, endpoint_configs=?, is_enabled=1, updated_at=? "
                "WHERE provider_id=?", (json.dumps(keys), json.dumps(endpoints) if endpoints else row[1], t,
                                        PROVIDER_ID))
    log("nvidia provider: enabled")

    # 2. Models: Nemotron 3 Ultra (builder) and Nemotron 3 Nano Omni (sees images).
    last = con.execute("SELECT MAX(order_key) FROM user_model WHERE provider_id=?", (PROVIDER_ID,)).fetchone()[0]
    for model_id, preset in CHERRY_MODELS:
        mid = "%s::%s" % (PROVIDER_ID, model_id)
        if preset_ids is not None and preset not in preset_ids:
            log("model %s: not in this Cherry Studio's registry, skipped" % model_id)
            continue
        if con.execute("SELECT 1 FROM user_model WHERE id=?", (mid,)).fetchone():
            con.execute("UPDATE user_model SET is_enabled=1, is_hidden=0, updated_at=? WHERE id=?", (t, mid))
            log("model %s: already there, enabled" % model_id)
            continue
        last = key_after(last)
        con.execute('INSERT INTO user_model (id, provider_id, model_id, preset_model_id, "group", is_enabled, '
                    'is_hidden, is_deprecated, order_key, created_at, updated_at) '
                    'VALUES (?,?,?,?,?,1,0,0,?,?,?)', (mid, PROVIDER_ID, model_id, preset, PROVIDER_ID, last, t, t))
        log("model %s: added" % model_id)
    builder = "%s::%s" % (PROVIDER_ID, BUILDER_MODEL)
    if not con.execute("SELECT 1 FROM user_model WHERE id=?", (builder,)).fetchone():
        raise RuntimeError("Nemotron 3 Ultra could not be added to Cherry Studio's models.")

    # 3. Default chat model.
    con.execute("INSERT INTO preference (scope, key, value, created_at, updated_at) VALUES ('default', ?, ?, ?, ?) "
                "ON CONFLICT(scope, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                ("chat.default_model_id", json.dumps(builder), t, t))
    log("default chat model: Nemotron 3 Ultra")

    # 4. OmniBridge MCP server (stdio), active.
    r = con.execute("SELECT id FROM mcp_server WHERE lower(name)=? ORDER BY created_at LIMIT 1", (MCP_NAME,)).fetchone()
    if r:
        mcp_id = r[0]
        con.execute("UPDATE mcp_server SET type='stdio', command=?, args=?, is_active=1, updated_at=? WHERE id=?",
                    (omnibridge_exe, json.dumps(["serve"]), t, mcp_id))
        log("MCP server omnibridge: already there, updated and switched on")
    else:
        mcp_id = str(uuid.uuid4())
        con.execute("INSERT INTO mcp_server (id, name, type, description, command, args, env, is_active, "
                    "install_source, is_trusted, trusted_at, installed_at, sort_order, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,1,'manual',1,?,?,0,?,?)",
                    (mcp_id, MCP_NAME, "stdio", MCP_DESCRIPTION, omnibridge_exe, json.dumps(["serve"]),
                     json.dumps({}), t, t, t, t))
        log("MCP server omnibridge: added and switched on (%s serve)" % omnibridge_exe)

    # 5. Architect assistant with Nemotron 3 Ultra and OmniBridge.
    r = con.execute("SELECT id FROM assistant WHERE name=? AND deleted_at IS NULL LIMIT 1", (ASSISTANT_NAME,)).fetchone()
    if r:
        aid = r[0]
        con.execute("UPDATE assistant SET prompt=?, model_id=?, description=?, updated_at=? WHERE id=?",
                    (prompt, builder, ASSISTANT_DESCRIPTION, t, aid))
        log("assistant Architect: already there, prompt and model updated")
    else:
        aid = str(uuid.uuid4())
        first = con.execute("SELECT MIN(order_key) FROM assistant WHERE deleted_at IS NULL").fetchone()[0]
        con.execute("INSERT INTO assistant (id, name, prompt, emoji, description, model_id, settings, order_key, "
                    "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (aid, ASSISTANT_NAME, prompt, ASSISTANT_EMOJI, ASSISTANT_DESCRIPTION, builder,
                     json.dumps(ASSISTANT_SETTINGS), key_before(first), t, t))
        log("assistant Architect: added at the top of the list")
    con.execute("INSERT OR IGNORE INTO assistant_mcp_server (assistant_id, mcp_server_id, created_at, updated_at) "
                "VALUES (?,?,?,?)", (aid, mcp_id, t, t))
    log("assistant Architect: OmniBridge attached")

    # 6. Skip Cherry's provider-setup wizard: the provider is set up. Cherry still shows its privacy
    #    policy window, which the user accepts themselves.
    def set_pref(k, value):
        con.execute("INSERT INTO preference (scope, key, value, created_at, updated_at) VALUES ('default', ?, ?, ?, ?) "
                    "ON CONFLICT(scope, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    (k, json.dumps(value), t, t))
    r = con.execute("SELECT value FROM preference WHERE key='app.onboarding.provider_setup.status'").fetchone()
    if not r or r[0] == json.dumps("pending"):
        set_pref("app.onboarding.provider_setup.status", "completed")
        log("Cherry's provider setup wizard: marked done")
    if fresh:
        # The wizard is where Cherry asks about anonymous data collection. Fresh installs only: the
        # private choice. Existing installs keep what their user chose.
        set_pref("app.privacy.data_collection.enabled", False)
        log("Cherry's anonymous data collection: off (fresh install; Settings > Privacy to change)")

    # 7. A chat with the Architect, newest of all, so Cherry opens on it.
    r = con.execute("SELECT id FROM topic WHERE assistant_id=? AND deleted_at IS NULL "
                    "ORDER BY last_activity_at DESC LIMIT 1", (aid,)).fetchone()
    if r:
        topic_id = r[0]
        con.execute("UPDATE topic SET last_activity_at=?, updated_at=? WHERE id=?", (t, t, topic_id))
        log("Architect chat: already there, moved to the top")
    else:
        topic_id = uuid7()
        first = con.execute("SELECT MIN(order_key) FROM topic WHERE deleted_at IS NULL").fetchone()[0]
        con.execute("INSERT INTO topic (id, name, assistant_id, active_node_id, order_key, last_activity_at, "
                    "created_at, updated_at) VALUES (?, '', ?, NULL, ?, ?, ?, ?)",
                    (topic_id, aid, key_before(first), t, t, t))
        # Every Cherry topic has exactly one virtual root message (MessageService.createRootMessageTx).
        con.execute("INSERT INTO message (id, parent_id, topic_id, role, data, status, siblings_group_id, "
                    "created_at, updated_at) VALUES (?, NULL, ?, 'root', ?, 'success', 0, ?, ?)",
                    (uuid7(), topic_id, json.dumps({"parts": []}), t, t))
        log("Architect chat: created")
    return topic_id


def cmd_direct(a):
    db = os.path.join(a.data, "cherrystudio.sqlite")
    if not os.path.isfile(db):
        out("No Cherry Studio database at %s (Cherry was never started)." % db)
        sys.exit(EXIT_NOT_COMPATIBLE)
    if not a.dry_run and cherry_running():
        sys.exit("Cherry Studio is running. Close it (tray icon > Quit), then run again.")
    key = get_key(required=not a.dry_run) or "nvapi-DRYRUN-PLACEHOLDER"
    exe = a.omnibridge or default_omnibridge()
    preset_ids = registry_preset_ids(a.install_dir)
    if preset_ids is None:
        out("note: Cherry Studio's model registry was not found in %s; adding models without checking it" % a.install_dir)

    work = db
    if a.dry_run:  # work on a throw-away copy: shows exactly what would change
        tmp = tempfile.mkdtemp(prefix="cherry-architect-dry-")
        work = os.path.join(tmp, "cherrystudio.sqlite")
        src = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True)
        dst = sqlite3.connect(work)
        src.backup(dst)
        src.close()
        dst.close()
        out("[dry-run] working on a copy: %s" % work)
    else:
        bk = backup_root()
        os.makedirs(bk, exist_ok=True)
        copy = os.path.join(bk, "cherrystudio.sqlite")
        src = sqlite3.connect(db)
        dst = sqlite3.connect(copy)
        src.backup(dst)
        src.close()
        dst.close()
        out("backup of Cherry Studio's database: %s" % copy)

    con = sqlite3.connect(work, isolation_level=None)
    con.execute("PRAGMA foreign_keys=ON")
    missing = check_schema(con)
    if missing:
        con.close()
        if a.dry_run:
            shutil.rmtree(os.path.dirname(work), ignore_errors=True)
        out("This Cherry Studio version stores settings differently (missing: %s). Nothing was changed."
            % ", ".join(missing))
        sys.exit(EXIT_NOT_COMPATIBLE)
    tag = "[dry-run] " if a.dry_run else ""
    try:
        con.execute("BEGIN IMMEDIATE")
        apply_direct(con, key, exe, read_prompt(), preset_ids, lambda m: out(tag + m), fresh=a.fresh)
        bad = con.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise RuntimeError("foreign key check failed: %r" % bad[:3])
        con.execute("COMMIT")
    except Exception as e:
        con.execute("ROLLBACK")
        con.close()
        if a.dry_run:
            shutil.rmtree(os.path.dirname(work), ignore_errors=True)
        if isinstance(e, NotCompatible):
            out("Stopped, nothing was changed: %s" % e)
            sys.exit(EXIT_NOT_COMPATIBLE)
        sys.exit("Stopped, nothing was changed: %s" % redact(str(e), key))
    con.close()
    out("%sCherry Studio settings written%s" % (tag, " (to the copy only)" if a.dry_run else ""))
    if a.dry_run:
        try:
            verify_db(work, key)
        finally:  # the copy holds the user's provider keys: never leave it behind
            shutil.rmtree(os.path.dirname(work), ignore_errors=True)
            out("[dry-run] copy deleted")


# ------------------------------------------------------------------ verify

def verify_db(db, key=None):
    con = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True)
    ok = True

    def line(good, text):
        nonlocal ok
        ok = ok and good
        out(("  OK   " if good else "  --   ") + text)

    r = con.execute("SELECT api_keys, is_enabled, endpoint_configs FROM user_provider WHERE provider_id=?",
                    (PROVIDER_ID,)).fetchone()
    if not r:
        line(False, "NVIDIA provider row missing")
    else:
        keys = [k for k in json.loads(r[0] or "[]") if isinstance(k, dict)]
        enabled = [k for k in keys if k.get("isEnabled")]
        line(bool(r[1]), "NVIDIA provider enabled")
        line(bool(enabled), "NVIDIA provider has %d key(s), %d enabled" % (len(keys), len(enabled)))
        if key:
            line(any(k.get("key") == key for k in enabled), "your NVIDIA_API_KEY is one of the enabled keys")
    models = {m for (m,) in con.execute("SELECT model_id FROM user_model WHERE provider_id=? AND is_enabled=1",
                                        (PROVIDER_ID,))}
    line(BUILDER_MODEL in models, "model Nemotron 3 Ultra enabled")
    d = con.execute("SELECT value FROM preference WHERE key='chat.default_model_id'").fetchone()
    line(bool(d) and BUILDER_MODEL in (d[0] or ""), "default chat model is Nemotron 3 Ultra")
    m = con.execute("SELECT id, is_active, command FROM mcp_server WHERE lower(name)=?", (MCP_NAME,)).fetchone()
    line(bool(m), "MCP server omnibridge registered" + (" (%s)" % m[2] if m else ""))
    line(bool(m) and bool(m[1]), "MCP server omnibridge switched on")
    asst = con.execute("SELECT id, model_id FROM assistant WHERE name=? AND deleted_at IS NULL", (ASSISTANT_NAME,)).fetchone()
    line(bool(asst), "assistant Architect exists")
    if asst and m:
        bound = con.execute("SELECT 1 FROM assistant_mcp_server WHERE assistant_id=? AND mcp_server_id=?",
                            (asst[0], m[0])).fetchone()
        line(bool(bound), "assistant Architect has OmniBridge attached")
    if asst:
        tp = architect_topic(con)
        line(bool(tp), "Architect chat ready")
    o = con.execute("SELECT value FROM preference WHERE key='app.onboarding.provider_setup.status'").fetchone()
    line(not o or o[0] != json.dumps("pending"), "Cherry's setup wizard done")
    try:
        cat = {n for (n,) in con.execute("SELECT folder_name FROM agent_global_skill")}
        need = load_manifest()["skills"]
        got = [s for s in need if s in cat]
        line(len(got) == len(need), "skills in Cherry's catalog: %d of %d (Cherry adds new folders when it starts)"
             % (len(got), len(need)))
    except sqlite3.Error:
        pass
    con.close()
    return ok


def architect_topic(con):
    r = con.execute("SELECT t.id FROM topic t JOIN assistant a ON a.id = t.assistant_id WHERE a.name=? AND "
                    "a.deleted_at IS NULL AND t.deleted_at IS NULL ORDER BY t.last_activity_at DESC LIMIT 1",
                    (ASSISTANT_NAME,)).fetchone()
    return r[0] if r else None


def ro_connect(db):
    return sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True, timeout=5)


def cmd_wait_ready(a):
    """After Cherry's very first start: wait until it has created its database and seeded it."""
    db = os.path.join(a.data, "cherrystudio.sqlite")
    end = time.time() + a.timeout
    while time.time() < end:
        if os.path.isfile(db):
            try:
                con = ro_connect(db)
                done = con.execute("SELECT 1 FROM app_state WHERE key='seedRunner:bootstrapCompleted'").fetchone()
                nv = con.execute("SELECT 1 FROM user_provider WHERE provider_id=?", (PROVIDER_ID,)).fetchone()
                con.close()
                if done and nv:
                    out("Cherry Studio has created its settings.")
                    return
            except sqlite3.Error:
                pass  # tables not there yet
        time.sleep(2)
    sys.exit("Cherry Studio did not finish its first start within %d s." % a.timeout)


def cmd_open_chat(a):
    db = os.path.join(a.data, "cherrystudio.sqlite")
    topic = None
    if os.path.isfile(db):
        con = ro_connect(db)
        try:
            topic = architect_topic(con)
        except sqlite3.Error:
            topic = None
        con.close()
    url = "cherrystudio://navigate/app/chat" + ("?topicId=" + topic if topic else "")
    if a.url_only:  # install.ps1 starts Cherry with this link as its argument
        out(url)
        return
    out(("[dry-run] would open " if a.dry_run else "opening ") + url)
    open_url(url, a.dry_run)


def cmd_verify(a):
    out("Cherry Studio check (read-only):")
    for t in skill_targets(a.data):
        man = load_manifest()["skills"]
        have = [s for s in man if os.path.isfile(os.path.join(t, s, "SKILL.md"))]
        out(("  OK   " if len(have) == len(man) else "  --   ") + "skills in %s: %d of %d" % (t, len(have), len(man)))
    db = os.path.join(a.data, "cherrystudio.sqlite")
    if not os.path.isfile(db):
        out("  --   no database at %s" % db)
        return
    key = get_key(required=False)
    verify_db(db, key or None)
    out("  " + ("OK   NVIDIA_API_KEY is saved for your user" if key else "--   NVIDIA_API_KEY is not set"))


# --------------------------------------------------------------- check key

def cmd_check_key(a):
    key = get_key()
    body = json.dumps({"model": BUILDER_MODEL, "max_tokens": 16, "temperature": 0,
                       "messages": [{"role": "user", "content": "Reply with the word OK."}]}).encode()
    req = urllib.request.Request(NVIDIA_BASE_URL + "/chat/completions", data=body, headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            json.load(r)
        out("key OK: Nemotron 3 Ultra answered")
    except urllib.error.HTTPError as e:
        hint = {401: "the key was refused - copy it again from build.nvidia.com",
                403: "the key has no access to this model",
                404: "the model id was not found at NVIDIA",
                429: "rate limited - the key works, try again in a minute"}.get(e.code, "")
        try:  # NVIDIA's own reason, without the key
            detail = redact(e.read().decode("utf-8", "replace"), key).strip().replace("\n", " ")[:300]
        except Exception:
            detail = ""
        if e.code == 400 and not hint:
            hint = "- NVIDIA refused the request. A key with a typo or a missing character often gives this: paste it fresh."
        if e.code == 429:
            out("key OK (NVIDIA says: rate limited for a minute)")
            return
        out("key check failed: HTTP %s %s%s" % (e.code, hint, ("\n  NVIDIA said: " + detail) if detail else ""))
        sys.exit(EXIT_BAD_KEY if e.code in (400, 401, 403) else 1)
    except Exception as e:
        sys.exit("key check failed: %s" % redact(str(e), key))


# ----------------------------------------------------------- export preset

def preset_records():
    return [{"name": ASSISTANT_NAME, "emoji": ASSISTANT_EMOJI, "group": ["Architecture"],
             "prompt": read_prompt(), "description": ASSISTANT_DESCRIPTION,
             "regularPhrases": [], "type": "agent"}]


def cmd_export_preset(a):
    path = a.out or PRESET_FILE
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(preset_records(), f, ensure_ascii=False, indent=2)
        f.write("\n")
    out("wrote " + path)


# -------------------------------------------------------------------- main

def main(argv=None):
    p = argparse.ArgumentParser(description="cherry-architect setup helper")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--data", default=default_data_dir(), help="Cherry Studio Data folder")
        sp.add_argument("--dry-run", action="store_true")
        return sp

    s = common(sub.add_parser("skills"))
    s.add_argument("--home", default=os.path.expanduser("~"))
    common(sub.add_parser("remove-skills"))
    s = sub.add_parser("links")
    s.add_argument("--omnibridge")
    s.add_argument("--which", choices=["provider", "mcp", "both"], default="both")
    s.add_argument("--dry-run", action="store_true")
    s = common(sub.add_parser("direct"))
    s.add_argument("--omnibridge")
    s.add_argument("--install-dir", default=default_install_dir())
    s.add_argument("--fresh", action="store_true", help="Cherry was just installed: no user choices to keep")
    s = sub.add_parser("wait-ready")
    s.add_argument("--data", default=default_data_dir())
    s.add_argument("--timeout", type=int, default=180)
    s = common(sub.add_parser("open-chat"))
    s.add_argument("--url-only", action="store_true", help="print the link instead of opening it")
    s = sub.add_parser("verify")
    s.add_argument("--data", default=default_data_dir())
    sub.add_parser("check-key")
    s = sub.add_parser("export-preset")
    s.add_argument("--out")
    a = p.parse_args(argv)
    {"skills": cmd_skills, "remove-skills": cmd_remove_skills, "links": cmd_links, "direct": cmd_direct,
     "verify": cmd_verify, "check-key": cmd_check_key, "export-preset": cmd_export_preset,
     "wait-ready": cmd_wait_ready, "open-chat": cmd_open_chat}[a.cmd](a)


if __name__ == "__main__":
    main()
