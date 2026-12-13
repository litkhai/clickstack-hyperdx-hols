#!/usr/bin/env python3
"""Register the local test user on first run (credentials to .env, never printed) and list sources and connections."""
import json, secrets, sys
import hdx
env = hdx.load_env(); api = f"http://localhost:{env['DASHVARS_API_PORT']}"; c = hdx.Http()
if "HYPERDX_PASSWORD" not in env:
    email, pw = "dashvars-lab@example.com", secrets.token_urlsafe(18) + "!A1"
    st, body = c.call("POST", f"{api}/register/password", form={"email": email, "password": pw, "confirmPassword": pw})
    if st not in (200, 302, 303): sys.exit(f"register failed {st} {body[:200]}")
    hdx.append_env("HYPERDX_EMAIL", email); hdx.append_env("HYPERDX_PASSWORD", pw); env = hdx.load_env()
print("login", hdx.login(c, env))
for path in ("sources", "connections"):
    st, body = c.call("GET", f"{api}/{path}")
    for x in json.loads(body):
        print(path, x.get("id"), x.get("kind"), x.get("name"), json.dumps(x.get("from")), x.get("traceSourceId") or x.get("logSourceId") or "", (x.get("metricTables") and "metricTables") or "")
