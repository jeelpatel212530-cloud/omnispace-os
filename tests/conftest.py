"""Keep test data away from the developer's own database."""

import os
import tempfile

os.environ.setdefault("OMNISPACE_TESTING", "true")
if not os.environ.get("OMNISPACE_SQLITE_PATH"):
    os.environ["OMNISPACE_SQLITE_PATH"] = os.path.join(tempfile.mkdtemp(prefix="omnispace-tests-"), "test.db")
