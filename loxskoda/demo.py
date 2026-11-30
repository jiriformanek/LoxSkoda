"""Local sample vehicle; never connects to Skoda or sends real vehicle commands."""

import copy
import json

DEMO_VIN = "TMBJB9NY5RF999999"


class DemoTransport:
    demo = True

    def __init__(self):
        self.vehicle = {
            "vin": DEMO_VIN,
            "charging": {
                "status": {
                    "state": "READY_FOR_CHARGING",
                    "chargePowerInKw": 0,
                    "remainingTimeToFullyChargedInMinutes": 0,
                    "battery": {
                        "stateOfChargeInPercent": 72,
                        "remainingCruisingRangeInMeters": 310000,
                    },
                },
                "settings": {"targetStateOfChargeInPercent": 80},
            },
            "status": {"overall": {"doorsLocked": "YES", "doors": "CLOSED", "windows": "CLOSED"}},
            "odometer": {"mileageInKm": 42500},
            "airConditioning": {
                "state": "OFF",
                "targetTemperature": {"value": 22, "unit": "CELSIUS"},
            },
        }

    def request(self, method, path, body):
        if method == "GET":
            return (
                200,
                {},
                json.dumps({"vehicle": copy.deepcopy(self.vehicle), "errors": []}).encode(),
            )
        if path.endswith("/charging/limit"):
            self.vehicle["charging"]["settings"].update(body)
        elif path.endswith("/air-conditioning/start"):
            self.vehicle["airConditioning"].update(body, state="HEATING")
        elif path.endswith("/air-conditioning/stop"):
            self.vehicle["airConditioning"]["state"] = "OFF"
        elif path.endswith("/charging/start"):
            self.vehicle["charging"]["status"]["state"] = "CHARGING"
        elif path.endswith("/charging/stop"):
            self.vehicle["charging"]["status"]["state"] = "READY_FOR_CHARGING"
        else:
            return 404, {}, b"{}"
        return 202, {}, b""
