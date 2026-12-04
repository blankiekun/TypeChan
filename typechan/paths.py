"""Where things live. Functions, so a changed environment is always respected."""

import os
from pathlib import Path


def _env_dir(name: str, default: Path) -> Path:
    # The XDG spec says to ignore relative values.
    value = os.environ.get(name, "")
    return Path(value) if os.path.isabs(value) else default


def config_home() -> Path:
    return _env_dir("XDG_CONFIG_HOME", Path.home() / ".config")


def data_home() -> Path:
    return _env_dir("XDG_DATA_HOME", Path.home() / ".local/share")


def cache_home() -> Path:
    return _env_dir("XDG_CACHE_HOME", Path.home() / ".cache")


def state_home() -> Path:
    return _env_dir("XDG_STATE_HOME", Path.home() / ".local/state")


def typechan_config_dir() -> Path:
    return config_home() / "typechan"


def typechan_cache_dir() -> Path:
    return cache_home() / "typechan"


def typechan_state_dir() -> Path:
    return state_home() / "typechan"


def fcitx_config_dir() -> Path:
    return _env_dir("FCITX_CONFIG_HOME", config_home() / "fcitx5")


def fcitx_profile() -> Path:
    return fcitx_config_dir() / "profile"


def fcitx_classicui_conf() -> Path:
    return fcitx_config_dir() / "conf/classicui.conf"


def fcitx_data_dir() -> Path:
    return _env_dir("FCITX_DATA_HOME", data_home() / "fcitx5")


def fcitx_themes_dir() -> Path:
    return fcitx_data_dir() / "themes"


def fcitx_data_dirs() -> list[Path]:
    """The user's Fcitx 5 data folder, then the system ones, in lookup order."""
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [fcitx_data_dir()] + [
        Path(d) / "fcitx5" for d in system.split(":") if os.path.isabs(d)
    ]


def karukan_config_file() -> Path:
    return config_home() / "karukan-im/config.toml"


def karukan_data_dir() -> Path:
    return data_home() / "karukan-im"


def karukan_dict_file() -> Path:
    """Default system dictionary; `dict_path` in config.toml overrides it."""
    return karukan_data_dir() / "dict.bin"


def karukan_user_dicts_dir() -> Path:
    """karukan loads every file in here, so never leave other files in it."""
    return karukan_data_dir() / "user_dicts"


def karukan_learning_file() -> Path:
    return karukan_data_dir() / "learning.tsv"


def huggingface_hub_dir() -> Path:
    """Where karukan's models are downloaded (models--OWNER--NAME/snapshots/...)."""
    home = _env_dir("HF_HOME", cache_home() / "huggingface")
    return _env_dir("HF_HUB_CACHE", home / "hub")
