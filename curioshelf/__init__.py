"""
CurioShelf — production asset manager (CMS + visual 2D asset workflows).
"""

__version__ = "0.1.0"
__author__ = "CurioShelf Team"

# CMS surface (versioned universe repos + CAS). Game Source/Object/Template APIs
# remain under curioshelf.models / ApplicationInterface.
from curioshelf.c23s import (  # noqa: F401
    AuthzError,
    C23s,
    C23sError,
    Principal,
    open_c23s,
    open_universe,
)
from curioshelf.cms_session import CmsSession  # noqa: F401