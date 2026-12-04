"""The Windows speaker volume, exactly, through pycaw (the same 0-100 as the volume mixer).

Windows' audio interface is COM, which must be started on every thread that uses it, so each
call starts it, does one thing, and stops it again.
"""


def _speakers(job):
    import comtypes
    from pycaw.pycaw import AudioUtilities

    def run():
        # A function of its own, so the COM objects are released before CoUninitialize.
        return job(AudioUtilities.GetSpeakers().EndpointVolume)

    comtypes.CoInitialize()
    try:
        return run()
    finally:
        comtypes.CoUninitialize()


def get():
    """(volume in percent, not rounded so it can be put back exactly, muted)."""
    return _speakers(lambda v: (v.GetMasterVolumeLevelScalar() * 100, bool(v.GetMute())))


def put(percent=None, muted=None):
    """Change the level and/or mute. None = leave it as it is."""
    def job(volume):
        if percent is not None:
            volume.SetMasterVolumeLevelScalar(max(0, min(100, percent)) / 100, None)
        if muted is not None:
            volume.SetMute(int(muted), None)
    _speakers(job)
