import sys
from agent_base import session as _impl

sys.modules[__name__] = _impl
