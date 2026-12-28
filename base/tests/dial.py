"""A line to the Khubin of a test."""
import asyncio
import sys

from khubin import host


async def dial():
    """The channel as it is, without the `khubin` command: (reader, writer)."""
    if sys.platform != "win32":
        from khubin.host.unix import SOCKET
        return await asyncio.open_unix_connection(str(host.runtime_dir() / SOCKET))
    from khubin.host.win import pipe
    loop, reader = asyncio.get_running_loop(), asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    transport, _ = await loop.create_pipe_connection(lambda: protocol, pipe())
    return reader, asyncio.StreamWriter(transport, protocol, reader, loop)
