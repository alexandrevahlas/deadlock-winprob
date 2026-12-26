"""What the server sends to an overlay that connects in the middle of a game: a refresh in OBS, a short drop."""

import asyncio
import json

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from deadlock_winprob.delivery import StreamSettings
from deadlock_winprob.stream_server import StreamServer, static_page

REJUV = {
    "type": "rejuv",
    "t_s": 590,
    "claimed_by": 1,
    "window_end_s": 770,
    "buffs": [None, {"window_end_s": 770, "revives_left": 3}],
}
CARD = {"type": "swing", "id": "swing-595-fight", "t_s": 595, "on_air": True}
END = {"type": "end", "winner": 0}


def tick(t_s: int) -> dict:
    return {"type": "tick", "t_s": t_s, "p_team0": 0.6}


def shown_to_a_late_overlay(*messages: dict, delay_s: float = 0, then: tuple[dict, ...] = ()) -> list[dict]:
    """What an overlay gets after its settings when it connects once these messages were published. Those
    in `then` are published after it connected."""

    async def go():
        server = StreamServer(StreamSettings(delay_s=delay_s))
        async with serve(server.handler, "127.0.0.1", 0, process_request=static_page) as listening:
            url = f"ws://127.0.0.1:{listening.sockets[0].getsockname()[1]}/overlay"
            releasing = asyncio.create_task(server.release_loop())
            async with connect(url) as first:
                for message in messages:
                    server.publish(message)
                if not delay_s:  # wait until all of it is on stream
                    while json.loads(await first.recv()) != messages[-1]:
                        pass
                async with connect(url) as late:
                    assert json.loads(await late.recv())["type"] == "pages"
                    seen = [json.loads(await late.recv())]
                    for message in then:
                        server.publish(message)
                    while then and seen[-1] != then[-1]:
                        seen.append(json.loads(await late.recv()))
                    try:
                        while True:
                            seen.append(json.loads(await asyncio.wait_for(late.recv(), 0.5)))
                    except TimeoutError:
                        pass
            releasing.cancel()
        assert seen[0]["type"] == "settings"
        return seen[1:]

    return asyncio.run(asyncio.wait_for(go(), 10))


def test_an_overlay_that_connects_late_gets_the_last_second_and_the_rejuv_countdown():
    assert shown_to_a_late_overlay(tick(589), REJUV, tick(590), tick(591)) == [tick(591), REJUV]


def test_nothing_goes_out_before_the_stream_delay():
    assert shown_to_a_late_overlay(tick(590), REJUV, delay_s=60) == []


def test_no_card_of_before_comes_back():
    assert shown_to_a_late_overlay(CARD, tick(596)) == [tick(596)]


def test_a_game_that_is_over_leaves_nothing():
    assert shown_to_a_late_overlay(REJUV, tick(600), END) == []


def test_the_game_goes_on_from_there():
    assert shown_to_a_late_overlay(tick(590), then=(tick(591), END)) == [tick(590), tick(591), END]
