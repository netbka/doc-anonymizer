"""Docker HEALTHCHECK helper.

No HTTP server and no inbound ports exist in this container, so liveness is
asserted from the heartbeat file that the poller touches in tmpfs.
Exit code 0 = healthy, 1 = unhealthy.
"""

from __future__ import annotations

import os
import sys
import time


def main() -> int:
    path = os.environ.get("HEARTBEAT_PATH", "/tmp/anonymizer.heartbeat")
    max_age = int(os.environ.get("HEARTBEAT_MAX_AGE_SECONDS", "180"))
    try:
        age = time.time() - os.path.getmtime(path)
    except OSError:
        return 1
    return 0 if age <= max_age else 1


if __name__ == "__main__":
    sys.exit(main())
