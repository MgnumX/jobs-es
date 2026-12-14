from .models import Job

SOURCES = {}
DEFAULT_SOURCES = []


def register(name, *, enabled_by_default=True):
    def deco(fn):
        SOURCES[name] = fn
        if enabled_by_default and name not in DEFAULT_SOURCES:
            DEFAULT_SOURCES.append(name)
        return fn
    return deco
