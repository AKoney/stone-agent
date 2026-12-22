"""兼容旧路径，与 interfaces.interaction 共享同一个装配模块。"""

import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from stone_agent.interfaces.interaction import (
        DEFAULT_INSTRUCTIONS, create_agent, create_persisted_agent, resume_persisted_agent, transcript,
    )
else:
    from stone_agent.interfaces import interaction

    sys.modules[__name__] = interaction
