"""Is another program playing sound right now? (YouTube, Spotify, a video call...)

While it is, DAS does not take follow-ups in conversation mode: the speakers would be heard as a
request. Windows keeps a loudness meter for every program that uses the speakers; DAS reads
them through pycaw. Only the default speakers are looked at.
"""

import os

LOUD_ENOUGH = 0.01      # the meter goes from 0 to 1


def _playing():
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

    for session in AudioUtilities.GetAllSessions():
        if session.ProcessId == os.getpid():
            continue                            # DAS's own voice and chimes
        meter = session._ctl.QueryInterface(IAudioMeterInformation)
        if meter.GetPeakValue() > LOUD_ENOUGH:
            return True
    return False


def other_app_playing():
    """False if it cannot be told: DAS then listens as usual."""
    try:
        import comtypes
        comtypes.CoInitialize()
        try:
            return _playing()      # a function of its own: COM objects are released before the end
        finally:
            comtypes.CoUninitialize()
    except Exception as e:
        print(f"[DAS] Could not check for other sound ({type(e).__name__}).")
        return False
