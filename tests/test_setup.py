"""Offline tests for installer/cherry_setup.py. No network, no real Cherry Studio data.

    python -m unittest discover -s tests -v
"""
import base64
import contextlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "installer"))
import cherry_setup as cs  # noqa: E402

FAKE_KEY = "nvapi-TEST-" + "x" * 59  # same length as a real key, never a real one


def run(argv, key=FAKE_KEY):
    buf = io.StringIO()
    old = os.environ.get("NVIDIA_API_KEY")
    os.environ["NVIDIA_API_KEY"] = key
    try:
        with contextlib.redirect_stdout(buf):
            cs.main(argv)
    finally:
        if old is None:
            os.environ.pop("NVIDIA_API_KEY", None)
        else:
            os.environ["NVIDIA_API_KEY"] = old
    return buf.getvalue()


def make_db(path, with_nvidia=True):
    con = sqlite3.connect(path)
    with open(os.path.join(HERE, "cherry_schema_2_2_8.sql"), encoding="utf-8") as f:
        con.executescript(f.read())
    if with_nvidia:
        con.execute("INSERT INTO user_provider (provider_id, preset_provider_id, name, api_keys, is_enabled, "
                    "order_key, created_at, updated_at) VALUES ('nvidia','nvidia','nvidia','[]',0,'al',1,1)")
    con.execute("INSERT INTO assistant (id, name, prompt, emoji, settings, order_key, created_at, updated_at) "
                "VALUES ('a-old','Default','','x','{}','a0',1,1)")
    con.execute("INSERT INTO preference (scope, key, value, created_at, updated_at) "
                "VALUES ('default','app.onboarding.provider_setup.status','\"pending\"',1,1)")
    con.execute("INSERT INTO app_state (key, value, created_at, updated_at) "
                "VALUES ('seedRunner:bootstrapCompleted','true',1,1)")
    con.commit()
    con.close()


def cherry_parse_provider_link(url):
    """Mirror of Cherry Studio 2.2.8 handleProvidersProtocolUrl + ImportedProviderSearchDataSchema."""
    u = urllib.parse.urlsplit(url)
    assert (u.scheme, u.netloc, u.path) == ("cherrystudio", "providers", "/api-keys"), url
    search = ("?" + u.query).replace("+", "_").replace("/", "-")
    params = urllib.parse.parse_qs(search[1:], keep_blank_values=True)
    data = params["data"][0].replace("_", "+").replace("-", "/")
    obj = json.loads(base64.b64decode(data + "=" * (-len(data) % 4)).decode("utf-8"))
    for f in ("id", "apiKey", "baseUrl"):
        assert isinstance(obj.get(f), str) and obj[f], f
    return obj, params


def cherry_parse_mcp_link(url):
    """Mirror of parseMcpInstallProtocolUrl: URLSearchParams + Buffer.from(data, 'base64') (accepts URL-safe)."""
    u = urllib.parse.urlsplit(url)
    assert (u.netloc, u.path) == ("mcp", "/install")
    data = urllib.parse.parse_qs(u.query)["servers"][0]
    return json.loads(base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8"))


class OrderKeys(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(cs.key_before("a0"), "Zz")      # what Cherry gave a new agent before "a0"
        self.assertEqual(cs.key_before("Zz"), "Zy")
        self.assertEqual(cs.key_before("a0V"), "a0")
        self.assertEqual(cs.key_after("a1"), "a2")
        self.assertEqual(cs.key_after("az"), "b00")
        self.assertEqual(cs.key_after(None), "a0")
        self.assertEqual(cs.key_before(None), "a0")
        self.assertLess(cs.key_before("a0"), "a0")
        self.assertGreater(cs.key_after("Zz"), "Zz")


class Links(unittest.TestCase):
    def test_provider_link_matches_cherry_parser(self):
        obj, params = cherry_parse_provider_link(cs.provider_link(FAKE_KEY))
        self.assertEqual(obj["id"], "nvidia")
        self.assertEqual(obj["apiKey"], FAKE_KEY)
        self.assertEqual(obj["baseUrl"], "https://integrate.api.nvidia.com/v1")
        self.assertNotIn("v", params)  # v=1 makes Cherry log the payload

    def test_mcp_link_matches_cherry_schema(self):
        servers = cherry_parse_mcp_link(cs.mcp_link(r"C:\Users\x\.local\bin\omnibridge.exe"))["mcpServers"]
        cfg = servers["omnibridge"]
        self.assertLessEqual(set(cfg), {"name", "description", "type", "command", "args", "env"})  # strictObject
        self.assertTrue(cfg["command"].endswith("omnibridge.exe"))
        self.assertEqual(cfg["args"], ["serve"])

    def test_links_never_print_key(self):
        text = run(["links", "--dry-run", "--omnibridge", "C:\\o.exe"])
        self.assertNotIn(FAKE_KEY, text)
        self.assertIn("not shown", text)
        payload = cs.provider_link(FAKE_KEY).split("data=", 1)[1]
        for i in range(0, len(payload) - 8, 4):  # no piece of the encoded payload either
            self.assertNotIn(payload[i:i + 8], text)


class CheckKey(unittest.TestCase):
    def test_error_shows_reason_without_key(self):
        import urllib.error
        body = io.BytesIO(('{"detail": "bad header Bearer %s"}' % FAKE_KEY).encode())
        err = urllib.error.HTTPError(cs.NVIDIA_BASE_URL, 400, "Bad Request", {}, body)
        old = cs.urllib.request.urlopen

        def boom(*a, **k):
            raise err
        cs.urllib.request.urlopen = boom
        buf = io.StringIO()
        os.environ["NVIDIA_API_KEY"] = FAKE_KEY
        try:
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stdout(buf):
                cs.main(["check-key"])
        finally:
            cs.urllib.request.urlopen = old
            os.environ.pop("NVIDIA_API_KEY", None)
        self.assertEqual(e.exception.code, cs.EXIT_BAD_KEY)  # install.ps1 asks for the key again
        msg = buf.getvalue()
        self.assertIn("HTTP 400", msg)
        self.assertIn("NVIDIA said", msg)
        self.assertNotIn(FAKE_KEY, msg)


class Skills(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.data = os.path.join(self.tmp, "Data")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(self.data, "Skills", "revit-site-from-maps"))
        with open(os.path.join(self.data, "Skills", "revit-site-from-maps", "OLD.txt"), "w") as f:
            f.write("old")
        os.makedirs(self.home)
        os.environ["LOCALAPPDATA"] = os.path.join(self.tmp, "local")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dry_run_changes_nothing(self):
        before = sorted(os.listdir(os.path.join(self.data, "Skills")))
        run(["skills", "--data", self.data, "--home", self.home, "--dry-run"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.data, "Skills"))), before)
        self.assertFalse(os.path.exists(os.path.join(self.home, "CityKit")))

    def test_install(self):
        run(["skills", "--data", self.data, "--home", self.home])
        man = cs.load_manifest()
        for t in cs.skill_targets(self.data):
            for name in man["skills"]:
                self.assertTrue(os.path.isfile(os.path.join(t, name, "SKILL.md")), (t, name))
            for name in man["shared"]["citykit"]["skills"]:
                self.assertTrue(os.path.isfile(os.path.join(t, name, "scripts", "citykit", "__init__.py")))
        self.assertTrue(os.path.isfile(os.path.join(self.data, "Skills", "vision-check", "look.cmd")))
        self.assertFalse(os.path.exists(os.path.join(self.data, "Skills", "revit-site-from-maps", "OLD.txt")))
        backups = os.path.join(self.tmp, "local", "cherry-architect", "backups")
        found = [r for r, _, fs in os.walk(backups) if "OLD.txt" in fs]
        self.assertEqual(len(found), 1, "old skill folder should be backed up")
        self.assertTrue(os.path.isfile(os.path.join(self.home, "CityKit", "citykit", "__init__.py")))

    def test_existing_citykit_is_kept(self):
        ck = os.path.join(self.home, "CityKit", "citykit")
        os.makedirs(ck)
        with open(os.path.join(ck, "__init__.py"), "w") as f:
            f.write("# my dev version\n")
        run(["skills", "--data", self.data, "--home", self.home])
        with open(os.path.join(ck, "__init__.py")) as f:
            self.assertEqual(f.read(), "# my dev version\n")

    def test_remove(self):
        run(["skills", "--data", self.data, "--home", self.home])
        run(["remove-skills", "--data", self.data])
        for t in cs.skill_targets(self.data):
            self.assertFalse(os.path.exists(os.path.join(t, "vision-check")))


class Direct(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.data = os.path.join(self.tmp, "Data")
        os.makedirs(self.data)
        self.db = os.path.join(self.data, "cherrystudio.sqlite")
        os.environ["LOCALAPPDATA"] = os.path.join(self.tmp, "local")
        self.cherry_running = cs.cherry_running
        cs.cherry_running = lambda: False

    def tearDown(self):
        cs.cherry_running = self.cherry_running
        shutil.rmtree(self.tmp, ignore_errors=True)

    def direct(self, *extra):
        return run(["direct", "--data", self.data, "--omnibridge", r"C:\o\omnibridge.exe",
                    "--install-dir", os.path.join(self.tmp, "no-cherry")] + list(extra))

    def test_dry_run_leaves_db_untouched(self):
        make_db(self.db)
        with open(self.db, "rb") as f:
            before = f.read()
        text = self.direct("--dry-run")
        with open(self.db, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertIn("written (to the copy only)", text)
        copy_dir = text.split("working on a copy: ", 1)[1].splitlines()[0]
        self.assertFalse(os.path.exists(copy_dir), "dry-run copy must be deleted")
        self.assertNotIn(FAKE_KEY, text)

    def test_apply_and_verify(self):
        make_db(self.db)
        text = self.direct()
        self.assertNotIn(FAKE_KEY, text)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "local", "cherry-architect", "backups",
                                                    os.listdir(os.path.join(self.tmp, "local", "cherry-architect", "backups"))[0],
                                                    "cherrystudio.sqlite")))
        os.environ["NVIDIA_API_KEY"] = FAKE_KEY
        try:
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                ok = cs.verify_db(self.db, FAKE_KEY)
        finally:
            os.environ.pop("NVIDIA_API_KEY", None)
        report = buf.getvalue()
        self.assertTrue(ok or "catalog" in report, report)
        con = sqlite3.connect(self.db)
        keys = json.loads(con.execute("SELECT api_keys FROM user_provider WHERE provider_id='nvidia'").fetchone()[0])
        self.assertEqual([k["key"] for k in keys], [FAKE_KEY])
        self.assertEqual(con.execute("SELECT value FROM preference WHERE key='chat.default_model_id'").fetchone()[0],
                         json.dumps("nvidia::nvidia/nemotron-3-ultra-550b-a55b"))
        aid, order, model = con.execute("SELECT id, order_key, model_id FROM assistant WHERE name='Architect'").fetchone()
        self.assertEqual(order, "Zz")
        self.assertEqual(model, "nvidia::nvidia/nemotron-3-ultra-550b-a55b")
        self.assertEqual(con.execute("SELECT count(*) FROM assistant_mcp_server WHERE assistant_id=?", (aid,)).fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT is_active, args FROM mcp_server WHERE name='omnibridge'").fetchone(),
                         (1, '["serve"]'))
        topic_id, t_assistant = con.execute("SELECT id, assistant_id FROM topic").fetchone()
        self.assertEqual(t_assistant, aid)
        self.assertEqual(topic_id[14], "7")  # UUIDv7 like Cherry's own ids
        root = con.execute("SELECT role, parent_id, data, status, fts_rowid FROM message WHERE topic_id=?",
                           (topic_id,)).fetchall()
        self.assertEqual(len(root), 1)
        self.assertEqual(root[0][:4], ("root", None, '{"parts": []}', "success"))
        self.assertIsNotNone(root[0][4], "Cherry's search trigger ran")
        self.assertEqual(con.execute("SELECT value FROM preference WHERE key='app.onboarding.provider_setup.status'")
                         .fetchone()[0], '"completed"')
        self.assertIsNone(con.execute("SELECT 1 FROM preference WHERE key='app.privacy.data_collection.enabled'")
                          .fetchone(), "existing install: the user's privacy choice is not touched")
        con.close()
        out = run(["open-chat", "--data", self.data, "--dry-run"])
        self.assertIn("cherrystudio://navigate/app/chat?topicId=" + topic_id, out)
        # Second run changes nothing it should not: no duplicate key, assistant or server.
        self.direct()
        con = sqlite3.connect(self.db)
        self.assertEqual(len(json.loads(con.execute("SELECT api_keys FROM user_provider").fetchone()[0])), 1)
        self.assertEqual(con.execute("SELECT count(*) FROM assistant WHERE name='Architect'").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT count(*) FROM mcp_server").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT count(*) FROM user_model").fetchone()[0], 2)
        self.assertEqual(con.execute("SELECT count(*) FROM topic").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT count(*) FROM message").fetchone()[0], 1)
        con.close()

    def test_fresh_install_turns_data_collection_off(self):
        make_db(self.db)
        self.direct("--fresh")
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("SELECT value FROM preference WHERE key='app.privacy.data_collection.enabled'")
                         .fetchone()[0], "false")
        con.close()

    def test_wait_ready(self):
        with self.assertRaises(SystemExit):  # no database yet
            run(["wait-ready", "--data", self.data, "--timeout", "1"])
        make_db(self.db)
        self.assertIn("created its settings", run(["wait-ready", "--data", self.data, "--timeout", "5"]))

    def test_stops_without_nvidia_row(self):
        make_db(self.db, with_nvidia=False)
        with self.assertRaises(SystemExit) as e:
            self.direct()
        self.assertEqual(e.exception.code, cs.EXIT_NOT_COMPATIBLE)
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("SELECT count(*) FROM mcp_server").fetchone()[0], 0)
        con.close()

    def test_stops_on_unknown_schema(self):
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE user_provider (provider_id text)")
        con.close()
        with self.assertRaises(SystemExit) as e:
            self.direct()
        self.assertEqual(e.exception.code, cs.EXIT_NOT_COMPATIBLE)

    def test_no_database_means_fallback(self):
        with self.assertRaises(SystemExit) as e:
            self.direct()
        self.assertEqual(e.exception.code, cs.EXIT_NOT_COMPATIBLE)


class Preset(unittest.TestCase):
    def test_preset_file_in_sync_and_valid(self):
        with open(cs.PRESET_FILE, encoding="utf-8") as f:
            records = json.load(f)
        self.assertEqual(records, cs.preset_records(), "run: python installer/cherry_setup.py export-preset")
        for r in records:  # Cherry's normalizeRecord needs a name and a string prompt
            self.assertTrue(isinstance(r["name"], str) and r["name"])
            self.assertIsInstance(r["prompt"], str)

    def test_prompt_rules(self):
        p = cs.read_prompt()
        for must in ("cad_apps", "vision-check", "Count with a read script", "Never ask for an API key"):
            self.assertIn(must, p)


class NoSecretsInRepo(unittest.TestCase):
    def test_one_liner_is_pinned_to_a_tag(self):
        import re
        get = open(os.path.join(HERE, "..", "get.ps1"), encoding="ascii").read()
        version = re.search(r'\$FnVersion = "(v\d+\.\d+\.\d+)"', get).group(1)
        self.assertNotIn("heads/main", get)
        self.assertNotIn("/main/", get)
        self.assertIn("archive/refs/tags/$FnVersion.zip", get)
        readme = open(os.path.join(HERE, "..", "README.md"), encoding="utf-8").read()
        for text in (get, readme):  # the command people copy names the same tag
            self.assertIn("raw.githubusercontent.com/ayoubmep/free-nemotron/%s/get.ps1" % version, text)

    def test_no_key_like_strings(self):
        import re
        pat = re.compile(r"nvapi-[A-Za-z0-9_-]{20,}")
        for root, dirs, files in os.walk(REPO):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            for fn in files:
                path = os.path.join(root, fn)
                if fn.endswith((".png", ".jpg", ".pyc")):
                    continue
                with open(path, encoding="utf-8", errors="ignore") as f:
                    for m in pat.findall(f.read()):
                        self.assertTrue(m.startswith("nvapi-TEST-") or "DRYRUN" in m, "key-like string in " + path)


if __name__ == "__main__":
    unittest.main()
