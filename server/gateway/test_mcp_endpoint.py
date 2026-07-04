"""Transport tests for the secret-path MCP endpoint. Handlers are faked, so these
run with no git and no claude — they exercise only the JSON-RPC / secret-path layer.
Auth is the secret path (not a bearer header) and the tool table is
recall/save/list/supersede."""
import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import mcp_endpoint

SECRET = "testsecret"
NAME = "alice"
URL = f"/mcp/{SECRET}/{NAME}/"


class FakeHandlers:
    def __init__(self):
        self.calls = []

    async def recall(self, query, attribution):
        self.calls.append(("recall", query, attribution))
        return f"recall-result:{query}"

    async def viewer(self, request_base):
        self.calls.append(("viewer", request_base))
        return f"viewer-result:{request_base}"

    async def save(self, title, body, type, tags, source, attribution):
        self.calls.append(("save", title, body, type, tags, source, attribution))
        return {"status": "saved", "id": "deadbeef"}

    async def list(self, filt):
        self.calls.append(("list", filt))
        return {"count": 0, "facts": []}

    async def supersede(self, fact_id, by, attribution):
        self.calls.append(("supersede", fact_id, by, attribution))
        return "superseded"

    async def contradictions(self):
        self.calls.append(("contradictions",))
        return "no open contradictions"

    async def resolve(self, ident, decision, correction, note, attribution):
        self.calls.append(("resolve", ident, decision, correction, note, attribution))
        return f"resolved {ident} ({decision})"

    async def summary(self):
        self.calls.append(("summary",))
        return "brain summary"

    async def whatsnew(self, days):
        self.calls.append(("whatsnew", days))
        return f"whatsnew-result:{days}"

    async def confirm(self, ident, attribution):
        self.calls.append(("confirm", ident, attribution))
        return f"confirmed {ident}"


@pytest.fixture()
def harness():
    h = FakeHandlers()
    app = FastAPI()
    app.include_router(mcp_endpoint.build_router(SECRET, h))
    return TestClient(app), h


def rpc(client, method, params=None, id_=1, url=URL):
    return client.post(url, json={"jsonrpc": "2.0", "id": id_,
                                  "method": method, "params": params or {}})


def call(client, name, arguments, url=URL):
    return rpc(client, "tools/call", {"name": name, "arguments": arguments}, url=url)


# --- secret-path auth --------------------------------------------------------
def test_wrong_secret_is_404(harness):
    client, _ = harness
    r = client.post(f"/mcp/wrong/{NAME}/", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 404


def test_correct_secret_serves(harness):
    client, _ = harness
    assert rpc(client, "ping").json()["result"] == {}


def test_no_trailing_slash_also_serves(harness):
    client, _ = harness
    r = client.post(f"/mcp/{SECRET}/{NAME}", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 200 and r.json()["result"] == {}


def test_get_and_delete_are_405(harness):
    client, _ = harness
    assert client.get(URL).status_code == 405
    assert client.delete(URL).status_code == 405


# --- protocol ----------------------------------------------------------------
def test_initialize_echoes_known_protocol(harness):
    client, _ = harness
    body = rpc(client, "initialize", {"protocolVersion": "2025-03-26"}).json()
    assert body["result"]["protocolVersion"] == "2025-03-26"
    assert body["result"]["serverInfo"]["name"] == "know"


def test_initialize_unknown_version_returns_latest(harness):
    client, _ = harness
    assert rpc(client, "initialize", {"protocolVersion": "1999-01-01"}
               ).json()["result"]["protocolVersion"] == "2025-06-18"


def test_notification_returns_202(harness):
    client, _ = harness
    r = client.post(URL, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert r.status_code == 202


def test_batch_rejected(harness):
    client, _ = harness
    r = client.post(URL, json=[{"jsonrpc": "2.0", "id": 1, "method": "ping"}])
    assert r.json()["error"]["code"] == -32600


def test_unknown_method(harness):
    client, _ = harness
    assert rpc(client, "resources/list").json()["error"]["code"] == -32601


def test_parse_error(harness):
    client, _ = harness
    assert client.post(URL, content="not json").json()["error"]["code"] == -32700


def test_non_object_params_rejected(harness):
    client, _ = harness
    assert rpc(client, "initialize", [1]).json()["error"]["code"] == -32602


def test_non_dict_arguments_rejected(harness):
    client, _ = harness
    r = call(client, "recall", [1])
    assert r.json()["error"]["code"] == -32602


# --- tool surface ------------------------------------------------------------
def test_tools_list_is_the_full_surface(harness):
    client, _ = harness
    tools = rpc(client, "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == {
        "recall", "save", "list", "supersede", "contradictions", "resolve", "viewer",
        "summary", "whatsnew", "confirm"}
    for t in tools:
        assert t["description"] and t["inputSchema"]["type"] == "object"


def test_every_listed_tool_dispatches(harness):
    """TOOLS and call_tool's if-chain must stay in sync."""
    client, _ = harness
    superset = {"query": "x", "title": "t", "body": "b", "id": "a1", "decision": "keep"}
    for t in rpc(client, "tools/list").json()["result"]["tools"]:
        body = call(client, t["name"], superset).json()
        assert "result" in body and not body["result"].get("isError"), t["name"]


# --- dispatch + attribution --------------------------------------------------
def test_recall_dispatches_with_attribution(harness):
    client, h = harness
    r = call(client, "recall", {"query": "kong"})
    assert h.calls[-1] == ("recall", "kong", NAME)
    assert r.json()["result"]["content"][0]["text"] == "recall-result:kong"


def test_viewer_dispatches_with_request_base(harness):
    client, h = harness
    r = call(client, "viewer", {})
    assert h.calls[-1][0] == "viewer"
    # request_base is derived from the dialed host (TestClient -> http://testserver)
    assert h.calls[-1][1] == "http://testserver"
    assert r.json()["result"]["content"][0]["text"] == "viewer-result:http://testserver"


def test_save_dispatches_full_args(harness):
    client, h = harness
    call(client, "save", {"title": "Gateway", "body": "We use Kong", "type": "Architecture",
                          "tags": "kong, api gw", "source": "the doc"})
    assert h.calls[-1] == ("save", "Gateway", "We use Kong", "Architecture",
                           ["kong", "api gw"], "the doc", NAME)


def test_save_requires_title_and_body(harness):
    client, h = harness
    assert call(client, "save", {"body": "x"}).json()["result"]["isError"] is True
    assert call(client, "save", {"title": "x"}).json()["result"]["isError"] is True
    assert h.calls == []


def test_recall_requires_query(harness):
    client, h = harness
    assert call(client, "recall", {}).json()["result"]["isError"] is True
    assert h.calls == []


def test_list_passes_optional_filter(harness):
    client, h = harness
    call(client, "list", {"filter": " infra "})
    call(client, "list", {})
    assert h.calls[0] == ("list", "infra")
    assert h.calls[1] == ("list", None)


def test_supersede_requires_id(harness):
    client, h = harness
    assert call(client, "supersede", {}).json()["result"]["isError"] is True
    call(client, "supersede", {"id": "a1", "by": "b2"})
    assert h.calls[-1] == ("supersede", "a1", "b2", NAME)


def test_contradictions_dispatches(harness):
    client, h = harness
    r = call(client, "contradictions", {})
    assert h.calls[-1] == ("contradictions",)
    assert r.json()["result"]["content"][0]["text"] == "no open contradictions"


def test_whatsnew_defaults_and_dispatches(harness):
    client, h = harness
    r = call(client, "whatsnew", {})
    assert h.calls[-1] == ("whatsnew", 7)
    assert r.json()["result"]["content"][0]["text"] == "whatsnew-result:7"


def test_whatsnew_clamps_days_to_1_90(harness):
    client, h = harness
    call(client, "whatsnew", {"days": 0})
    assert h.calls[-1] == ("whatsnew", 1)
    call(client, "whatsnew", {"days": 9000})
    assert h.calls[-1] == ("whatsnew", 90)


def test_whatsnew_rejects_non_numeric_days(harness):
    client, h = harness
    body = call(client, "whatsnew", {"days": "soon"}).json()["result"]
    assert body["isError"] is True and "days" in body["content"][0]["text"]
    assert h.calls == []


def test_resolve_dispatches_with_attribution(harness):
    client, h = harness
    call(client, "resolve", {"id": "database.md", "decision": "replace",
                             "correction": "MySQL 8 now", "note": "DBA approved"})
    assert h.calls[-1] == ("resolve", "database.md", "replace", "MySQL 8 now",
                           "DBA approved", NAME)


def test_resolve_keep_needs_no_correction(harness):
    client, h = harness
    call(client, "resolve", {"id": "database.md", "decision": "keep"})
    assert h.calls[-1] == ("resolve", "database.md", "keep", None, None, NAME)


def test_resolve_requires_id_and_decision(harness):
    client, h = harness
    assert call(client, "resolve", {"decision": "keep"}).json()["result"]["isError"] is True
    assert call(client, "resolve", {"id": "x"}).json()["result"]["isError"] is True
    assert h.calls == []


def test_resolve_rejects_unknown_decision(harness):
    client, h = harness
    body = call(client, "resolve", {"id": "x", "decision": "delete"}).json()["result"]
    assert body["isError"] is True and "keep" in body["content"][0]["text"]
    assert h.calls == []


def test_resolve_replace_requires_correction(harness):
    client, h = harness
    body = call(client, "resolve", {"id": "x", "decision": "replace"}).json()["result"]
    assert body["isError"] is True and "correction" in body["content"][0]["text"]
    assert h.calls == []


def test_unknown_tool_is_invalid_params(harness):
    client, _ = harness
    assert call(client, "memory_mesh_sync", {}).json()["error"]["code"] == -32602


def test_handler_exception_is_visible_tool_error(harness):
    client, h = harness

    async def boom(query, attribution):
        raise RuntimeError("brain auth invalid")

    h.recall = boom
    body = call(client, "recall", {"query": "x"}).json()["result"]
    assert body["isError"] is True
    assert "know call failed" in body["content"][0]["text"]
    assert "brain auth invalid" in body["content"][0]["text"]


def test_save_description_is_user_gated(harness):
    client, _ = harness
    tools = rpc(client, "tools/list").json()["result"]["tools"]
    save = next(t for t in tools if t["name"] == "save")
    desc = save["description"].lower()
    assert "approved" in desc
    assert "without being asked" not in desc
    assert "on your own initiative" in desc


def test_summary_tool_listed_and_dispatched():
    from mcp_endpoint import TOOLS, call_tool
    assert any(t["name"] == "summary" for t in TOOLS)

    class H:
        async def summary(self):
            return "the summary"
    out = asyncio.run(call_tool("summary", {}, "alice", H()))
    assert out == "the summary"


def test_confirm_tool_requires_id_and_dispatches():
    from mcp_endpoint import TOOLS, ToolError, call_tool
    assert any(t["name"] == "confirm" for t in TOOLS)

    class H:
        async def confirm(self, ident, attribution):
            return f"confirmed {ident} by {attribution}"
    out = asyncio.run(call_tool("confirm", {"id": "database"}, "joe", H()))
    assert out == "confirmed database by joe"
    with pytest.raises(ToolError):
        asyncio.run(call_tool("confirm", {}, "joe", H()))
