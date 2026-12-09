import sys
from agent_base import logger as _impl

sys.modules[__name__] = _impl
