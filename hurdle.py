import sys
from agent_base import hurdle as _impl

sys.modules[__name__] = _impl
