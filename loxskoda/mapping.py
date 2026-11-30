"""Translate the public schema to the original Loxone field names and state codes."""

CHARGING_STATES = {
    "READY_FOR_CHARGING": 0,
    "CONNECT_CABLE": 1,
    "CONSERVING": 2,
    "CHARGING": 3,
    "CHARGING_INTERRUPTED": 4,
    "CHARGING_ERROR": 5,
    "DISCHARGING": 6,
}


def get(data: dict, *keys):
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def flag(value, positive, negative):
    if value in positive:
        return 1
    if value in negative:
        return 0
    return None


def map_vehicle(vehicle: dict) -> dict:
    charging = get(vehicle, "charging", "status") or {}
    overall = get(vehicle, "status", "overall") or {}
    air = vehicle.get("airConditioning") or {}
    meters = get(charging, "battery", "remainingCruisingRangeInMeters")
    temperature = get(air, "targetTemperature", "value")
    unit = get(air, "targetTemperature", "unit")
    if temperature is not None:
        if unit == "FAHRENHEIT":
            temperature = round((temperature - 32) * 5 / 9, 2)
        elif unit != "CELSIUS":
            temperature = None
    return {
        "vin": vehicle["vin"],
        "soc": get(charging, "battery", "stateOfChargeInPercent"),
        "range": meters / 1000 if meters is not None else None,
        "charging_state": CHARGING_STATES.get(charging.get("state")),
        "remaining_minutes": charging.get("remainingTimeToFullyChargedInMinutes"),
        "charging_limit": get(vehicle, "charging", "settings", "targetStateOfChargeInPercent"),
        "charging_power": charging.get("chargePowerInKw"),
        "charging_km_rate": charging.get("chargingRateInKilometersPerHour"),
        "doors_locked": flag(
            overall.get("doorsLocked"), ("YES",), ("NO", "OPENED", "TRUNK_OPENED")
        ),
        "doors_closed": flag(overall.get("doors"), ("CLOSED",), ("OPEN",)),
        "windows_closed": flag(overall.get("windows"), ("CLOSED",), ("OPEN",)),
        "total_kilometers": get(vehicle, "odometer", "mileageInKm"),
        "heating": flag(
            air.get("state"),
            ("HEATING", "COOLING", "HEATING_AUXILIARY", "VENTILATION"),
            ("OFF", "COMPLETED"),
        ),
        "heating_temperature": temperature,
        # The public API 1.2.0 has no outside-temperature field.
        "outside_temperature": None,
    }
