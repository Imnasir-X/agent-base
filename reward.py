import sys
from agent_base import reward as _impl

sys.modules[__name__] = _impl
