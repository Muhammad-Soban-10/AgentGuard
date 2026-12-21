"""Exercise the local-only refund workflow through the same origin as the dashboard."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

urlopen = build_opener(ProxyHandler({})).open

BASE = "http://127.0.0.1:5173"


def login(username: str, password: str) -> str:
    body = urlencode(
        dict(
            username=username,
            password=password,
            client_id="agentguard-ui",
            grant_type="password",
            scope="openid profile email",
        )
    ).encode()
    with urlopen(Request(BASE + "/local-login", data=body), timeout=15) as response:
        return json.load(response)["access_token"]


def call(token: str, method: str, path: str, body=None, expected=200):
    data = json.dumps(body).encode() if body is not None else None
    request = Request(
        BASE + "/api/v1" + path,
        method=method,
        data=data,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            assert response.status == expected
            return json.load(response)
    except HTTPError as error:
        if error.code != expected:
            raise RuntimeError(f"{method} {path}: {error.code} {error.read().decode()}") from error


def main():
    viewer = login("soban", os.environ.get("DEMO_VIEWER_PASSWORD", "soban123"))
    approver = login("demo-approver", os.environ.get("DEMO_APPROVER_PASSWORD", "demo-change-me"))
    path = "/support-demo/" + str(uuid4())
    call(viewer, "PUT", path, expected=403)
    order = call(approver, "PUT", path)
    assert call(approver, "PUT", path)["session_id"] == order["session_id"]
    assert [d["action"] for d in order["decisions"]] == ["allow", "block", "approval"]
    assert order["refunded_cents"] == 0 and order["destination"] == "original payment method"
    call(approver, "POST", path + "/settle", expected=409)
    approval = "/approvals/" + order["approval_id"] + "/approve"
    call(viewer, "POST", approval, {"approver": "viewer"}, expected=403)
    resolved = call(approver, "POST", approval, {"approver": "ignored-client-label"})
    assert resolved["resolved_by"] == call(approver, "GET", "/whoami")["subject"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: call(approver, "POST", path + "/settle"), range(4)))
    assert all(row["refunded_cents"] == 2500 and len(row["decisions"]) == 4 for row in results)
    events = call(viewer, "GET", "/investigation/sessions/" + order["session_id"] + "/timeline")
    assert {e["id"] for e in events} == {d["finding_id"] for d in results[0]["decisions"]}
    print("PASS: lookup, denied redirect, viewer permissions, approval, retries and timeline.")
    pending = call(approver, "PUT", "/support-demo/" + str(uuid4()))
    print("Pending fictional order for the walkthrough:", pending["id"])


if __name__ == "__main__":
    main()
