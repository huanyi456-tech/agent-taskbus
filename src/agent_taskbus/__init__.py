"""Local-first task coordination for multiple coding agents."""

from .models import TaskBusError
from .storage import TaskBus

__all__ = ["TaskBus", "TaskBusError"]
__version__ = "0.1.0"
