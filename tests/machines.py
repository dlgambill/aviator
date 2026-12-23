"""Generic printer fixtures: three machine shapes, as the project copy's config carries them.

No real printer is named on purpose: the plugin must work from what the presets say, not from
which printer it is.
"""

BED_SLINGER = {
    # one 0.4 nozzle, bed moves in Y, modest speeds, one PLA spool
    "printer_model": "Generic Bed Slinger", "printer_settings_id": "Generic Bed Slinger 0.4 nozzle",
    "printer_structure": "i3", "nozzle_diameter": ["0.4"], "printable_area": ["0x0", "220x0", "220x220", "0x220"],
    "printable_height": "250", "single_extruder_multi_material": "0",
    "machine_max_speed_x": ["250", "200"], "machine_max_speed_y": ["200", "150"], "machine_max_speed_z": ["12", "12"],
    "machine_max_acceleration_extruding": ["2500", "1500"], "machine_max_acceleration_travel": ["3000", "1500"],
    "max_layer_height": ["0.28"], "min_layer_height": ["0.08"],
    "filament_settings_id": ["Generic PLA"], "filament_type": ["PLA"], "filament_vendor": ["Generic"],
    "nozzle_temperature": ["210"], "nozzle_temperature_range_low": ["190"], "nozzle_temperature_range_high": ["230"],
    "filament_max_volumetric_speed": ["12"], "filament_colour": ["#FFFFFF"],
    "layer_height": "0.2", "outer_wall_speed": "60", "enable_support": "0", "enable_prime_tower": "0",
}

COREXY_ENCLOSED = {
    # enclosed CoreXY with a 0.6 nozzle and a four-slot filament changer feeding one nozzle
    "printer_model": "Generic Enclosed CoreXY", "printer_settings_id": "Generic Enclosed CoreXY 0.6 nozzle",
    "printer_structure": "corexy", "nozzle_diameter": ["0.6"], "printable_area": ["0x0", "300x0", "300x300", "0x300"],
    "printable_height": "300", "single_extruder_multi_material": "1",
    "machine_max_speed_x": ["600", "600"], "machine_max_speed_y": ["600", "600"], "machine_max_speed_z": ["20", "20"],
    "machine_max_acceleration_extruding": ["20000", "20000"], "machine_max_acceleration_travel": ["20000", "20000"],
    "max_layer_height": ["0.42"], "min_layer_height": ["0.12"],
    "filament_settings_id": ["Generic ABS", "Generic ABS", "Generic ASA", "Generic ASA"],
    "filament_type": ["ABS", "ABS", "ASA", "ASA"], "filament_vendor": ["Generic"] * 4,
    "nozzle_temperature": ["260", "260", "260", "260"],
    "nozzle_temperature_range_low": ["240", "240", "240", "240"], "nozzle_temperature_range_high": ["280", "280", "275", "275"],
    "filament_max_volumetric_speed": ["24", "24", "22", "22"], "filament_colour": ["#000000", "#FF0000", "#00FF00", "#0000FF"],
    "layer_height": "0.3", "outer_wall_speed": "200", "enable_support": "0", "enable_prime_tower": "1",
}

TOOL_CHANGER = {
    # four independent tool heads, each with its own 0.4 nozzle and PLA spool
    "printer_model": "Generic Tool Changer", "printer_settings_id": "Generic Tool Changer 0.4 nozzle",
    "printer_structure": "corexy", "nozzle_diameter": ["0.4"] * 4, "printable_area": ["0x0", "270x0", "270x270", "0x270"],
    "printable_height": "270", "single_extruder_multi_material": "0",
    "machine_max_speed_x": ["500", "500"], "machine_max_speed_y": ["500", "500"], "machine_max_speed_z": ["20", "20"],
    "machine_max_acceleration_extruding": ["10000", "10000"], "machine_max_acceleration_travel": ["10000", "10000"],
    "max_layer_height": ["0.32"] * 4, "min_layer_height": ["0.08"] * 4,
    "filament_settings_id": ["Generic PLA"] * 4, "filament_type": ["PLA"] * 4, "filament_vendor": ["Generic"] * 4,
    "nozzle_temperature": ["220"] * 4, "nozzle_temperature_range_low": ["190"] * 4, "nozzle_temperature_range_high": ["240"] * 4,
    "filament_max_volumetric_speed": ["21"] * 4, "filament_colour": ["#FFFFFF", "#000000", "#FF0000", "#00AE42"],
    "layer_height": "0.2", "outer_wall_speed": "150", "enable_support": "0", "enable_prime_tower": "1",
}

MACHINES = {"bed_slinger": BED_SLINGER, "corexy_enclosed": COREXY_ENCLOSED, "tool_changer": TOOL_CHANGER}
