"""zencontrol - Zen Control (NitroSense replica) governor core (pure stdlib)."""
from .version import VERSION, __version__
def run_cli(argv=None):
    from .cli import main
    return main(argv)
