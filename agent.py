import sys
from agent_base import agent as _impl

sys.modules[__name__] = _impl
