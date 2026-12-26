# Speedcam for Home Assistant

**English** | [Deutsch](https://github.com/anwa/ha-speedcam/blob/main/README.de.md)

Shows the passing cars that a speedcam measures in the picture of a video
camera: an event for every car, the numbers of the day and two pictures.
Everything is set up in the UI, no YAML needed.

The speedcam is a separate program with its own HTTP interface (version 1).
This integration only reads it.

**The speeds are provisional.** The measurement has not been calibrated yet.
Do not use the values as evidence or to accuse anybody.

## Requirements

- Home Assistant 2026.12 or newer
- A running speedcam with its HTTP interface switched on, and its token
- Home Assistant must reach the port of the speedcam (8020). If the two are in
  separate networks, the firewall has to allow it.

The connection is plain HTTP, so token and pictures can be read on the way.
Use it in your own network only. If the pictures show a public road, mind the
privacy rules of your country before you share or store them.

## Installation

**Marketplace:** Open *Settings → Marketplace*, select *Add from link* and
enter `https://github.com/anwa/ha-speedcam`. Then open the repository in the
list and install it.

**Manually:** Copy the folder `custom_components/speedcam` to
`<config>/custom_components/` and restart Home Assistant.

## Setup

*Settings → Devices & services → Add integration → Speedcam*

Enter host, port and token. A speedcam is identified by its instance ID.

- **Reconfigure** changes the connection. The stored token is not shown; leave
  the field empty to keep it.
- **Configure** changes the reading interval (5 s, from 2 to 60 s).
- If the speedcam rejects the token, Home Assistant asks for a new one.

## Entities

| Entity | Enabled by default |
|---|---|
| Event "Car detected" | yes |
| Last speed, last direction, time of the last car | yes |
| Today: cars, cars over the limit, average, V85 and maximum speed | yes |
| Today: cars to the left, cars to the right | no |
| Yesterday: the same seven values | no |
| Pictures: last car, fastest car today | yes |
| Camera connected (diagnostic) | yes |

V85 is the speed that 85 % of the cars do not exceed. "Cars over limit" is
unknown if no limit is set in the speedcam.

A picture is loaded when it is first looked at, and only once per car. Its
state is the time the car passed. If there is no picture of a car, the state
is unknown; the picture of another car is never shown instead.

### An event for every car

Each car gives exactly one event, even if several come with one poll. The
event type is the direction: `to_left`, `to_right`, or `unknown_direction` if
the speedcam does not name one. The attributes are `speed_kmh`, `time` and
`car_id`.

This automation reacts to every car faster than 70 km/h:

```yaml
mode: queued
max: 50
triggers:
  - trigger: event.received
    target:
      entity_id: event.speedcam_car_detected
    options:
      event_type:
        - to_left
        - to_right
        - unknown_direction
conditions:
  - "{{ (trigger.to_state.attributes.speed_kmh or 0) > 70 }}"
actions:
  - action: persistent_notification.create
    data:
      message: "{{ trigger.to_state.attributes.speed_kmh }} km/h"
```

Use the values from `trigger.to_state` as shown. The entity itself may already
show the next car. The entity ID depends on your language and area.

Cars are not reported if they passed while Home Assistant was not running or
the integration was being reloaded, or if they are more than 5 minutes old
after an outage. The clocks of both computers have to be right for this.

### Statistics

- The counts of today start again at midnight. They tell Home Assistant so,
  and the long-term sum keeps counting correctly.
- Average, V85 and maximum of today change during the day. For comparing days,
  enable the values of yesterday: they stay the same all day, so their daily
  mean is the final value of the day before.
- The mean of "Last speed" is weighted by time, not by car.

### Counters for long-term evaluation

These need speedcam 0.8.0 or newer. With an older one they are missing, and
appear by themselves after an update.

| Entity | Value |
|---|---|
| Cars total, to the left, to the right, over limit | counters |
| Cars below 30, 30 to 40, 40 to 50, 50 to 60, 60 to 70, from 70 km/h | counters |
| Sum of speeds, also per direction | counters in km/h |
| Measured time | hours in which pictures of the camera arrived |
| V85 this month, V85 this year | worked out by the speedcam from single cars |
| Calibration (diagnostic) | number that was valid for the last car |

The counters start with all cars the speedcam has recorded and never go back.
Their increase in an hour, day, month or year is the number of cars in that
time. Cars that passed while Home Assistant was away are added afterwards, at
the time they are read.

- **Average speed of any time:** increase of the sum of speeds divided by the
  increase of the number of cars. This is exact, unlike a mean of means.
- **Cars per hour:** increase of the cars divided by the increase of the
  measured time. An hour without cars and an hour without measurement are not
  the same.
- 50.0 km/h belongs to the class 50 to 60, but is not over a limit of 50.
- "Over limit" uses the limit that is set when a car is counted. Changing the
  limit does not change what was counted before.
- If the speedcam was reset, the counters go on.
- **Calibration:** speeds from before and after a new calibration are not
  comparable. The V85 sensors list the calibrations they contain in the
  attribute `calibrations`; more than one number means a mixed value.

### Actions

Three actions return data for scripts, dashboards or reports. They only read.

| Action | Returns |
|---|---|
| `speedcam.get_statistics` | number, average, V85, maximum, directions and classes per hour, day, month or year (at most 1000 entries) |
| `speedcam.get_profile` | the same by hour of the day and day of the week |
| `speedcam.get_cars` | single cars, up to 1000 per call |

```yaml
action: speedcam.get_statistics
data:
  period: day
  start: "2026-12-01 00:00:00"
  end: "2027-01-01 00:00:00"
response_variable: result
```

Times without time zone are local time. `measured_seconds` 0 means that nothing
was measured, and null that it is unknown. A count of 0 does not mean "no cars"
in either case.

## When something goes wrong

- If polls fail, the last values are kept for up to two polls. From the third
  one on, the entities are unavailable.
- If the speedcam was reset and its IDs start again, the integration starts
  over without reporting the cars found then.
- If a speedcam with a different instance ID answers, or one with another
  version of the interface, the entry stops and shows the reason.
- The diagnostics file contains neither token, host nor instance ID. It does
  contain the times and speeds of the last and the fastest cars.
- The integration only reads. It never changes anything in the speedcam.

## Development

The tests run a real Home Assistant core against a fake speedcam with made-up
cars and need Python 3.14:

```
pip install -r requirements-test.txt
pytest
```

## License

[MIT](LICENSE)
