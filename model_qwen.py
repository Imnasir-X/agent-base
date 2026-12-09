import sys
from agent_base import model_qwen as _impl

sys.modules[__name__] = _impl
