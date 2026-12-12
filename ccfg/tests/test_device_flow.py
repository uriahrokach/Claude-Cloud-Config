import httpx
import pytest
import respx
from ccfg.oidc import DeviceCode, LoginError, poll_device_flow

TOKEN_ENDPOINT = "http://idp.test/token"
CODE = DeviceCode("dev", "ABCD-EFGH", "http://idp.test/device", None, interval=1, expires_in=60)


@respx.mock
def test_polls_until_authorized():
    respx.post(TOKEN_ENDPOINT).mock(
        side_effect=[
            httpx.Response(400, json={"error": "authorization_pending"}),
            httpx.Response(400, json={"error": "slow_down"}),
            httpx.Response(
                200, json={"access_token": "a.eyJzdWIiOiJib2IifQ.s", "refresh_token": "r"}
            ),
        ]
    )
    waits = []
    with httpx.Client() as client:
        tokens = poll_device_flow(
            client, code=CODE, token_endpoint=TOKEN_ENDPOINT, client_id="ccfg", sleep=waits.append
        )
    assert tokens.refresh_token == "r"
    assert tokens.username == "bob"
    assert waits == [1, 1, 6]


@respx.mock
def test_denied_login_raises():
    respx.post(TOKEN_ENDPOINT).respond(400, json={"error": "access_denied"})
    with httpx.Client() as client, pytest.raises(LoginError, match="access_denied"):
        poll_device_flow(
            client, code=CODE, token_endpoint=TOKEN_ENDPOINT, client_id="ccfg", sleep=lambda _: None
        )
