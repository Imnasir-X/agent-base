import sys
from agent_base import approver as _impl

sys.modules[__name__] = _impl
