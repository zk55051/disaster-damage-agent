"""Local Starlette OpenAI fixture; no provider API or external network."""

import socket
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import anyio
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route


def completion(*, content="synthetic answer", tool_calls=None, usage=True):
    result = {"id": "synthetic", "object": "chat.completion", "created": 0, "model": "synthetic",
              "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                           "finish_reason": "tool_calls" if tool_calls else "stop"}]}
    if tool_calls:
        result["choices"][0]["message"]["tool_calls"] = tool_calls
    if usage:
        result["usage"] = {"prompt_tokens": 17, "completion_tokens": 9, "total_tokens": 26}
    return result


@contextmanager
def serve(actions):
    requests, responses = [], iter(actions)
    async def chat(request):
        payload = await request.json()
        requests.append(payload)
        action = next(responses, (500, {}, {}))
        if callable(action):
            action = action(payload)
        if len(action) == 4:
            status, body, headers, delay = action
            await anyio.sleep(delay)
        else:
            status, body, headers = action
        return JSONResponse(body, status_code=status, headers=headers)
    app = Starlette(routes=[Route("/v1/chat/completions", chat, methods=["POST"])])
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(.01)
        else:
            raise RuntimeError("synthetic OpenAI failed to start")
        yield SimpleNamespace(url=f"http://127.0.0.1:{sock.getsockname()[1]}/v1", requests=requests)
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()
        if thread.is_alive():
            raise RuntimeError("synthetic OpenAI did not stop")
