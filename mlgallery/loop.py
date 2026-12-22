"""The event loop the Gallery serves on.

Windows reports a connection dropped at the wrong moment (a phone going to sleep, a browser closing) as an error of
accepting it, and asyncio's own loop then closes the port for good: the Gallery would answer nobody until it's
restarted. This one goes on accepting.
"""
from __future__ import annotations

import asyncio

AT_ONCE = 5000  # errors in a row before it waits a moment between tries (a port that only gives errors: not a busy loop)


def new_loop() -> asyncio.AbstractEventLoop:
    loop = asyncio.new_event_loop()
    accept = getattr(getattr(loop, "_proactor", None), "accept", None)
    if accept is None:  # (not Windows' own loop: the others go on by themselves)
        return loop

    def accept_on(sock):
        out, failed = loop.create_future(), 0

        def again():
            nonlocal failed
            if out.done():
                return
            try:
                f = accept(sock)
            except OSError as ex:  # (the port itself is no good: said, as before)
                out.set_exception(ex)
                return
            out.add_done_callback(lambda o: f.cancel() if o.cancelled() and not f.done() else None)
            f.add_done_callback(done)

        def done(f):
            nonlocal failed
            if out.done():
                if not f.cancelled() and not f.exception():
                    f.result()[0].close()  # (came as the port was closed)
            elif f.cancelled():
                out.cancel()
            elif isinstance(f.exception(), OSError) and sock.fileno() != -1:
                failed += 1
                loop.call_later(0 if failed < AT_ONCE else 0.05, again)
            elif f.exception():
                out.set_exception(f.exception())
            else:
                out.set_result(f.result())
        again()
        return out
    loop._proactor.accept = accept_on
    return loop
