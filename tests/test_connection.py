"""Tests for connection module."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

from jvcprojector.connection import Connection

from . import TIMEOUT


@asynccontextmanager
async def _serve(data: bytes) -> AsyncIterator[Connection]:
    """Yield a connection to a local server that sends data and closes."""

    async def handler(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(data)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    conn = Connection("127.0.0.1", port, TIMEOUT)
    await conn.connect()
    try:
        yield conn
    finally:
        await conn.disconnect()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_read():
    """Test read returns the bytes sent by the projector."""
    async with _serve(b"PJ_OK") as conn:
        assert await conn.read(5) == b"PJ_OK"


@pytest.mark.asyncio
async def test_readline():
    """Test readline returns a full line sent by the projector."""
    async with _serve(b"line\n") as conn:
        assert await conn.readline() == b"line\n"


@pytest.mark.asyncio
async def test_read_closed():
    """Test read raises when the projector closes the connection."""
    async with _serve(b"") as conn:
        with pytest.raises(ConnectionError):
            await conn.read(5)


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [b"", b"partial"])
async def test_readline_closed(data: bytes):
    """Test readline raises when the projector closes the connection mid-line."""
    async with _serve(data) as conn:
        with pytest.raises(ConnectionError):
            await conn.readline()
