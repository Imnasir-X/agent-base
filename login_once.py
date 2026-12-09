import sys
from agent_base import login_once as _impl

sys.modules[__name__] = _impl
