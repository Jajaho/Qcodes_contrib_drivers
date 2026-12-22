"""QCoDeS driver for the Thorlabs PM100D Handheld Optical Power and Energy Meter Console
https://www.thorlabs.com/newgrouppage9.cfm?objectgroup_id=3341&pn=PM100D

Authors:
    Julien Barrier, <julien@julienbarrier.eu>
"""

import math
from typing import Unpack

import qcodes.validators as vals
from qcodes.instrument import VisaInstrument, VisaInstrumentKWArgs
from qcodes.parameters import Parameter, create_on_off_val_mapping

#: the meter returns 9.9e37 when the power is over range
_OVER_RANGE = 9e37
#: number of queued errors read at connect at most
_MAX_QUEUED_ERRORS = 30


class Thorlab_PM100D(VisaInstrument):
    """
    Class to represent a Thorlabs PM100D optical power meter

    Connecting changes no setting of the meter. By default no device clear is sent
    (``device_clear=False``): Thorlabs' driver libraries do not send one when they open the
    meter, and the USB sessions of pyvisa-py do not support it.

    Args:
        name: name for the instrument
        address: Visa Resource name to connect
        **kwargs: forwarded to ``VisaInstrument``, such as ``terminator`` (default: line
            feed) and ``timeout`` (default: 20 s)
    """

    default_terminator = "\n"
    default_timeout = 20

    def __init__(
        self,
        name: str,
        address: str,
        **kwargs: Unpack[VisaInstrumentKWArgs],
    ):
        kwargs.setdefault("device_clear", False)
        super().__init__(name, address, **kwargs)

        self.averaging: Parameter = self.add_parameter(
            "averaging",
            label="Averaging rate",
            get_cmd="SENS:AVER:COUN?",
            set_cmd="SENS:AVER:COUN {:d}",
            get_parser=int,
            vals=vals.Ints(1, 10000),
        )
        """Number of samples averaged for a reading"""

        self.wavelength: Parameter = self.add_parameter(
            "wavelength",
            label="Detected wavelength",
            unit="m",
            get_cmd="SENS:CORR:WAV?",
            set_cmd="SENS:CORR:WAV {}",
            get_parser=float,
            scale=1e9,
            vals=vals.Numbers(185e-9, 25e-6),
        )
        """Wavelength for which the power is calculated. The meter ignores a value
        outside the range of its sensor."""

        self.power: Parameter = self.add_parameter(
            "power",
            label="Measured power",
            unit="W",
            get_cmd=self._get_power,
            vals=vals.Numbers(),
        )
        """Measured power; NaN when it is over range"""

        self.attenuation: Parameter = self.add_parameter(
            "attenuation",
            label="Attenuation",
            unit="dB",
            get_cmd="SENS:CORR?",
            get_parser=float,
            set_cmd="SENS:CORR {}",
            vals=vals.Numbers(-60, 60),
        )
        """Attenuation in front of the sensor, for which the power is corrected"""

        self.power_range: Parameter = self.add_parameter(
            "power_range",
            label="Power range",
            unit="W",
            get_cmd="SENS:POW:RANG:UPP?",
            set_cmd="SENS:POW:RANG:UPP {}",
            get_parser=float,
            vals=vals.Numbers(),
        )
        """Highest power of the range. The meter selects the next range that contains the
        value set, so it reads back a higher value."""

        self.auto_range: Parameter = self.add_parameter(
            "auto_range",
            label="Auto range power",
            get_cmd="SENS:POW:RANG:AUTO?",
            set_cmd="SENS:POW:RANG:AUTO {}",
            val_mapping=create_on_off_val_mapping(on_val="1", off_val="0"),
        )
        """Whether the meter selects the power range itself"""

        self.frequency: Parameter = self.add_parameter(
            "frequency",
            unit="Hz",
            get_cmd="MEAS:FREQ?",
            get_parser=float,
            vals=vals.Numbers(),
        )
        """Frequency of the input signal"""

        self.current: Parameter = self.add_parameter(
            "current",
            label="Current",
            unit="A",
            get_cmd="MEAS:CURR?",
            get_parser=float,
            vals=vals.Numbers(),
        )
        """Current of the sensor"""

        self.current_range: Parameter = self.add_parameter(
            "current_range",
            label="Current range",
            unit="A",
            get_cmd="SENS:CURR:RANG:UPP?",
            get_parser=float,
            vals=vals.Numbers(),
        )
        """Highest current of the range"""

        self.zero_value: Parameter = self.add_parameter(
            "zero_value",
            unit="W",
            get_cmd="SENS:CORR:COLL:ZERO:MAGN?",
            get_parser=float,
            vals=vals.Numbers(),
        )
        """Result of the zero adjustment"""

        self.beam_diameter: Parameter = self.add_parameter(
            "beam_diameter",
            label="Beam diameter",
            unit="m",
            get_cmd="SENS:CORR:BEAM?",
            set_cmd="SENS:CORR:BEAM {}",
            get_parser=float,
            scale=1e3,
            vals=vals.Numbers(0),
        )
        """Beam diameter for the power density. The meter ignores a value outside the
        range of its sensor."""

        self.connect_message()  # *IDN? is the first command, as in Thorlabs' programs
        self.write("STAT:OPER:PTR 512")
        self.write("STAT:OPER:NTR 0")
        self.ask("STAT:OPER?")  # clears the register
        self._drain_errors()

    def _drain_errors(self) -> None:
        """Read the error queue until it is empty and log the errors it contained, so that
        errors of an earlier session are not taken for errors of this one."""
        for _ in range(_MAX_QUEUED_ERRORS):
            error = self.ask("SYST:ERR?")
            if error.startswith(("+0", "0")):
                return
            self.log.info("error queued before the connect: %s", error)
        self.log.warning("error queue not empty after %d reads", _MAX_QUEUED_ERRORS)

    def _get_power(self) -> float:
        power = float(self.ask("MEAS:POW?"))
        if power > _OVER_RANGE:
            self.log.warning(
                "power over range: raise power_range or turn auto_range on"
            )
            return math.nan
        return power
