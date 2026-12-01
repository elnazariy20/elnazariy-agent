from unittest.mock import MagicMock

from elnazariy.server.app import quiet_connection_reset


def test_connection_reset_is_swallowed():
    loop = MagicMock()
    e = ConnectionResetError(10054, "forcibly closed")
    quiet_connection_reset(loop, {"message": "Exception in callback", "exception": e})
    loop.default_exception_handler.assert_not_called()


def test_winerror_10053_is_swallowed():
    loop = MagicMock()
    e = ConnectionAbortedError()
    e.winerror = 10053
    quiet_connection_reset(loop, {"exception": e})
    loop.default_exception_handler.assert_not_called()


def test_other_errors_go_to_default_handler():
    loop = MagicMock()
    ctx = {"message": "x", "exception": ValueError("boom")}
    quiet_connection_reset(loop, ctx)
    loop.default_exception_handler.assert_called_once_with(ctx)
    ctx2 = {"message": "no exception"}
    quiet_connection_reset(loop, ctx2)
    loop.default_exception_handler.assert_called_with(ctx2)


def test_lifespan_installs_handler(settings, tmp_path):
    import asyncio

    from elnazariy.server.app import create_app
    from elnazariy.store import SessionStore

    app = create_app(settings, SessionStore(tmp_path / "t.db"), lambda *a, **k: None)
    inner = app
    while not hasattr(inner, "router"):  # GuardMiddleware ichidagi FastAPI ilovasi
        inner = inner.app

    async def go():
        async with inner.router.lifespan_context(inner):
            return asyncio.get_running_loop().get_exception_handler()

    assert asyncio.run(go()) is quiet_connection_reset
