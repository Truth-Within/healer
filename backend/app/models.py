"""Import every model so SQLAlchemy metadata (and Alembic) sees the full schema."""

from app.ai import models as ai_models  # noqa: F401
from app.modules.appointments import models as appointments  # noqa: F401
from app.modules.audit import models as audit  # noqa: F401
from app.modules.consent import models as consent  # noqa: F401
from app.modules.facilities import models as facilities  # noqa: F401
from app.modules.family import models as family  # noqa: F401
from app.modules.identity import models as identity  # noqa: F401
from app.modules.messaging import models as messaging  # noqa: F401
from app.modules.notifications import models as notifications  # noqa: F401
from app.modules.ops import models as ops  # noqa: F401
from app.modules.patients import models as patients  # noqa: F401
from app.modules.payments import models as payments  # noqa: F401
from app.modules.professionals import models as professionals  # noqa: F401
from app.modules.records import models as records  # noqa: F401
from app.modules.referrals import models as referrals  # noqa: F401
from app.modules.verification import models as verification  # noqa: F401
from app.core.db import Base  # noqa: E402

metadata = Base.metadata
