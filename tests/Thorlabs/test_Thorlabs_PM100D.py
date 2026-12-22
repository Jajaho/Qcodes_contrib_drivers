"""Tests of the Thorlabs PM100D driver against its PyVISA-sim model."""

import logging
import math

import pytest
import pyvisa

from qcodes_contrib_drivers.drivers.Thorlabs.PM100D import Thorlab_PM100D

SIM = "qcodes_contrib_drivers.sims:Thorlabs_PM100D.yaml"
ADDRESS = "USB0::0x1313::0x8078::P0000000::INSTR"


@pytest.fixture
def pm100d():
    meter = Thorlab_PM100D("pm100d_sim", ADDRESS, pyvisa_sim_file=SIM)
    yield meter
    meter.close()


@pytest.fixture
def sent(monkeypatch):
    """The messages written from now on, queries included."""
    messages = []
    write = pyvisa.resources.MessageBasedResource.write

    def recording(self, message, *args, **kwargs):
        messages.append(message)
        return write(self, message, *args, **kwargs)

    monkeypatch.setattr(pyvisa.resources.MessageBasedResource, "write", recording)
    return messages


def replies(monkeypatch, **by_command):
    """Replace the replies to single queries; a list is used up reply by reply."""
    ask_raw = Thorlab_PM100D.ask_raw
    table = {cmd.replace("_", ":") + "?": reply for cmd, reply in by_command.items()}

    def ask(self, cmd):
        reply = table.get(cmd)
        if isinstance(reply, list):
            return reply.pop(0)
        return ask_raw(self, cmd) if reply is None else reply

    monkeypatch.setattr(Thorlab_PM100D, "ask_raw", ask)


def test_connect_changes_no_setting_and_does_not_clear(sent, monkeypatch):
    cleared = []
    monkeypatch.setattr(
        Thorlab_PM100D, "device_clear", lambda self: cleared.append(self)
    )
    meter = Thorlab_PM100D("pm100d_connect", ADDRESS, pyvisa_sim_file=SIM)
    try:
        assert sent == [
            "*IDN?",
            "STAT:OPER:PTR 512",
            "STAT:OPER:NTR 0",
            "STAT:OPER?",
            "SYST:ERR?",
        ]
        assert cleared == []
        assert meter.averaging() == 7
    finally:
        meter.close()


def test_a_device_clear_can_be_requested(monkeypatch):
    cleared = []
    monkeypatch.setattr(
        Thorlab_PM100D, "device_clear", lambda self: cleared.append(self)
    )
    meter = Thorlab_PM100D(
        "pm100d_clear", ADDRESS, pyvisa_sim_file=SIM, device_clear=True
    )
    meter.close()
    assert cleared == [meter]


def test_errors_queued_before_the_connect_are_logged(monkeypatch, caplog):
    replies(monkeypatch, SYST_ERR=['-113,"Undefined header"', '+0,"No error"'])
    with caplog.at_level(logging.INFO):
        meter = Thorlab_PM100D("pm100d_errors", ADDRESS, pyvisa_sim_file=SIM)
    meter.close()
    assert "Undefined header" in caplog.text


def test_an_error_queue_that_does_not_empty_ends_the_reads(monkeypatch, caplog):
    replies(monkeypatch, SYST_ERR='-113,"Undefined header"')
    meter = Thorlab_PM100D("pm100d_queue", ADDRESS, pyvisa_sim_file=SIM)
    meter.close()
    assert "error queue not empty" in caplog.text


def test_every_parameter_reads(pm100d):
    assert pm100d.get_idn()["model"] == "PM100D"
    assert pm100d.power() == pytest.approx(1.22970589e-9)
    assert pm100d.wavelength() == pytest.approx(1550e-9)
    assert pm100d.beam_diameter() == pytest.approx(1e-3)
    assert pm100d.attenuation() == 0
    assert pm100d.power_range() == pytest.approx(4.301737e-7)
    assert pm100d.auto_range() is True
    assert pm100d.frequency() == pytest.approx(4.147141)
    assert pm100d.current() == pytest.approx(1.78387971e-10)
    assert pm100d.current_range() == pytest.approx(5.5e-8)
    assert pm100d.zero_value() == 0


@pytest.mark.parametrize(
    ("name", "value", "command"),
    [
        ("averaging", 100, "SENS:AVER:COUN 100"),
        ("wavelength", 780e-9, None),
        ("beam_diameter", 1.5e-3, None),
        ("attenuation", -3, "SENS:CORR -3"),
        ("power_range", 1e-3, "SENS:POW:RANG:UPP 0.001"),
        ("auto_range", False, "SENS:POW:RANG:AUTO 0"),
    ],
)
def test_a_set_value_reads_back(pm100d, sent, name, value, command):
    parameter = pm100d.parameters[name]
    parameter(value)
    if command is not None:
        assert sent == [command]
    assert parameter.get() == pytest.approx(value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("averaging", 0),
        ("averaging", 1.5),
        ("wavelength", 100e-9),
        ("beam_diameter", -1e-3),
        ("attenuation", 61),
    ],
)
def test_invalid_values_are_not_sent(pm100d, sent, name, value):
    with pytest.raises((TypeError, ValueError)):
        pm100d.parameters[name](value)
    assert sent == []


def test_a_power_read_is_one_query(pm100d, sent):
    pm100d.power()
    assert sent == ["MEAS:POW?"]


def test_power_over_range_is_nan_with_a_warning(pm100d, monkeypatch, caplog):
    replies(monkeypatch, MEAS_POW="9.90000000E+37")
    assert math.isnan(pm100d.power())
    assert "over range" in caplog.text


def test_terminator_and_timeout_have_defaults_and_can_be_set(pm100d):
    assert pm100d.timeout() == 20
    assert pm100d.visa_handle.write_termination == "\n"
    meter = Thorlab_PM100D(
        "pm100d_timeout", ADDRESS, pyvisa_sim_file=SIM, terminator="\n", timeout=3
    )
    try:
        assert meter.timeout() == 3
    finally:
        meter.close()
