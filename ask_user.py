import sys
from agent_base import ask_user as _impl

sys.modules[__name__] = _impl
