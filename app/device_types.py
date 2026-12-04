"""What each kind of device may be told to do. A new kind of device is a new entry here."""

DEVICE_TYPES = {
    "discobox": {
        "commands": frozenset({"start", "stop", "next", "prev", "louder", "quieter"}),
        "root_commands": frozenset({"console"}),
    },
    # Reports in (heartbeat and state) but takes no commands: services, phone apps, simple boxes.
    "generic": {"commands": frozenset(), "root_commands": frozenset()},
}

# Entries that used to live in /hardware and /software: they report health and config, and take no commands.
for _kind in ("hardware", "software"):
    DEVICE_TYPES[_kind] = {"commands": frozenset(), "root_commands": frozenset()}
