"""N04 probe URL boundary: loopback HTTP or the configured public HTTPS origin only."""

import pytest

from ddagent.ops.probe_runtime import endpoint, probe_runtime

PUBLIC = "https://mcp.example.invalid"
TOKEN = "probe-token-" + "q" * 40


def test_documented_get_wait_option():
    from ddagent.cli import build_parser

    args = build_parser().parse_args(["mcp", "probe-runtime", "--url", PUBLIC + "/mcp", "--get-wait-s", "3"])
    assert args.get_wait == 3


@pytest.mark.parametrize("url", ["http://127.0.0.1:8080/mcp", "http://localhost:9/mcp", "http://[::1]:8080/mcp",
                                 PUBLIC + "/mcp", PUBLIC + ":443/mcp"])
def test_allowed(url):
    assert endpoint(url, PUBLIC) == url


@pytest.mark.parametrize("url", ["http://mcp.example.invalid/mcp", "https://other.invalid/mcp", PUBLIC + ":8443/mcp",
                                 PUBLIC, PUBLIC + "/", PUBLIC + "/mcp/", PUBLIC + "/mcp?token=x", PUBLIC + "/mcp#f",
                                 "https://user:pw@mcp.example.invalid/mcp", "http://10.0.0.5:8080/mcp",
                                 PUBLIC + "/mcp\n", "ftp://127.0.0.1/mcp"])
def test_rejected(url):
    with pytest.raises(ValueError):
        endpoint(url, PUBLIC)


def test_https_needs_a_configured_https_origin():
    with pytest.raises(ValueError):
        endpoint(PUBLIC + "/mcp", "http://127.0.0.1:8080")


@pytest.mark.anyio
@pytest.mark.parametrize("kwargs", [{"token": "short"}, {"pool": 0}, {"pool": True}, {"pool": 17},
                                    {"expected_tools": []}, {"expected_tools": ["a", "a"]},
                                    {"get_wait_s": 0}, {"max_total_s": float("nan")}])
async def test_invalid_arguments_send_nothing(kwargs):
    def fail(request):
        raise AssertionError("no request expected")
    import httpx
    options = {"public_base_url": PUBLIC, "token": TOKEN, "expected_tools": ["a"],
               "transport": httpx.MockTransport(fail), **kwargs}
    with pytest.raises(ValueError):
        await probe_runtime(PUBLIC + "/mcp", **options)
