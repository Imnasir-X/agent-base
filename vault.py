import sys
from agent_base import vault as _impl

sys.modules[__name__] = _impl
