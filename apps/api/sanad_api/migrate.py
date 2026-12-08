"""Schema migration entrypoint for CD pipelines (AC-35.4, T6.21, T6.27).

Run once per production deploy before shifting traffic:
    python -m sanad_api.migrate
"""

from __future__ import annotations

import logging

# Import every model module so Base.metadata includes all tables.
from sanad_api.audit import models as _audit_models  # noqa: F401
from sanad_api.auth import models as _auth_models  # noqa: F401
from sanad_api.cases import models as _case_models  # noqa: F401
from sanad_api.config import Settings
from sanad_api.consent import models as _consent_models  # noqa: F401
from sanad_api.db import Base, make_engine
from sanad_api.facts import models as _fact_models  # noqa: F401
from sanad_api.navigation import models as _navigation_models  # noqa: F401
from sanad_api.observations import models as _observation_models  # noqa: F401
from sanad_api.psychosocial import models as _psychosocial_models  # noqa: F401
from sanad_api.referral import models as _referral_models  # noqa: F401
from sanad_api.reports import models as _report_models  # noqa: F401
from sanad_api.review import models as _review_models  # noqa: F401


def run_migrations(settings: Settings | None = None) -> int:
    settings = settings or Settings.from_env()
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    return len(Base.metadata.tables)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    table_count = run_migrations()
    logging.getLogger("sanad.migrate").info("Schema ready (%d tables).", table_count)


if __name__ == "__main__":
    main()
