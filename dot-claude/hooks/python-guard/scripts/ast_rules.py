"""Rules Ruff does not have, written against Python's own syntax tree.

Two kinds of check live here:
  * shape checks look at one expression, such as jwt.decode(..., verify=False);
  * flow checks follow request data through one function to a dangerous call.

The flow checks trust any function they do not recognise to have validated its input. That keeps
false alarms low, and means the fix is always the same: pass the value through a validator."""
import ast
import re

ALL = frozenset({"path", "url", "html", "log", "template", "regex", "code", "mass"})
NONE = frozenset()

RULES = {
    "hardcoded-secret": (798, "Read it from the environment: os.environ['NAME'], with no literal fallback."),
    "sql-injection": (89, "Keep the SQL constant and pass values as parameters. For table or column names use psycopg.sql.Identifier or an UPPER_CASE constant."),
    "path-traversal": (22, "Use werkzeug's safe_join() / secure_filename(), or resolve() the path and refuse it unless is_relative_to(BASE)."),
    "ssrf": (918, "Check the host against an allowlist before the request: if urlsplit(url).hostname not in ALLOWED_HOSTS: abort."),
    "open-redirect": (601, "Redirect to url_for(...) or to a value checked against an allowlist."),
    "xss": (79, "Render a template with autoescaping, or wrap the value in markupsafe.escape()."),
    "template-injection": (1336, "Use a fixed template and pass the value as a variable."),
    "log-injection": (117, "Log it with %r (or !r in an f-string) so newlines are escaped."),
    "regex-injection": (1333, "Wrap the value in re.escape()."),
    "dynamic-code": (470, "Look the name up in a dict of allowed values."),
    "mass-assignment": (915, "Name each accepted field, or validate through a pydantic model or form first."),
    "command-injection": (78, "Run the program without a shell, and pass arguments as a list."),
    "weak-random": (330, "Use the secrets module: secrets.token_urlsafe(), secrets.choice()."),
    "timing-compare": (208, "Use hmac.compare_digest(a, b)."),
    "fast-password-hash": (916, "Hash passwords with argon2-cffi, bcrypt, or hashlib.scrypt with a random salt."),
    "jwt-unverified": (347, "Pass the key and an explicit algorithms=['...'] list, and leave verification on."),
    "unsafe-deserialize": (502, "Load a data-only format: json, yaml.safe_load, safetensors, or weights_only=True."),
    "remote-code-flag": (94, "Remove the flag. It lets downloaded content run code here."),
    "xml-entities": (611, "Leave resolve_entities, load_dtd and huge_tree off and no_network on, or use defusedxml."),
    "tls-disabled": (295, "Use ssl.create_default_context() unchanged. For a private CA call load_verify_locations()."),
    "weak-cipher": (327, "Use AES-GCM with a fresh nonce from os.urandom(12) for every message."),
    "cors-any-origin": (942, "List the allowed origins. Credentials with a wildcard expose every user's session."),
    "csrf-disabled": (352, "Remove csrf_exempt. For a webhook, verify its signature and have a person add an exception."),
    "insecure-setting": (1188, "Read it from the environment, with the safe value as the default."),
    "insecure-cookie": (614, "Set secure=True, httponly=True and samesite='Lax'."),
    "error-disclosure": (209, "Log the exception on the server and return a generic message."),
    "missing-timeout": (400, "Pass timeout=10 (or another explicit limit)."),
    "world-writable": (732, "Use 0o600 for private files, or 0o644 / 0o755 at most."),
    "assert-check": (617, "Raise an exception, such as PermissionError. python -O removes asserts."),
}

SECRET_NAME = re.compile(r"(?:^|_)(?:password|passwd|pwd|passphrase|secret|secret_?key|token|api_?key|access_?key|private_?key|auth_?key|signing_?key|encryption_?key)$", re.I)
MODEL_TOKEN = re.compile(r"^(?:pad|eos|bos|unk|sep|cls|mask|stop|start|end|next)_", re.I)
KNOWN_KEY = re.compile(
    r"AKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36}|\bgithub_pat_\w{60,}|\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}"
    r"|\bxox[abprs]-[0-9A-Za-z-]{20,}|\bAIza[0-9A-Za-z_-]{35}|\b[sr]k_live_[0-9A-Za-z]{20,}|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")
URL_PASSWORD = re.compile(r"\w+://[^:/\s@]*:([^@\s/{}<$]+)@(?!localhost\b|127\.0\.0\.1\b)[\w.-]+")
SECRET_USE = re.compile(r"(?:^|_)(?:token|password|passwd|passcode|secret|nonce|salt|otp|csrf|api_?key|session_?id|(?:reset|verification|login|auth)_?code)(?:$|_|s$)", re.I)
COMPARED = re.compile(r"(?:^|_)(?:signature|hmac|csrf_?token|api_?key|password|password_?hash|secret|access_?token|auth_?token)$", re.I)
GUARD = re.compile(r"admin|auth|permission|(?:^|_)perms?(?:$|_)|(?:^|_)roles?$|owner|csrf|signature|verified|logged_?in|superuser|is_staff", re.I)
PASSWORD = re.compile(r"passw(?:or)?d|passphrase|(?:^|_)pwd", re.I)
SQL_ANY = re.compile(r"^\s*(?:select\b.*\bfrom\b|insert\s+into\b|update\s+\S+\s+set\b|delete\s+from\b|drop\s+\w+|alter\s+\w+|create\s+\w+|truncate\s|replace\s+into\b|with\s+\S+\s+as\b)", re.I | re.S)
SQL_UPPER = re.compile(r"^\s*(?:SELECT\b.*\bFROM\b|INSERT\s+INTO\b|UPDATE\s+\S+\s+SET\b|DELETE\s+FROM\b|DROP\s+TABLE\b|ALTER\s+TABLE\b|TRUNCATE\s+TABLE\b)", re.S)
DB_HANDLE = re.compile(r"(?:^|_)(?:cursor|cur|conn|connection|db|database|session|engine|sqlite|pg)$", re.I)
TAG = re.compile(r"</?[a-zA-Z][^>]*>?")
FIXED_HOST = re.compile(r"^(?:https?://[^/{}]+/|/(?!/))")

REQUEST_ATTRS = {"args", "form", "values", "json", "files", "headers", "cookies", "data", "GET", "POST", "FILES",
                 "COOKIES", "META", "query_params", "path_params", "match_info", "query_string", "query"}
REQUEST_CALLS = {"get_json", "get_data", "json", "body", "form", "post", "text", "read"}
STR_METHODS = {"strip", "lstrip", "rstrip", "lower", "upper", "title", "capitalize", "format", "replace", "join", "split",
               "rsplit", "splitlines", "encode", "decode", "get", "getlist", "get_list", "getall", "pop", "read", "items", "values",
               "joinpath", "with_suffix", "with_name", "absolute", "resolve", "expanduser", "copy", "to_dict", "dict", "model_dump"}
PASS_THROUGH = {"str", "bytes", "list", "tuple", "dict", "sorted", "reversed", "os.path.join", "os.path.abspath",
                "os.path.normpath", "os.path.realpath", "os.path.expanduser", "pathlib.Path", "pathlib.PurePath",
                "urllib.parse.urljoin", "urllib.parse.unquote", "urllib.parse.unquote_plus", "typing.cast"}
NOT_A_CHECK = {"len", "isinstance", "str", "type", "hasattr", "bool", "exists", "isfile", "isdir", "is_file", "is_dir",
               "startswith", "endswith", "get", "strip", "lower", "upper", "print", "lexists"}
HTTP_VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "request", "stream"}
LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
FILE_FUNCS = {"open", "io.open", "os.open", "os.remove", "os.unlink", "os.rmdir", "os.removedirs", "os.rename", "os.replace",
              "os.listdir", "os.scandir", "os.makedirs", "os.mkdir", "os.chmod", "shutil.rmtree", "shutil.copy", "shutil.copyfile",
              "shutil.copy2", "shutil.move", "shutil.copytree", "aiofiles.open"}
FILE_RESPONSES = {"send_file", "FileResponse"}
PATH_METHODS = {"open", "read_text", "read_bytes", "write_text", "write_bytes", "unlink", "rmdir", "mkdir", "iterdir", "touch", "rename"}
CLEAN_TYPES = {"int", "float", "bool", "UUID", "date", "datetime", "Decimal"}


def last(name):
    return name.rsplit(".", 1)[-1] if name else ""


def const(node):
    return node.value if isinstance(node, ast.Constant) else None


def is_true(node):
    return const(node) is True


def is_false(node):
    return const(node) is False


def kwargs(call):
    return {k.arg: k.value for k in call.keywords if k.arg}


def simple_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript) and isinstance(const(node.slice), str):
        return const(node.slice)
    return ""


class Checker(ast.NodeVisitor):
    def __init__(self, tree, is_test, path=""):
        self.tree, self.is_test, self.path, self.found, self.names = tree, is_test, path, {}, {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.names[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                for a in node.names:
                    self.names[a.asname or a.name] = f"{node.module}.{a.name}"
        self.modules = {v.split(".")[0] for v in self.names.values()}
        self.models = {n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
                       and any(last(self.dotted(b)) == "BaseModel" for b in n.bases)}
        self.functions, self.assigned = [], [{}]

    def report(self, rule, node, note=""):
        self.found.setdefault((rule, node.lineno), note)

    def dotted(self, node):
        parts = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return ".".join(["?"] + parts[::-1]) if parts else ""
        return ".".join([self.names.get(node.id, node.id)] + parts[::-1])

    def run(self):
        self.visit(self.tree)
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                Flow(self, node).run()
        Flow(self, self.tree).run()
        return [(rule, line, note) for (rule, line), note in self.found.items()]

    # ---- secrets

    def secret_value(self, name, value, node):
        text = const(value)
        if self.is_test or not isinstance(text, str) or not SECRET_NAME.search(name) or MODEL_TOKEN.match(name):
            return
        if len(text) < (8 if name.lower().endswith("token") else 4) or text.count(" ") > 2:
            return
        if text[0] in "/{<[$%" or "://" in text or SECRET_NAME.search(text) or text.lower() in {"none", "null", "bearer", "basic", "string"}:
            return
        self.report("hardcoded-secret", node, f"{name} is a literal")

    def visit_Constant(self, node):
        if isinstance(node.value, str) and len(node.value) > 10:
            if KNOWN_KEY.search(node.value):
                self.report("hardcoded-secret", node, "this is a live-looking credential")
            elif not self.is_test and URL_PASSWORD.search(node.value):
                self.report("hardcoded-secret", node, "the URL contains a password")

    def visit_Expr(self, node):
        text = const(node.value)
        if not isinstance(text, str):
            self.generic_visit(node)
        elif KNOWN_KEY.search(text):  # a docstring may show an example URL, but never a real key
            self.report("hardcoded-secret", node, "this is a live-looking credential")

    def visit_Dict(self, node):
        for key, value in zip(node.keys, node.values):
            if key is not None and isinstance(const(key), str):
                self.secret_value(const(key), value, value)
        self.generic_visit(node)

    # ---- assignments

    def visit_Assign(self, node):
        for target in node.targets:
            self.on_assign(target, node.value, node)
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if node.value:
            self.on_assign(node.target, node.value, node)
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        name = simple_name(node.target)
        if isinstance(node.op, ast.Add) and name in self.assigned[-1]:
            joined = ast.copy_location(ast.BinOp(self.assigned[-1][name], ast.Add(), node.value), node)
            self.assigned[-1][name] = joined
            self.check_sql(joined, node)
        self.generic_visit(node)

    def on_assign(self, target, value, node):
        name = simple_name(target)
        self.secret_value(name, value, node)
        if isinstance(target, ast.Name):
            self.assigned[-1][name] = self.unfold(value, name)
        if SECRET_USE.search(name):
            self.weak_random(value)
        if isinstance(target, ast.Attribute):
            if name == "check_hostname" and is_false(value) or name == "verify_mode" and last(self.dotted(value)) == "CERT_NONE":
                self.report("tls-disabled", node)
        settings = re.search(r"(?:^|/)settings(?:/|\.py$|_)", self.path) and not re.search(r"dev|local|test", self.path, re.I)
        if settings and isinstance(target, ast.Name):
            bad = (name == "DEBUG" and is_true(value)
                   or name == "ALLOWED_HOSTS" and isinstance(value, ast.List) and any(const(e) == "*" for e in value.elts)
                   or name in {"SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "SESSION_COOKIE_HTTPONLY", "SECURE_SSL_REDIRECT"} and is_false(value)
                   or name == "CORS_ALLOW_ALL_ORIGINS" and is_true(value))
            if bad:
                self.report("insecure-setting", node, name)

    def unfold(self, value, name):
        """In x = x + 'more', put the earlier value of x in place of x, so no name refers to itself."""
        if isinstance(value, ast.BinOp):
            return ast.copy_location(ast.BinOp(self.unfold(value.left, name), value.op, value.right), value)
        if isinstance(value, ast.Name) and value.id == name:
            return self.assigned[-1].get(name, value)
        return value

    def weak_random(self, value):
        for call in ast.walk(value):
            if isinstance(call, ast.Call):
                name = self.dotted(call.func)
                if (name.startswith(("random.", "numpy.random.")) and last(name) not in {"SystemRandom", "seed"}) or name == "uuid.uuid1":
                    self.report("weak-random", call, f"{name}() is predictable")

    # ---- functions

    def visit_FunctionDef(self, node):
        args = node.args
        positional = args.posonlyargs + args.args
        pairs = list(zip(positional[len(positional) - len(args.defaults):], args.defaults)) + list(zip(args.kwonlyargs, args.kw_defaults))
        for arg, default in pairs:
            if default is not None:
                self.secret_value(arg.arg, default, default)
        for decorator in node.decorator_list:
            if last(self.dotted(decorator)) == "csrf_exempt" or isinstance(decorator, ast.Attribute) and self.dotted(decorator).endswith("csrf.exempt"):
                self.report("csrf-disabled", decorator)
        if SECRET_USE.search(node.name):
            for child in node.body:
                self.weak_random(child)
        self.functions.append(node)
        self.assigned.append({})
        self.generic_visit(node)
        self.assigned.pop()
        self.functions.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Assert(self, node):
        narrowing = all(isinstance(t, ast.Call) and self.dotted(t.func) in {"isinstance", "callable", "issubclass"}
                        or isinstance(t, ast.Compare) and isinstance(t.ops[0], (ast.Is, ast.IsNot))
                        or const(t) is False
                        for t in (node.test.values if isinstance(node.test, ast.BoolOp) else [node.test]))
        guard = any(GUARD.search(simple_name(n)) for n in ast.walk(node.test))
        if not self.is_test and not narrowing and guard:
            self.report("assert-check", node)
        self.generic_visit(node)

    def visit_Compare(self, node):
        comparing_objects = bool(self.functions) and self.functions[-1].name in {"__eq__", "__ne__"}
        if not self.is_test and not comparing_objects and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            left, right = node.left, node.comparators[0]
            sides = [simple_name(left), simple_name(right)]
            literal = any(isinstance(s, (ast.Constant, ast.List, ast.Dict)) for s in (left, right))
            form_check = all(PASSWORD.search(s) and "hash" not in s.lower() for s in sides)  # password == confirm_password
            if not literal and not form_check and any(COMPARED.search(s) for s in sides if s):
                self.report("timing-compare", node)
        self.generic_visit(node)

    # ---- SQL

    def fixed_part(self, node, depth=0):
        """True when a piece put into SQL text cannot carry outside data."""
        if isinstance(node, ast.Constant):
            return True
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = simple_name(node)
            if name.isupper():
                return True
            value = self.assigned[-1].get(name)
            return depth < 4 and value is not None and self.fixed_part(value, depth + 1)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mult):
                return any(self.fixed_part(s, depth) and not isinstance(const(s), (int, float)) for s in (node.left, node.right))
            return self.fixed_part(node.left, depth) and self.fixed_part(node.right, depth)
        if isinstance(node, ast.JoinedStr):
            return all(self.fixed_part(v, depth) for v in node.values)
        if isinstance(node, ast.FormattedValue):
            spec = node.format_spec
            return self.fixed_part(node.value, depth) or bool(spec and str(const(spec.values[0]) if spec.values else "").endswith("d"))
        if isinstance(node, ast.IfExp):
            return self.fixed_part(node.body, depth) and self.fixed_part(node.orelse, depth)
        if isinstance(node, (ast.List, ast.Tuple)):
            return all(self.fixed_part(e, depth) for e in node.elts)
        if isinstance(node, (ast.GeneratorExp, ast.ListComp)):
            return self.fixed_part(node.elt, depth)
        if isinstance(node, ast.Subscript):  # COLUMNS[key]: a lookup in a constant table
            return simple_name(node.value).isupper()
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "join" and len(node.args) == 1:
                return self.fixed_part(node.func.value, depth) and self.fixed_part(node.args[0], depth)
            return self.dotted(node.func) in {"int", "len", "float"}
        return False

    def built_text(self, node, seen=frozenset()):
        """(constant text, is it built from data) for an f-string, +, % or .format()."""
        if isinstance(node, ast.JoinedStr):
            return "".join(str(const(v)) if isinstance(v, ast.Constant) else "{}" for v in node.values), not self.fixed_part(node)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            text, built = self.built_text(node.left, seen)
            if isinstance(node.op, ast.Mod) and not isinstance(const(node.left), str):
                return text, built and bool(text)
            more = self.built_text(node.right, seen)[0] if isinstance(node.op, ast.Add) else ""
            return text + more, bool(text) and (built or not self.fixed_part(node.left) or not self.fixed_part(node.right))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            text = self.built_text(node.func.value, seen)[0]
            return text, bool(text) and not all(self.fixed_part(a) for a in node.args + [k.value for k in node.keywords])
        if isinstance(node, ast.Name) and node.id in self.assigned[-1] and node.id not in seen:
            return self.built_text(self.assigned[-1][node.id], seen | {node.id})
        if isinstance(const(node), str):
            return const(node), False
        return "", False

    def check_sql(self, node, where=None):
        text, built = self.built_text(node)
        if built and SQL_UPPER.match(text):
            self.report("sql-injection", where or node)

    def visit_JoinedStr(self, node):
        self.check_sql(node)
        self.generic_visit(node)

    def visit_BinOp(self, node):
        self.check_sql(node)
        self.generic_visit(node)

    # ---- calls

    def visit_Call(self, node):
        name, kw = self.dotted(node.func), kwargs(node)
        short = last(name) or (node.func.attr if isinstance(node.func, ast.Attribute) else "")
        arg0 = node.args[0] if node.args else None
        for key, value in kw.items():
            self.secret_value(key, value, value)
            if SECRET_USE.search(key):
                self.weak_random(value)
        self.check_sql(node)

        if name in {"os.environ.get", "os.getenv"} and len(node.args) == 2 and isinstance(const(arg0), str):
            self.secret_value(const(arg0), node.args[1], node)
        if short in {"execute", "executemany", "executescript", "raw", "read_sql", "read_sql_query", "exec_driver_sql"} or name == "sqlalchemy.text":
            text, built = self.built_text(arg0) if arg0 is not None else ("", False)
            handle = isinstance(node.func, ast.Attribute) and DB_HANDLE.search(simple_name(node.func.value) or "")
            if built and (handle or SQL_ANY.match(text)):
                self.report("sql-injection", node)

        mode = const(kw.get("mode") or (node.args[1] if len(node.args) > 1 else arg0))
        if short in {"chmod", "fchmod", "lchmod"} and isinstance(mode, int) and mode & 0o002:
            self.report("world-writable", node)

        if name == "asyncio.create_subprocess_shell" or short == "exec_command" and "paramiko" in self.modules:
            if const(arg0) is None:
                self.report("command-injection", node)

        if name.startswith("jwt.") and short == "decode" or name == "jose.jwt.decode":
            options = kw.get("options")
            off = isinstance(options, ast.Dict) and any(const(k) in {"verify_signature", "verify_exp", "verify_aud"} and is_false(v)
                                                        and const(k) != "verify_aud" for k, v in zip(options.keys, options.values))
            algorithms = kw.get("algorithms") or (node.args[2] if len(node.args) > 2 else None)
            has_none = isinstance(algorithms, (ast.List, ast.Tuple)) and any(isinstance(const(e), str) and const(e).lower() == "none" for e in algorithms.elts)
            if off or has_none or is_false(kw.get("verify")) or algorithms is None:
                self.report("jwt-unverified", node)

        pickled = (name in {"joblib.load", "dill.load", "dill.loads", "cloudpickle.load", "cloudpickle.loads", "shelve.open", "jsonpickle.decode",
                            "yaml.unsafe_load", "yaml.unsafe_load_all", "yaml.full_load", "yaml.full_load_all", "pandas.read_pickle"}
                   or name == "torch.load" and is_false(kw.get("weights_only"))
                   or name == "numpy.load" and is_true(kw.get("allow_pickle"))
                   or name == "yaml.load_all" and "Safe" not in self.dotted(kw.get("Loader") or (node.args[1] if len(node.args) > 1 else None)))
        if pickled:
            self.report("unsafe-deserialize", node)
        for flag in ("trust_remote_code", "allow_dangerous_deserialization", "allow_dangerous_code", "allow_dangerous_requests"):
            if is_true(kw.get(flag)):
                self.report("remote-code-flag", node, flag)

        if name.startswith("lxml.") and short in {"XMLParser", "iterparse", "XMLPullParser"}:
            if any(is_true(kw.get(k)) for k in ("resolve_entities", "load_dtd", "huge_tree")) or is_false(kw.get("no_network")):
                self.report("xml-entities", node)
        if short == "setFeature" and "external_ges" in ast.dump(node) and node.args[1:] and const(node.args[1]) in (True, 1):
            self.report("xml-entities", node)
        if short == "MODE_ECB" or any(last(self.dotted(a)) == "MODE_ECB" for a in node.args):
            self.report("weak-cipher", node, "ECB leaks patterns")
        if any(isinstance(const(kw.get(k)), bytes) for k in ("iv", "nonce")) and ({"Crypto", "Cryptodome", "cryptography"} & self.modules):
            self.report("weak-cipher", node, "the nonce is constant")
        if name.startswith("hashlib.") and short not in {"scrypt", "pbkdf2_hmac"} and any(PASSWORD.search(simple_name(n)) for a in node.args for n in ast.walk(a)):
            self.report("fast-password-hash", node)

        if short in {"add_middleware", "CORSMiddleware"} and self.has_star(kw.get("allow_origins")) and is_true(kw.get("allow_credentials")):
            self.report("cors-any-origin", node)
        if name == "flask_cors.CORS" and is_true(kw.get("supports_credentials")) and ("origins" not in kw or self.has_star(kw["origins"])):
            self.report("cors-any-origin", node)
        if short == "set_cookie":
            cookie = const(arg0) or const(kw.get("key")) or ""
            clearing = const(node.args[1] if len(node.args) > 1 else kw.get("value")) == ""
            sensitive = re.search(r"sess|token|auth|jwt|sid$", str(cookie), re.I)
            if any(is_false(kw.get(k)) for k in ("secure", "httponly")) or sensitive and not clearing and not ({"secure", "httponly"} <= set(kw) or None in [k.arg for k in node.keywords]):
                self.report("insecure-cookie", node)
        if name == "urllib.request.urlopen" and "timeout" not in kw and len(node.args) < 3:
            self.report("missing-timeout", node)
        if short == "render_template_string" and self.built_text(arg0)[1]:
            self.report("template-injection", node)
        self.generic_visit(node)

    @staticmethod
    def has_star(node):
        return const(node) == "*" or isinstance(node, (ast.List, ast.Tuple)) and any(const(e) == "*" for e in node.elts)


class Flow:
    """Follow request data through one function, in source order.

    A value carries the set of dangers it still poses. Validators and escapes empty the set."""

    def __init__(self, checker, scope):
        self.c, self.scope, self.env = checker, scope, {}
        self.route = self.flask = False
        if not isinstance(scope, ast.Module):
            self.parameters()

    def parameters(self):
        clean = set()
        for d in self.scope.decorator_list:
            if not isinstance(d, ast.Call) or not isinstance(d.func, ast.Attribute):
                continue
            path = const(d.args[0]) if d.args else const(kwargs(d).get("path"))
            if d.func.attr in {"route", "get", "post", "put", "patch", "delete", "websocket", "api_route"} and isinstance(path, str) and path[:1] in {"", "/"}:
                self.route = True
                clean |= set(re.findall(r"<(?:int|float|uuid)(?:\([^)]*\))?:(\w+)>", path)) | set(re.findall(r"{(\w+):(?:int|float|uuid)}", path))
        self.flask = self.route and "flask" in self.c.modules
        if not self.route:
            return
        a = self.scope.args
        positional = a.posonlyargs + a.args
        defaults = dict(zip([p.arg for p in positional[len(positional) - len(a.defaults):]], a.defaults))
        defaults.update({p.arg: d for p, d in zip(a.kwonlyargs, a.kw_defaults) if d})
        for p in positional + a.kwonlyargs:
            default = defaults.get(p.arg)
            injected = isinstance(default, ast.Call) and last(self.c.dotted(default.func)) in {"Depends", "Security"}
            if p.arg not in clean | {"self", "request", "req"} and not injected and self.outside(p.annotation):
                self.env[p.arg] = ALL

    def outside(self, annotation):
        """Does this parameter type hold free text from the client?"""
        if annotation is None:
            return True
        names = {last(self.c.dotted(n)) for n in ast.walk(annotation) if isinstance(n, (ast.Name, ast.Attribute))}
        if names & {"Depends", "Security"}:
            return False
        return bool(names & ({"str", "bytes", "UploadFile", "dict", "Any"} | self.c.models))

    def run(self):
        self.block(self.scope.body)

    # ---- statements

    def block(self, body):
        for statement in body:
            self.statement(statement)

    def statement(self, s):
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        if isinstance(s, ast.If):
            self.calls(s.test)
            checked = self.checked(s.test)
            before = dict(self.env)
            leaves = self.leaves(s.body)
            if not leaves:  # if name in ALLOWED: use(name)
                self.env.update({n: NONE for n in checked})
            self.block(s.body)
            after_body = self.env
            self.env = dict(before)
            self.block(s.orelse)
            if leaves:  # if name not in ALLOWED: abort()
                self.env.update({n: NONE for n in checked})
            else:
                self.env = {n: self.env.get(n, NONE) | after_body.get(n, NONE) for n in self.env.keys() | after_body.keys()}
                replaced = {t.id for x in s.body if isinstance(x, ast.Assign) for t in x.targets if isinstance(t, ast.Name)}
                for n in checked & replaced:  # if not ok(name): name = "default"
                    self.env[n] = after_body[n]
            return
        if isinstance(s, ast.Assert) and self.danger_in(s.test) and not self.c.is_test:
            self.c.report("assert-check", s, "this validates client input")
        for field in ("value", "test", "iter", "exc", "msg"):
            if isinstance(getattr(s, field, None), ast.expr):
                self.calls(getattr(s, field))
        if isinstance(s, ast.Assign):
            for t in s.targets:
                self.bind(t, self.danger(s.value))
        elif isinstance(s, ast.AnnAssign) and s.value:
            self.bind(s.target, self.danger(s.value))
        elif isinstance(s, ast.AugAssign) and isinstance(s.target, ast.Name):
            self.env[s.target.id] = self.env.get(s.target.id, NONE) | self.danger(s.value)
        elif isinstance(s, (ast.For, ast.AsyncFor)):
            self.bind(s.target, self.danger(s.iter))
        elif isinstance(s, (ast.With, ast.AsyncWith)):
            for item in s.items:
                self.calls(item.context_expr)
                if item.optional_vars is not None:
                    self.bind(item.optional_vars, NONE)
        elif isinstance(s, ast.Return) and s.value is not None:
            self.returned(s.value)
        for field in ("body", "orelse", "finalbody"):
            self.block(getattr(s, field, []))
        for handler in getattr(s, "handlers", []):
            self.disclosure(handler)
            self.block(handler.body)
        for case in getattr(s, "cases", []):
            self.block(case.body)

    @staticmethod
    def leaves(body):
        end = body[-1]
        if isinstance(end, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
            return True
        return isinstance(end, ast.Expr) and isinstance(end.value, ast.Call) and simple_name(end.value.func) in {"abort", "exit"}

    def bind(self, target, danger):
        if isinstance(target, ast.Name):
            self.env[target.id] = danger
        elif isinstance(target, (ast.Tuple, ast.List)):
            for e in target.elts:
                self.bind(e, danger)

    def checked(self, test):
        """Names this condition validates: membership in an allowlist, or a call that is not a trivial one."""
        names = set()
        for n in ast.walk(test):
            subjects = []
            if isinstance(n, ast.Compare) and isinstance(n.ops[0], (ast.In, ast.NotIn)) and not isinstance(n.left, ast.Constant):
                subjects = [n.left]
            elif isinstance(n, ast.Call) and simple_name(n.func) not in NOT_A_CHECK:
                subjects = n.args + ([n.func.value] if isinstance(n.func, ast.Attribute) else [])
            for s in subjects:
                names |= {x.id for x in ast.walk(s) if isinstance(x, ast.Name)}
        return names

    # ---- expressions

    def request_source(self, node):
        if isinstance(node, ast.Attribute):
            return node.attr in REQUEST_ATTRS and simple_name(node.value) in {"request", "req"}
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in REQUEST_CALLS
                and simple_name(node.func.value) in {"request", "req"})

    def danger(self, n):
        if n is None or isinstance(n, (ast.Constant, ast.Compare, ast.Lambda)):
            return NONE
        if self.request_source(n):
            return ALL
        if isinstance(n, ast.Name):
            return self.env.get(n.id, NONE)
        if isinstance(n, ast.Attribute):
            inner = self.danger(n.value)
            if n.attr in {"name", "stem", "suffix"} and isinstance(n.value, ast.Call):  # Path(x).name drops directories
                return inner - {"path"}
            return inner
        if isinstance(n, (ast.Subscript, ast.Starred, ast.Await, ast.NamedExpr)):
            return self.danger(n.value)
        if isinstance(n, ast.JoinedStr):
            found = NONE
            for v in n.values:
                if isinstance(v, ast.FormattedValue):
                    spec = const(v.format_spec.values[0]) if v.format_spec and v.format_spec.values else ""
                    if not str(spec)[-1:] in tuple("dfxeg"):
                        found |= self.danger(v.value) - ({"log"} if v.conversion == ord("r") else NONE)
            return self.host_fixed(n, found)
        if isinstance(n, ast.BinOp):
            return self.host_fixed(n, self.danger(n.left) | self.danger(n.right))
        if isinstance(n, ast.BoolOp):
            return frozenset().union(*map(self.danger, n.values))
        if isinstance(n, ast.IfExp):
            return self.danger(n.body) | self.danger(n.orelse)
        if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
            return frozenset().union(*map(self.danger, n.elts))
        if isinstance(n, ast.Dict):
            return frozenset().union(*map(self.danger, n.values)) - {"mass"}
        if isinstance(n, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            return frozenset().union(*(self.danger(g.iter) for g in n.generators))
        if isinstance(n, ast.Call):
            types = kwargs(n).get("type")
            if types is not None and simple_name(types) in CLEAN_TYPES:
                return NONE
            values = [self.danger(a) for a in n.args] + [self.danger(k.value) for k in n.keywords]
            if self.c.dotted(n.func) in PASS_THROUGH:
                return frozenset().union(*values)
            if isinstance(n.func, ast.Attribute) and n.func.attr in STR_METHODS:
                return self.host_fixed(n, frozenset().union(self.danger(n.func.value), *values))
        return NONE

    def danger_in(self, test):
        return any(self.danger(n) for n in ast.walk(test) if isinstance(n, (ast.Name, ast.Attribute, ast.Subscript, ast.Call)))

    def host_fixed(self, node, danger):
        """'https://api.example.com/' + x cannot change the host, so it is no SSRF or open redirect."""
        return danger - {"url"} if danger and FIXED_HOST.match(self.c.built_text(node)[0]) else danger

    # ---- dangerous calls

    def calls(self, expression):
        for n in ast.walk(expression):
            if isinstance(n, ast.Call):
                self.call(n)
            elif isinstance(n, (ast.JoinedStr, ast.BinOp)) and "html" in self.danger(n) and TAG.search(self.c.built_text(n)[0]):
                self.c.report("xss", n)

    def call(self, n):
        name, kw = self.c.dotted(n.func), kwargs(n)
        short = last(name) or simple_name(n.func)
        first = n.args[0] if n.args else None
        arg0 = self.danger(first)
        owner = n.func.value if isinstance(n.func, ast.Attribute) else None

        if (name in FILE_FUNCS or short in FILE_RESPONSES) and "path" in arg0 | self.danger(kw.get("path")):
            self.c.report("path-traversal", n)
        elif short in PATH_METHODS and owner is not None and "path" in self.danger(owner) and not self.request_source(owner):
            self.c.report("path-traversal", n)
        elif short == "save" and owner is not None and "path" in arg0:
            self.c.report("path-traversal", n)
        client = name.split(".")[0] in {"requests", "httpx"} or owner is not None and re.search(r"(?:^|_)(?:client|session|http)$", simple_name(owner), re.I)
        if short in HTTP_VERBS and client or name == "urllib.request.urlopen":
            target = n.args[1] if short in {"request", "stream"} and len(n.args) > 1 else first
            if "url" in self.danger(target) | self.danger(kw.get("url")):
                self.c.report("ssrf", n)
        if short in {"redirect", "RedirectResponse", "HttpResponseRedirect"} and "url" in arg0 | self.danger(kw.get("url")):
            self.c.report("open-redirect", n)
        if short in {"HTMLResponse", "HttpResponse", "Markup", "mark_safe"} and "html" in arg0 | self.danger(kw.get("content")):
            self.c.report("xss", n)
        if short in {"render_template_string", "from_string"} and "template" in arg0 or name in {"jinja2.Template", "mako.template.Template"} and "template" in arg0:
            self.c.report("template-injection", n)
        if name.startswith("re.") and short in {"compile", "match", "search", "fullmatch", "findall", "finditer", "sub", "split"} and "regex" in arg0:
            self.c.report("regex-injection", n)
        if name in {"importlib.import_module", "__import__"} and "code" in arg0 or name in {"getattr", "setattr"} and len(n.args) > 1 and "code" in self.danger(n.args[1]):
            self.c.report("dynamic-code", n)
        if short in LOG_METHODS and owner is not None and re.search(r"log(?:ger|ging)?$", simple_name(owner) or last(self.c.dotted(owner)), re.I):
            self.logged(n, 1 if short == "log" else 0)
        for k in n.keywords:
            if k.arg is None and "mass" in self.danger(k.value) and (short[:1].isupper() or short in {"create", "update", "values", "update_or_create"}):
                self.c.report("mass-assignment", n)

    def logged(self, n, start):
        args = n.args[start:]
        if not args:
            return
        kinds = re.findall(r"%[-+ #0-9.*]*([a-zA-Z])", const(args[0]) or "") if isinstance(const(args[0]), str) else []
        for i, a in enumerate(args):
            escaped = i and i <= len(kinds) and kinds[i - 1] in "radifxeg"
            if not escaped and "log" in self.danger(a):
                self.c.report("log-injection", n)

    def returned(self, value):
        body = value.elts[0] if isinstance(value, ast.Tuple) and value.elts else value
        built = isinstance(body, (ast.JoinedStr, ast.BinOp)) or isinstance(body, ast.Call) and simple_name(body.func) == "format"
        if self.flask and built and "html" in self.danger(body):
            self.c.report("xss", value, "Flask sends a returned string as HTML")

    def disclosure(self, handler):
        broad = handler.type is None or last(self.c.dotted(handler.type)) in {"Exception", "BaseException"}
        if not (self.route and broad):
            return
        for s in ast.walk(ast.Module(handler.body, [])):
            out = s.value if isinstance(s, ast.Return) else s.exc if isinstance(s, ast.Raise) else None
            for n in ast.walk(out) if out is not None else []:
                shown = (isinstance(n, ast.Call) and (self.c.dotted(n.func) in {"str", "repr"} and n.args and simple_name(n.args[0]) == handler.name
                                                      or self.c.dotted(n.func) == "traceback.format_exc")
                         or isinstance(n, ast.FormattedValue) and simple_name(n.value) == handler.name)
                if shown:
                    self.c.report("error-disclosure", s)


def check(tree, is_test, path=""):
    return Checker(tree, is_test, path).run()
