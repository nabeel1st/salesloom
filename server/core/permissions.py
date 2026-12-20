"""Config-driven permissions (`server/core/permissions.yaml`).

    python -m server.core.permissions grant EMAIL admin     # set a user's system role
    python -m server.core.permissions revoke EMAIL
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
import sys
from typing import List, Optional

from server.shared.io import load_yaml_safe

_CONFIG = Path(__file__).with_name("permissions.yaml")


def is_allowed(role: Optional[str], action: str, config_path: Path = _CONFIG) -> bool:
    """True when `role` holds a pattern matching `action`. No role means the `default` role;
    unknown roles and actions are denied."""
    cfg = load_yaml_safe(config_path)
    if action not in (cfg.get("actions") or {}):
        return False
    patterns = (cfg.get("roles") or {}).get(role or "default") or []
    return any(fnmatchcase(action, str(p)) for p in patterns)


def set_system_role(email: str, role: Optional[str]) -> bool:
    """Sets (or with None removes) a user's system role. False when no such user."""
    from server.api.deps import DATA_DIR
    from server.shared.io import atomic_write_json, read_json_safe

    if role is not None and role not in (load_yaml_safe(_CONFIG).get("roles") or {}):
        raise ValueError(f"unknown role '{role}'")
    users_file = DATA_DIR / "users.json"
    users = read_json_safe(users_file, []) or []
    user = next((u for u in users if str(u.get("email", "")).lower() == email.lower()), None)
    if user is None:
        return False
    if role is None:
        user.pop("system_role", None)
    else:
        user["system_role"] = role
    atomic_write_json(users_file, users)
    return True


def main(argv: List[str]) -> int:
    if len(argv) == 3 and argv[0] == "grant" or len(argv) == 2 and argv[0] == "revoke":
        ok = set_system_role(argv[1], argv[2] if argv[0] == "grant" else None)
        print("done" if ok else f"no user with email {argv[1]}")
        return 0 if ok else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
