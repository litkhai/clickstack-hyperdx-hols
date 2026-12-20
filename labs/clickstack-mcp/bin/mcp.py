"""A minimal MCP client over Streamable HTTP (stdlib only). ClickStack's server is stateless:
every POST is a fresh server, so no session id is kept and no initialize is needed per call,
but `initialize` is sent once to read the server's name and protocol version."""
import json
import urllib.error
import urllib.request


class Mcp:
    def __init__(self, url, key):
        self.url, self.key, self.n = url, key, 0

    def raw(self, method, params=None, key=None, http_method="POST"):
        """Returns (http status, parsed JSON-RPC message or text)."""
        self.n += 1
        body = None
        if http_method == "POST":
            body = json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}).encode()
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
             "MCP-Protocol-Version": "2025-06-18", "User-Agent": "clickstack-hols-mcp-lab/1.0"}
        k = self.key if key is None else key
        if k:
            h["Authorization"] = f"Bearer {k}"
        req = urllib.request.Request(self.url, data=body, headers=h, method=http_method)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                status, text = r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            status, text = e.code, e.read().decode()
        if text.startswith("event:") or "\ndata:" in text or text.startswith("data:"):
            data = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
            text = data[-1] if data else text
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text

    def call(self, tool, args=None, key=None):
        """tools/call → (is_error, text of the content, structuredContent or None, http status)."""
        st, msg = self.raw("tools/call", {"name": tool, "arguments": args or {}}, key=key)
        if not isinstance(msg, dict):
            return True, str(msg)[:2000], None, st
        if "error" in msg or "result" not in msg:
            return True, json.dumps(msg.get("error", msg))[:2000], None, st
        res = msg["result"]
        text = "\n".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
        return bool(res.get("isError")), text, res.get("structuredContent"), st
