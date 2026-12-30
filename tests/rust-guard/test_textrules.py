"""Each rule must catch its bad sample and stay quiet on the good one."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../hooks/rust-guard/scripts"))
import textrules  # noqa: E402

KEY = "-----BEGIN PRIVATE KEY-----\\nMIIEvQ"

BAD = [
    ("no-suppression", "#[allow(clippy::unwrap_used)]\nfn a() {}"),
    ("no-suppression", "#![allow(unsafe_code)]"),
    ("no-suppression", '#[expect(dead_code, reason = "later")]\nfn a() {}'),
    ("no-suppression", "#[cfg_attr(not(test), allow(unused))]\nfn a() {}"),
    ("shell-command", 'Command::new("sh").arg("-c").arg(cmd);'),
    ("shell-command", 'std::process::Command::new("/bin/bash");'),
    ("sql-format", 'sqlx::query(&format!("{q}"))'),
    ("sql-format", 'let q = format!("SELECT * FROM users WHERE id = {}", id);'),
    ("sql-format", 'let q = format!("select * from users where id = {id}");'),
    ("sql-format", 'let q = format!("SELECT {cols} FROM users");'),
    ("sql-format", "conn.execute(&format!(\"x\"), [])"),
    ("sql-format", "sqlx::query(AssertSqlSafe(q))"),
    ("hardcoded-secret", f'let pem = "{KEY}";'),
    ("hardcoded-secret", 'let k = "AKIA' + "ABCDEFGHIJKLMNOP" + '";'),
    ("hardcoded-secret", 'const DB_PASSWORD: &str = "hunter2hunter2";'),
    ("secret-in-debug", "#[derive(Clone, Debug)]\npub struct Config {\n    pub host: String,\n    pub api_key: String,\n}"),
    ("secret-compare", "if provided_signature == expected { }"),
    ("secret-compare", "if user.password_hash.as_bytes() != other { }"),
    ("open-permissions", "Permissions::from_mode(0o777)"),
    ("open-permissions", "OpenOptions::new().mode(0o666)"),
    ("unlimited-body", "to_bytes(body, usize::MAX).await"),
    ("custom-verifier", "impl rustls::client::danger::ServerCertVerifier for NoCheck {}"),
]

GOOD = [
    "// #[allow(clippy::unwrap_used)] is not permitted\nfn a() {}",
    'let s = "#[allow(unused)]";',
    'Command::new("git").arg("status");',
    'sqlx::query("SELECT * FROM users WHERE id = $1").bind(id)',
    'sqlx::query_as::<_, User>("SELECT 1")',
    'let m = format!("Select an option: {x}");',
    'let m = format!("SELECT * FROM t WHERE j = \'{{}}\'");',
    'tracing::info!("update {} set", x);',
    'let password = std::env::var("DB_PASSWORD")?;',
    'const PASSWORD_VAR: &str = "DB_PASSWORD_FILE";',
    "#[derive(Clone)]\nstruct Config { api_key: String }",
    "#[derive(Debug)]\nstruct Config { api_key: SecretString }",
    "#[derive(Debug)]\nstruct Lexer { token: String }",
    "if token == Token::Comma { }",
    "if signature.len() == 64 { }",
    "if password == None { }",
    "if signature != DOS_MAGIC { }",
    "Permissions::from_mode(0o600)",
    "Permissions::from_mode(0o755)",
    "to_bytes(body, 1024 * 1024).await",
    "fn f<'a>(x: &'a str) -> char { '\"' } // sh",
    '#[cfg(test)]\nmod tests {\n    #[allow(clippy::unwrap_used)]\n    fn t() { let password = "hunter2hunter2"; }\n}',
]

CARGO_BAD = [
    ("cargo-git-dependency", '[dependencies]\nfoo = { git = "https://example.com/foo" }'),
    ("cargo-wildcard", '[dependencies]\nfoo = "*"'),
    ("cargo-lints-off", '[lints.clippy]\nunwrap_used = "allow"'),
    ("cargo-overflow-checks", "[profile.release]\noverflow-checks = false"),
]


class TextRules(unittest.TestCase):
    def test_bad_samples_are_caught(self):
        for rule, source in BAD:
            with self.subTest(rule=rule, source=source):
                self.assertIn(rule, {f.rule for f in textrules.scan("src/a.rs", source)})

    def test_good_samples_pass(self):
        for source in GOOD:
            with self.subTest(source=source):
                self.assertEqual([], textrules.scan("src/a.rs", source))

    def test_cargo_samples(self):
        for rule, source in CARGO_BAD:
            with self.subTest(rule=rule):
                self.assertEqual([rule], [f.rule for f in textrules.scan("Cargo.toml", source)])
        self.assertEqual([], textrules.scan("Cargo.toml", '[dependencies]\nserde = { version = "1.0", features = ["derive"] }'))

    def test_secrets_are_caught_in_tests_too(self):
        found = textrules.scan("tests/a.rs", 'let k = "AKIA' + "ABCDEFGHIJKLMNOP" + '";')
        self.assertEqual(["hardcoded-secret"], [f.rule for f in found])


if __name__ == "__main__":
    unittest.main()
