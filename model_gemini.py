import sys
from agent_base import model_gemini as _impl

sys.modules[__name__] = _impl
