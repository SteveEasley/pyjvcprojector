"""Tests for device module."""

import asyncio
from collections.abc import Callable
import errno
from hashlib import sha256
import socket
from unittest.mock import AsyncMock, call, patch

import pytest

from jvcprojector import command
from jvcprojector.command.command import CS20191
from jvcprojector.device import (
    AUTH_SALT,
    HEAD_ACK,
    HEAD_OP,
    HEAD_REF,
    HEAD_RES,
    PJACK,
    PJNAK,
    PJNG,
    PJOK,
    PJREQ,
    Device,
)
from jvcprojector.error import (
    JvcProjectorCommandError,
    JvcProjectorConnectionError,
    JvcProjectorError,
    JvcProjectorReadWriteTimeoutError,
    JvcProjectorTimeoutError,
)

from . import IP, PORT, TIMEOUT, cc


@pytest.mark.asyncio
async def test_send_ref(conn: AsyncMock):
    """Test send reference command succeeds."""
    conn.readline.side_effect = [
        cc(HEAD_ACK, command.Power.code),
        cc(HEAD_RES, command.Power.code + "1"),
    ]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    await dev.send(cmd)
    await dev.disconnect()
    assert cmd.ack
    assert cmd.ref_value == command.Power.ON
    conn.connect.assert_called_once()
    conn.write.assert_has_calls([call(PJREQ), call(cc(HEAD_REF, command.Power.code))])


@pytest.mark.asyncio
async def test_send_op(conn: AsyncMock):
    """Test send operation command succeeds."""
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    await dev.send(cmd)
    await dev.disconnect()
    assert cmd.ack
    assert cmd.ref_value is None
    conn.connect.assert_called_once()
    conn.write.assert_has_calls(
        [call(PJREQ), call(cc(HEAD_OP, f"{command.Power.code}1"))]
    )


@pytest.mark.asyncio
async def test_send_with_password(conn: AsyncMock):
    """Test send with 10 character password succeeds."""
    dev = Device(IP, PORT, TIMEOUT, "passwd7890")
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    await dev.send(cmd)
    await dev.disconnect()
    conn.write.assert_has_calls(
        [
            call(PJREQ + b"_passwd7890\x00\x00\x00\x00\x00\x00"),
            call(cc(HEAD_OP, f"{command.Power.code}1")),
        ]
    )


@pytest.mark.asyncio
async def test_send_with_password_sha256(conn: AsyncMock):
    """Test send with a projector requiring sha256 hashing."""
    conn.read.side_effect = [PJOK, PJNAK, PJACK]
    dev = Device(IP, PORT, TIMEOUT, "passwd78901")
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    await dev.send(cmd)
    await dev.disconnect()
    auth = sha256(f"passwd78901{AUTH_SALT}".encode()).hexdigest().encode()
    conn.write.assert_has_calls(
        [call(PJREQ + b"_" + auth), call(cc(HEAD_OP, f"{command.Power.code}1"))]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("conn", [{"raise_on_connect": 1}], indirect=True)
async def test_connection_refused_retry(conn: AsyncMock):
    """Test connection refused results in retry."""
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    await dev.send(cmd)
    await dev.disconnect()
    assert cmd.ack
    assert conn.connect.call_count == 2
    conn.write.assert_has_calls(
        [call(PJREQ), call(cc(HEAD_OP, f"{command.Power.code}1"))]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        OSError(errno.ENETUNREACH, "Network is unreachable"),
        OSError(errno.EHOSTUNREACH, "No route to host"),
        socket.gaierror(socket.EAI_NONAME, "Name or service not known"),
        ConnectionResetError,
    ],
)
async def test_connect_os_error(conn: AsyncMock, error: OSError | type[OSError]):
    """Test a failed connect raises a connection error without retrying."""
    conn.connect.side_effect = error
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    with pytest.raises(JvcProjectorConnectionError):
        await dev.send(cmd)
    conn.connect.assert_called_once()
    conn.disconnect.assert_called_once()
    assert not cmd.ack


@pytest.mark.asyncio
async def test_connect_timeout_retry(conn: AsyncMock):
    """Test a connect timeout is retried rather than raised as a connection error."""
    conn.connect.side_effect = [TimeoutError, None]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    await dev.send(cmd)
    await dev.disconnect()
    assert cmd.ack
    assert conn.connect.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reads",
    [[TimeoutError], [PJOK, TimeoutError]],
    ids=["init", "ack"],
)
async def test_handshake_timeout(conn: AsyncMock, reads: list):
    """Test a handshake timeout raises a timeout error, not a connection error."""
    conn.read.side_effect = reads
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    with pytest.raises(JvcProjectorTimeoutError):
        await dev.send(cmd)
    conn.disconnect.assert_called_once()


@pytest.mark.asyncio
async def test_handshake_closed(conn: AsyncMock):
    """Test the projector closing the connection raises a connection error."""
    conn.read.side_effect = ConnectionError("Connection closed by projector")
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    with pytest.raises(JvcProjectorConnectionError):
        await dev.send(cmd)
    conn.disconnect.assert_called_once()


@pytest.mark.asyncio
async def test_send_os_error(conn: AsyncMock):
    """Test a connection dropped mid-command raises a connection error."""
    conn.write.side_effect = [None, BrokenPipeError]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    with pytest.raises(JvcProjectorConnectionError):
        await dev.send(cmd)
    conn.disconnect.assert_called_once()
    assert not cmd.ack


@pytest.mark.asyncio
async def test_connection_busy_retry(conn: AsyncMock):
    """Test handshake busy results in retry."""
    conn.read.side_effect = [PJNG, PJOK, PJACK]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    await dev.send(cmd)
    await dev.disconnect()
    assert conn.connect.call_count == 2
    conn.write.assert_has_calls(
        [call(PJREQ), call(cc(HEAD_OP, f"{command.Power.code}1"))]
    )


@pytest.mark.asyncio
async def test_connection_bad_handshake_error(conn: AsyncMock):
    """Test bad handshake results in error."""
    conn.read.side_effect = [b"BAD"]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    with pytest.raises(JvcProjectorError):
        await dev.send(cmd)
    conn.connect.assert_called_once()
    assert not cmd.ack


@pytest.mark.asyncio
async def test_send_op_bad_ack_error(conn: AsyncMock):
    """Test send operation with bad ack results in error."""
    conn.readline.side_effect = [cc(HEAD_ACK, "ZZ")]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    with pytest.raises(JvcProjectorError):
        await dev.send(cmd)
    conn.connect.assert_called_once()
    assert not cmd.ack


@pytest.mark.asyncio
async def test_send_ref_bad_ack_error(conn: AsyncMock):
    """Test send reference with bad ack results in error."""
    conn.readline.side_effect = [cc(HEAD_ACK, command.Power.code), cc(HEAD_RES, "ZZ1")]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    with pytest.raises(JvcProjectorError):
        await dev.send(cmd)
    conn.connect.assert_called_once()
    assert not cmd.ack


@pytest.mark.asyncio
async def test_send_ref_ack_header_response(conn: AsyncMock):
    """Test reference response with an ack header is accepted."""
    # Mimic the X30 IFSV reply: \x06\x89\x01IF28-056\n
    conn.readline.side_effect = [cc(HEAD_ACK, "IF"), cc(HEAD_ACK, "IF28-056")]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Version(CS20191)
    await dev.send(cmd)
    await dev.disconnect()
    assert cmd.ack
    assert cmd.ref_value == "28-056"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        pytest.param(cc(HEAD_ACK, "IF"), id="duplicated_ack"),
        pytest.param(cc(HEAD_ACK, "PW28-056"), id="wrong_code"),
    ],
)
async def test_send_ref_ack_header_response_error(conn: AsyncMock, response: bytes):
    """Test invalid reference responses with an ack header raise an error."""
    conn.readline.side_effect = [cc(HEAD_ACK, "IF"), response]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Version(CS20191)
    with pytest.raises(JvcProjectorError) as exc:
        await dev.send(cmd)
    assert not isinstance(exc.value, JvcProjectorCommandError)
    conn.disconnect.assert_called_once()
    assert not cmd.ack


@pytest.mark.asyncio
async def test_send_ref_unmapped_value_raises_command_error(conn: AsyncMock):
    """Unmapped response values raise JvcProjectorCommandError."""
    conn.readline.side_effect = [
        cc(HEAD_ACK, command.Power.code),
        cc(HEAD_RES, command.Power.code + " "),
    ]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    with pytest.raises(JvcProjectorCommandError):
        await dev.send(cmd)
    # Command errors leave the connection intact for reuse.
    conn.disconnect.assert_not_called()


@pytest.mark.asyncio
async def test_send_ref_invalid_utf8_raises_command_error(conn: AsyncMock):
    """Responses with non-UTF-8 bytes raise JvcProjectorCommandError."""
    # Mimic the malformed X35 INML reply: @\x89\x01IN\xff\n
    conn.readline.side_effect = [
        cc(HEAD_ACK, command.InstallationMode.code),
        HEAD_RES + b"IN\xff\n",
    ]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.InstallationMode(CS20191)
    with pytest.raises(JvcProjectorCommandError):
        await dev.send(cmd)
    conn.disconnect.assert_not_called()


@pytest.mark.asyncio
async def test_send_timeout_disconnects_immediately(conn: AsyncMock):
    """Timeouts must drop the connection so the next command is clean."""
    conn.readline.side_effect = asyncio.TimeoutError
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    with pytest.raises(JvcProjectorReadWriteTimeoutError):
        await dev.send(cmd)
    conn.disconnect.assert_called_once()


@pytest.mark.asyncio
async def test_send_command_error_keeps_connection(conn: AsyncMock):
    """Command-level errors should keep the connection (via keepalive)."""
    conn.readline.side_effect = [
        cc(HEAD_ACK, command.Power.code),
        cc(HEAD_RES, command.Power.code + " "),
    ]
    dev = Device(IP, PORT, TIMEOUT, None)
    cmd = command.Power(CS20191)
    with pytest.raises(JvcProjectorCommandError):
        await dev.send(cmd)
    # Immediate disconnect is reserved for connection-level failures.
    conn.disconnect.assert_not_called()


@pytest.fixture(name="clock")
def fixture_clock(conn: AsyncMock):
    """Fake the device clock and record sleeps; each command takes 0.3 s on the wire."""
    now = [1000.0]

    def write(data: bytes) -> None:
        if data.startswith((HEAD_OP, HEAD_REF)):
            now[0] += 0.3

    conn.write.side_effect = write

    with (
        patch("jvcprojector.device.time", side_effect=lambda: now[0]),
        patch("jvcprojector.device.asyncio", wraps=asyncio) as aio,
    ):
        aio.sleep = AsyncMock()
        yield now, aio.sleep


def _ref() -> command.Power:
    return command.Power(CS20191)


def _op() -> command.Power:
    cmd = command.Power(CS20191)
    cmd.op_value = command.Power.ON
    return cmd


def _replies(*is_op: bool) -> list[bytes]:
    replies: list[bytes] = []
    for op in is_op:
        replies.append(cc(HEAD_ACK, command.Power.code))
        if not op:
            replies.append(cc(HEAD_RES, command.Power.code + "1"))
    return replies


@pytest.mark.asyncio
@pytest.mark.parametrize(("first_is_op", "expected"), [(True, 0.5), (False, 0.1)])
async def test_throttle_counts_from_completion(
    conn: AsyncMock,
    clock: tuple[list[float], AsyncMock],
    first_is_op: bool,
    expected: float,
):
    """The next command waits after the previous one finished, not started."""
    _, sleep = clock
    conn.readline.side_effect = _replies(first_is_op, False)
    dev = Device(IP, PORT, TIMEOUT, None)
    await dev.send(_op() if first_is_op else command.Power(CS20191))
    sleep.reset_mock()

    await dev.send(command.Power(CS20191))

    assert sleep.call_args_list[0] == call(pytest.approx(expected))


@pytest.mark.asyncio
@pytest.mark.parametrize("first_is_op", [True, False])
async def test_throttle_expired_does_not_wait(
    conn: AsyncMock, clock: tuple[list[float], AsyncMock], first_is_op: bool
):
    """A command sent after the throttle window passed is not delayed."""
    now, sleep = clock
    conn.readline.side_effect = _replies(first_is_op, False)
    dev = Device(IP, PORT, TIMEOUT, None)
    await dev.send(_op() if first_is_op else command.Power(CS20191))
    now[0] += 10
    sleep.reset_mock()

    await dev.send(command.Power(CS20191))

    sleep.assert_not_called()


@pytest.mark.asyncio
async def test_first_send_does_not_wait(
    conn: AsyncMock, clock: tuple[list[float], AsyncMock]
):
    """The first command on a new device is not throttled."""
    _, sleep = clock
    conn.readline.side_effect = _replies(False)
    dev = Device(IP, PORT, TIMEOUT, None)

    await dev.send(command.Power(CS20191))

    sleep.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first", "replies", "error", "sleeps"),
    [
        pytest.param(
            _op,
            [TimeoutError],
            JvcProjectorReadWriteTimeoutError,
            [0.45],
            id="timeout",
        ),
        pytest.param(
            _ref,
            [cc(HEAD_ACK, command.Power.code), cc(HEAD_RES, command.Power.code + " ")],
            JvcProjectorCommandError,
            [],
            id="command",
        ),
        pytest.param(
            _op,
            [ConnectionResetError],
            JvcProjectorConnectionError,
            [0.45],
            id="os",
        ),
    ],
)
async def test_throttle_not_set_by_failed_command(
    conn: AsyncMock,
    clock: tuple[list[float], AsyncMock],
    first: Callable[[], command.Power],
    replies: list,
    error: type[JvcProjectorError],
    sleeps: list[float],
):
    """A failed command does not delay the next one.

    The only sleep left is the connect throttle on reconnecting after the failure.
    """
    _, sleep = clock
    conn.read.side_effect = [PJOK, PJACK, PJOK, PJACK]
    conn.readline.side_effect = [*replies, *_replies(False)]
    dev = Device(IP, PORT, TIMEOUT, None)
    with pytest.raises(error):
        await dev.send(first())
    sleep.reset_mock()

    await dev.send(command.Power(CS20191))

    assert [c.args[0] for c in sleep.call_args_list] == pytest.approx(sleeps)
