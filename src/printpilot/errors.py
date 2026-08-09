class PrintPilotError(Exception):
    """Base class for expected domain failures."""

    code = "PRINTPILOT_ERROR"


class InvalidProjectError(PrintPilotError):
    code = "INVALID_3MF_PROJECT"


class UnsupportedInputError(PrintPilotError):
    code = "UNSUPPORTED_INPUT"


class SlicerConfigurationError(PrintPilotError):
    code = "SLICER_CONFIGURATION_ERROR"


class SlicerExecutionError(PrintPilotError):
    code = "SLICER_EXECUTION_ERROR"


class SlicerTimeoutError(PrintPilotError):
    code = "SLICER_TIMEOUT"
