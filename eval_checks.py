import sys
from agent_base import eval_checks as _impl

sys.modules[__name__] = _impl
