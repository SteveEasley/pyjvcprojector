"""Tests for projector module."""

from unittest.mock import AsyncMock

import pytest

from jvcprojector import command
from jvcprojector.error import JvcProjectorError
from jvcprojector.projector import JvcProjector

from . import IP, PORT

# pylint: disable=unused-argument


@pytest.mark.asyncio
async def test_init(dev: AsyncMock):
    """Test init succeeds."""
    p = JvcProjector(IP, port=PORT)
    assert p.host == IP
    assert p.port == PORT
    with pytest.raises(JvcProjectorError):
        assert p.model
    with pytest.raises(JvcProjectorError):
        assert p.spec


@pytest.mark.asyncio
async def test_connect(dev: AsyncMock):
    """Test connect succeeds."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()
    assert p.host == IP
    await p.disconnect()
    assert dev.disconnect.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("dev", [{command.ModelName: "ABCD"}], indirect=True)
async def test_connect_unknown_model(dev: AsyncMock):
    """Test connect with an unknown model succeeds."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()
    assert p.host == IP
    assert p.model == "ABCD"
    assert p.spec == "UNKNOWN"
    await p.disconnect()


@pytest.mark.asyncio
@pytest.mark.parametrize("dev", [{command.ModelName: "B2A9"}], indirect=True)
async def test_connect_partial_model_match(dev: AsyncMock):
    """Test connect with a partial model match succeeds."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()
    assert p.host == IP
    assert p.model == "B2A9"
    assert p.spec == "CS20191-B2A3"
    await p.disconnect()


@pytest.mark.asyncio
async def test_get(dev: AsyncMock):
    """Test get method."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()

    # succeeds
    assert await p.get(command.Power) == command.Power.ON
    assert await p.get("Power") == command.Power.ON
    assert await p.get("PW") == command.Power.ON

    # fails
    with pytest.raises(JvcProjectorError):
        await p.get("BAD")
    with pytest.raises(JvcProjectorError):
        await p.get(command.EShift)


@pytest.mark.asyncio
async def test_set(dev: AsyncMock):
    """Test set method."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()

    # succeeds
    await p.set(command.Input, command.Input.HDMI1)
    await p.set("Input", command.Input.HDMI1)
    await p.set("IP", command.Input.HDMI1)

    # fails
    with pytest.raises(JvcProjectorError):
        await p.set(command.Power, "bad")
    with pytest.raises(JvcProjectorError):
        await p.set("BAD", "")
    with pytest.raises(JvcProjectorError):
        await p.set(command.EShift, command.EShift.ON)


@pytest.mark.asyncio
async def test_set_other_command_sends_no_reference(dev: AsyncMock):
    """Test set on a non-power command sends only the operation."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()
    dev.send.reset_mock()

    await p.set(command.Input, command.Input.HDMI1)

    assert [(c.args[0].code, c.args[0].is_op) for c in dev.send.call_args_list] == [
        (command.Input.code, True)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dev", "value", "op_sent"),
    [
        pytest.param({command.Power: "0"}, command.Power.ON, True, id="standby-on"),
        pytest.param({command.Power: "0"}, command.Power.OFF, False, id="standby-off"),
        pytest.param({command.Power: "1"}, command.Power.ON, False, id="on-on"),
        pytest.param({command.Power: "1"}, command.Power.OFF, True, id="on-off"),
        pytest.param({command.Power: "2"}, command.Power.ON, True, id="cooling-on"),
        pytest.param({command.Power: "2"}, command.Power.OFF, False, id="cooling-off"),
        pytest.param({command.Power: "3"}, command.Power.ON, False, id="warming-on"),
        pytest.param({command.Power: "3"}, command.Power.OFF, True, id="warming-off"),
        pytest.param({command.Power: "4"}, command.Power.ON, True, id="error-on"),
        pytest.param({command.Power: "4"}, command.Power.OFF, True, id="error-off"),
    ],
    indirect=["dev"],
)
async def test_set_power(dev: AsyncMock, value: str, op_sent: bool):
    """Test set power skips the operation when already at or heading to the target."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()
    dev.send.reset_mock()

    await p.set(command.Power, value)

    expected = [(command.Power.code, False)]
    if op_sent:
        expected.append((command.Power.code, True))
    assert [(c.args[0].code, c.args[0].is_op) for c in dev.send.call_args_list] == (
        expected
    )


@pytest.mark.asyncio
async def test_set_power_invalid_sends_nothing(dev: AsyncMock):
    """Test set power with an invalid value fails before any projector traffic."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()
    dev.send.reset_mock()

    with pytest.raises(JvcProjectorError):
        await p.set(command.Power, "bad")

    dev.send.assert_not_called()


@pytest.mark.asyncio
async def test_supports(dev: AsyncMock):
    """Test support method."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()

    # succeeds
    assert p.supports(command.Power)
    assert p.supports(command.ColorProfile)

    # fails
    assert not p.supports(command.LaserPower)
    with pytest.raises(JvcProjectorError):
        p.supports("BAD")


@pytest.mark.asyncio
async def test_describe(dev: AsyncMock):
    """Test describe method."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()

    # succeeds
    info = p.describe(command.Power)
    assert info["name"] == "Power"
    assert info["code"] == "PW"
    assert info["reference"] is True
    assert info["operation"] is True
    assert info["category"] == "System"
    assert info["parameter"]["read"]["0"] == "standby"
    assert info["parameter"]["read"]["1"] == "on"
    assert info["parameter"]["write"]["0"] == "off"
    assert info["parameter"]["write"]["1"] == "on"

    # fails
    with pytest.raises(JvcProjectorError):
        p.describe(command.LaserPower)
    with pytest.raises(JvcProjectorError):
        p.describe("BAD")


@pytest.mark.asyncio
@pytest.mark.parametrize("dev", [{command.ModelName: "B2A3"}], indirect=True)
async def test_capabilities(dev: AsyncMock):
    """Test describe method."""
    p = JvcProjector(IP, port=PORT)
    await p.connect()

    caps = p.capabilities()
    assert "Power" in caps
    assert "ColorProfile" in caps
    assert "03" in caps["ColorProfile"]["parameter"]["read"]
    assert "01" not in caps["ColorProfile"]["parameter"]["read"]
    assert "LaserPower" not in caps
