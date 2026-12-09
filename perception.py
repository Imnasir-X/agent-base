import sys
from agent_base import perception as _impl

sys.modules[__name__] = _impl
