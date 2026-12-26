"""What requests carry. Every text has a limit, so that one person cannot fill the storage or keep the server busy."""

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

MAX_REQUEST = 16_000_000  # bytes; the largest is a plan or a recording

LongText = Annotated[str, Field(max_length=100_000)]
FileText = Annotated[str, Field(max_length=MAX_REQUEST)]


class Body(BaseModel):
    """The base of every request. A field that holds more than a few pages says so: LongText or FileText."""

    model_config = ConfigDict(str_max_length=5_000)


class RequestLimit:
    """Refuses a request that is too large, also when it does not say its size."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        too_large = JSONResponse({"detail": "This is too large. At most 15 MB can be sent in one go."}, status_code=413)
        said = dict(scope["headers"]).get(b"content-length", b"")
        if said.isdigit() and int(said) > MAX_REQUEST:
            return await too_large(scope, receive, send)
        got, answered = 0, False

        async def counted() -> Any:
            nonlocal got, answered
            message = await receive()
            got += len(message.get("body", b""))
            if got > MAX_REQUEST and not answered:
                answered = True
                await too_large(scope, receive, send)
            return {"type": "http.disconnect"} if answered else message

        async def once(message: Any) -> None:
            if not answered:
                await send(message)

        await self.app(scope, counted, once)
