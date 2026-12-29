"""Disposable loopback proxy for Blog B. Hold both directions without TCP reset."""
import asyncio
from pathlib import Path
import sys

HOST = '127.0.0.1'
control = Path('control')


async def main(port, redis_port):
    forwarding = asyncio.Event()
    forwarding.set()

    async def pipe(reader, writer):
        while chunk := await reader.read(65536):
            if not forwarding.is_set():
                (control/'redis.held').touch()
            await forwarding.wait()
            writer.write(chunk)
            await writer.drain()

    async def pair(reader, writer):
        streams = [writer]
        tasks = []
        try:
            upstream, out = await asyncio.open_connection(HOST, redis_port)
            streams.append(out)
            tasks = [asyncio.create_task(pipe(reader, out)), asyncio.create_task(pipe(upstream, writer))]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except OSError:
            pass
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for stream in streams:
                stream.close()

    async with await asyncio.start_server(pair, HOST, port):
        while not (control/'redis.hold').exists():
            await asyncio.sleep(.02)
        forwarding.clear()
        (control/'redis.blocked').touch()
        while not (control/'redis.release').exists():
            await asyncio.sleep(.02)
        forwarding.set()
        await asyncio.Future()


if __name__ == '__main__':
    asyncio.run(main(int(sys.argv[1]), int(sys.argv[2])))
