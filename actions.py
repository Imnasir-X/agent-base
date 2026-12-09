import sys
from agent_base import actions as _impl

sys.modules[__name__] = _impl
