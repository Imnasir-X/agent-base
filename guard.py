import sys
from agent_base import guard as _impl

sys.modules[__name__] = _impl
