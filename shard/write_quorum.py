import asyncio
import os
import time

import httpx

from observability.tracing import traced_client


async def follower_ack(client, url, sequence):
    try:
        response = await client.get(url + "/internal/replication/status")
        response.raise_for_status()
        state = response.json()

        if (
            state["role"] == "follower"
            and type(state["last_offset"]) is int
            and state["last_offset"] >= sequence
        ):
            return state["replica_id"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass

    return None


async def wait_for_write_quorum(sequence, leader_id, writes, urls, timeout):
    if writes == 1:
        return True

    deadline = time.monotonic() + timeout
    urls = list(dict.fromkeys(url.rstrip("/") for url in urls))

    async with traced_client(timeout=0.5, trust_env=False) as client:
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()

            try:
                results = await asyncio.wait_for(
                    asyncio.gather(*(follower_ack(client, url, sequence) for url in urls)),
                    timeout=max(0.001, remaining),
                )
            except asyncio.TimeoutError:
                return False

            acknowledged = {item for item in results if item and item != leader_id}

            if 1 + len(acknowledged) >= writes:
                return True

            await asyncio.sleep(min(0.05, max(0, deadline - time.monotonic())))

    return False


def write_settings():
    writes = int(os.getenv("WRITE_QUORUM", "1"))
    timeout = float(os.getenv("WRITE_QUORUM_TIMEOUT", "2.5"))
    urls = [url.strip() for url in os.getenv("FOLLOWER_URLS", "").split(",") if url.strip()]

    if not 1 <= writes <= 3 or not 0 < timeout <= 4:
        raise ValueError("Invalid write quorum settings")

    if len(set(urls)) < writes - 1:
        raise ValueError("Insufficient configured follower URLs")

    return writes, urls, timeout
