import sys
from agent_base import behavior as _impl

sys.modules[__name__] = _impl
