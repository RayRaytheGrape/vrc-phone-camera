"""Entry point for the packaged Windows app."""

import sys
import traceback

from vrc_phone_camera.helper import main


def run() -> int:
    """Started with a double-click, the window closes the moment the app ends. If
    something went wrong, say what and wait, so it can be read."""
    try:
        main()
        return 0
    except KeyboardInterrupt:
        return 0
    except SystemExit as e:
        if not isinstance(e.code, str):  # --help and the like
            raise
        print("\n" + e.code)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        print("\nSorry, the app stopped because of the problem above.\n"
              "Please report it: https://github.com/RayRaytheGrape/vrc-phone-camera/issues")
    try:
        input("\nPress Enter to close this window. ")
    except EOFError:
        pass
    return 1


if __name__ == "__main__":
    sys.exit(run())
